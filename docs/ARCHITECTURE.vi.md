# Kiến trúc Nền tảng ResearchLens-Based-RAG

> **Ngôn ngữ / Language:** [English](ARCHITECTURE.md) | **Tiếng Việt**

Tài liệu này mô tả chi tiết kiến trúc **Microservice + Hexagonal (Ports & Adapters)** đã được dựng sẵn ở Giai đoạn 0 (Base Foundation) để đội ngũ phát triển mở rộng sang hạ tầng production mà không phải đập đi xây lại phần lõi nghiệp vụ.

---

## 1. Tổng quan Kiến trúc Microservices

```text
  [ Web UI (Next.js EN/VI + PDF) ]           [ CLI Tool (`rlens` EN/VI) ]
                 │                                           │
                 └─────────────────────┬─────────────────────┘
                                       ▼
                        ┌─────────────────────────────┐
                        │  API Gateway (Traefik :8000)│
                        │  Dynamic Routing + CORS     │
                        └──────────────┬──────────────┘
          ┌────────────────────────────┼────────────────────────────┐
          ▼                            ▼                            ▼
┌───────────────────┐        ┌───────────────────┐        ┌───────────────────┐
│ auth-user (:8001) │        │ kb-manager (:8002)│        │ rag-query (:8004) │
│ Auth, JWT, RBAC   │        │ Topic KB & Sync   │        │ Hybrid RAG, Rerank│
└─────────┬─────────┘        └─────────┬─────────┘        └─────────┬─────────┘
          │               Publish Job  ▼                            │
          │                  ┌───────────────────┐                  │
          │                  │  Redis Queue/Cache│                  │
          │                  └─────────┬─────────┘                  │
          │                            ▼                            │
          │                  ┌───────────────────┐                  │
          │                  │ ingestion-worker  │                  │
          │                  │ (:8003) PDF/Chunk │                  │
          │                  └─────────┬─────────┘                  │
          └──────────────────┬─────────┴─────────┬──────────────────┘
                             ▼                   ▼
              ┌────────────────────┬───────────────────┬──────────────────┐
              │ PostgreSQL 16      │ MinIO (S3)        │ Qdrant           │
              │ (Metadata & RBAC)  │ (Raw PDF & Parsed)│ (Vector + Sparse)│
              └────────────────────┴───────────────────┴──────────────────┘
```

### Tách biệt 2 lớp trong từng Microservice
Mỗi service trong `services/<tên-service>` được tách rạch ròi thành:
- **`service.py` (Domain Layer thuần túy)**: Chỉ phụ thuộc vào Python stdlib, `pydantic` và các `Port` trong `libs/common/researchlens_common/ports`. Không dính `FastAPI`, không dính driver database cụ thể. Nhờ đó toàn bộ nghiệp vụ chạy và test tức thì chỉ bằng Python.
- **`main.py` (HTTP / ASGI Adapter)**: Khởi tạo `FastAPI`, đọc `BaseServiceSettings.from_env()`, ánh xạ `ResearchLensError` sang HTTP Status Code chuẩn và tiêm các Adapter vào Domain Service.

---

## 2. Cơ chế Đồng bộ 3 Tầng Dữ liệu (Raw + Metadata + Vector)

Để giải quyết triệt để lỗi **"vector mồ côi"** hoặc lệch dữ liệu khi Researcher thêm/sửa/xóa tài liệu theo từng chủ đề, mỗi **Topic Knowledge Base** ánh xạ đồng thời tới 3 tầng:

| Tầng dữ liệu | Định danh theo Chủ đề | Nội dung lưu trữ |
| :--- | :--- | :--- |
| **Raw Storage (`RawStoragePort` / MinIO)** | Prefix `kbs/{kb_id}/` | File PDF gốc (`raw/{doc_id}.pdf`) và bản Markdown sau bóc tách (`parsed/{doc_id}.md`). |
| **Metadata DB (`MetadataRepositoryPort` / PostgreSQL)** | Bảng `topic_knowledge_bases`, `documents`, `kb_memberships` | Thông tin chủ đề, tác giả, năm xuất bản, DOI, trạng thái (`pending` -> `parsing` -> `embedding` -> `ready`/`failed`), và quyền RBAC. |
| **Vector DB (`VectorStorePort` / Qdrant)** | Collection `kb_{slug}` riêng biệt | Dense vector + Sparse lexical terms + metadata lọc (`publication_year`, `authors`, `page_number`, `section_title`, `is_reference_section`). |

### Luồng nghiệp vụ CRUD đồng bộ trong `KBManagerService`
1. **Tạo Topic KB (`create_kb`)**: Tạo bản ghi metadata trước -> tạo Qdrant Collection. Nếu bước tạo Collection lỗi, tự động rollback xóa bản ghi metadata (`StorageSyncError`).
2. **Nạp tài liệu (`upload_document`)**: Ghi PDF gốc vào `RawStoragePort` -> tạo bản ghi `documents` (`status=pending`) -> đẩy `IngestionJobMessage` vào `JobQueuePort`. Nếu bước ghi metadata/queue thất bại, tự động xóa file raw vừa upload để tránh rác.
3. **Sửa Metadata / Sửa nội dung Chunk bị lỗi OCR**:
   - `update_document_metadata`: Cập nhật PostgreSQL và đồng bộ ngay `doc_title`, `publication_year`, `authors` xuống toàn bộ chunk thuộc tài liệu đó trong Vector DB.
   - `update_chunk_content`: Cập nhật text chunk và đẩy job `UPDATE_CHUNK_VECTOR` để `ingestion-worker` tính lại embedding + sparse terms cho chunk đó.
4. **Re-index toàn bộ chủ đề (`trigger_reindex_kb`)**: Đẩy lại job `REINDEX_KB` từ file raw trong MinIO mà không bắt người dùng upload lại PDF.
5. **Xóa Tài liệu / Xóa Chủ đề (`delete_document` / `delete_kb`)**: Xóa tuần tự Vector (`delete_by_document` / `delete_collection`) -> Raw & Parsed files -> Metadata, trả về `TierSyncReport` xác nhận trạng thái từng tầng.

---

## 3. Phân quyền RBAC (`RBACPolicy`)

| Hành động | `system_admin` | `lab_lead` | `researcher` |
| :--- | :---: | :---: | :---: |
| Quản lý users, đổi role, xem toàn bộ users | Có | Không | Không |
| Tạo **Private Topic KB** & quản lý tài liệu của mình | Có | Có | Có |
| Tạo **Shared Topic KB** cho nhóm nghiên cứu | Có | Có | Không |
| Cấp quyền `viewer` / `editor` cho thành viên trong KB | Có | Với KB mình sở hữu/quản lý | Với KB mình sở hữu |
| Đọc & Truy vấn (`EXTRACT`, `SYNTHESIZE`, `COMPARE`) | Toàn hệ thống | KB sở hữu / Shared / Public | KB sở hữu / Shared / Public |
| Thêm / Sửa / Xóa tài liệu trong Shared KB | Có | Khi là `owner`/`editor` | Chỉ khi được cấp `editor` |

---

## 4. Bảng API Endpoints & Định tuyến Gateway (Traefik `:8000`)

| Microservice | Gateway Route Prefix | Endpoints Chính |
| :--- | :--- | :--- |
| **`auth-user`** (`:8001`) | `/api/v1/auth/*`, `/api/v1/users/*`, `/api/v1/kbs/*/members` | `POST /api/v1/auth/register`, `POST /api/v1/auth/login`, `GET /api/v1/auth/me`, `PATCH /api/v1/auth/preferences`, `GET /api/v1/users`, `PATCH /api/v1/users/{user_id}/role`, `POST /api/v1/kbs/{kb_id}/members` |
| **`kb-manager`** (`:8002`) | `/api/v1/kbs/*` | `POST /api/v1/kbs`, `GET /api/v1/kbs`, `PATCH /api/v1/kbs/{kb_id}`, `DELETE /api/v1/kbs/{kb_id}`, `POST /api/v1/kbs/{kb_id}/documents`, `GET /api/v1/kbs/{kb_id}/documents`, `PATCH /api/v1/kbs/{kb_id}/documents/{doc_id}`, `DELETE /api/v1/kbs/{kb_id}/documents/{doc_id}`, `PATCH /api/v1/kbs/{kb_id}/chunks/{chunk_id}`, `POST /api/v1/kbs/{kb_id}/reindex` |
| **`ingestion-worker`** (`:8003`) | `/api/v1/worker/*` | `GET /health`, `POST /api/v1/worker/process-next`, `POST /api/v1/worker/drain` |
| **`rag-query`** (`:8004`) | `/api/v1/query` | `GET /health`, `POST /api/v1/query` (hỗ trợ `mode`: `extract` / `synthesize` / `compare`, `strategy`: `hybrid` / `dense` / `sparse`, lọc `year_from`, `year_to`, `authors`) |

---

## 5. Hướng dẫn Cắm Adapter Thật vào Kiến trúc Base

Khi chuyển từ bộ Adapter tham chiếu in-memory (`researchlens_common.adapters.memory`) sang dịch vụ thật, lập trình viên chỉ cần tạo module mới trong `libs/common/researchlens_common/adapters/` và kế thừa đúng Port tương ứng:

1. **PostgreSQL (`MetadataRepositoryPort`)**: Tạo `adapters/postgres.py` dùng `SQLAlchemy 2.0` + `asyncpg` khớp 1-1 với schema tại [001_init_schema.sql](../deploy/postgres/001_init_schema.sql).
2. **MinIO (`RawStoragePort`)**: Tạo `adapters/minio_storage.py` dùng `minio` hoặc `boto3` trỏ tới `MINIO_ENDPOINT` và `MINIO_BUCKET`.
3. **Qdrant (`VectorStorePort`)**: Tạo `adapters/qdrant_store.py` dùng `qdrant-client`, tạo collection với named vectors (`dense` + `sparse`) và gọi `query_points(..., prefetch=..., query=FusionQuery(fusion=Fusion.RRF))`.
4. **Redis Queue (`JobQueuePort`)**: Tạo `adapters/redis_queue.py` dùng `redis` Streams (`XADD` / `XREADGROUP`) để nhiều instance `ingestion-worker` chạy song song.
5. **Docling PDF Parser (`PDFParserPort`)**: Tạo `adapters/docling_parser.py` xuất Markdown từng trang kèm bảng biểu, công thức và `bbox`.
6. **BGE-M3 & LiteLLM (`MultilingualEmbedderPort`, `RerankerPort`, `LLMGeneratorPort`)**: Tạo `adapters/ai_stack.py` kết nối `FlagEmbedding` (`BAAI/bge-m3`, `BAAI/bge-reranker-v2-m3`) và `litellm` (hỗ trợ cả `Ollama` local lẫn `Gemini` / `OpenAI`).
7. **Tiêm Dependency (Wiring)**: Chỉ sửa factory `create_app()` trong `main.py` của 4 service để khởi tạo adapter thật thay cho adapter in-memory — **không cần sửa bất kỳ dòng logic nghiệp vụ nào trong `service.py`**.

---

## 6. Kiến trúc Đa ngôn ngữ cho UI/UX & Truy vấn (EN / VI)

Hệ thống tách bạch rõ **đa ngôn ngữ giao diện (UI/UX)** và **truy vấn xuyên ngôn ngữ (Cross-Lingual RAG)**:
- **Web UI Đa ngôn ngữ (`clients/web-ui/src/i18n/`)**:
  - `TranslationDictionary` ép kiểu TypeScript chặt chẽ, bảo đảm 100% đồng bộ khóa giữa bản **Tiếng Anh** (`dictionaries/en.ts`) và **Tiếng Việt** (`dictionaries/vi.ts`).
  - `LanguageProvider` tự nhận diện ngôn ngữ từ `localStorage` hoặc `navigator.language`, cập nhật `<html lang>`, và đồng bộ sang `ResearchLensClient.setLocale()` (`Accept-Language` header).
  - `LanguageSwitcher` chuyển đổi tức thì `EN | Tiếng Việt` cho thanh điều hướng, danh sách Topic KB, bộ lọc truy vấn, trình xem PDF và thông báo lỗi.
- **CLI Đa ngôn ngữ (`clients/cli/researchlens_cli/i18n.py`)**:
  - Hỗ trợ cờ `--ui-lang en|vi` (hoặc biến môi trường `RLENS_UI_LANG`, hoặc lưu theo phiên đăng nhập `rlens auth login --ui-lang vi`).
- **Lưu Ngôn ngữ Ưa thích (`auth-user`)**:
  - Trường `users.preferred_language` lưu tùy chọn ngôn ngữ mặc định của từng tài khoản và có thể cập nhật qua `PATCH /api/v1/auth/preferences`.
- **Truy vấn Xuyên ngôn ngữ (`rag-query`)**:
  - Câu hỏi tiếng Việt vẫn tìm được bài báo tiếng Anh (và ngược lại) nhờ embedding đa ngôn ngữ; tham số `response_language` quyết định ngôn ngữ tổng hợp câu trả lời và định dạng trích dẫn (`Page`/`Trang`, `Section`/`Mục`).
