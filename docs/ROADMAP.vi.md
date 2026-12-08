# Kế hoạch Phát triển Chi tiết theo Từng Giai đoạn (Roadmap)

> **Ngôn ngữ / Language:** [English](ROADMAP.md) | **Tiếng Việt**

Tài liệu này hoạch định lộ trình phát triển đầy đủ cho **ResearchLens-Based-RAG** sau khi đã hoàn tất **Giai đoạn 0 (Base Foundation)**. Toàn bộ lộ trình gồm **5 giai đoạn tiếp theo** (ước tính 10 tuần cho 1–2 kỹ sư full-stack/AI), kèm công việc cụ thể, tiêu chí nghiệm thu (Acceptance Criteria) và ma trận rủi ro.

---

## Tổng quan Tiến độ & Các Mốc Quan trọng

| Giai đoạn | Tên giai đoạn | Thời lượng dự kiến | Trạng thái | Kết quả bàn giao cốt lõi |
| :--- | :--- | :---: | :---: | :--- |
| **Giai đoạn 0** | **Kiến trúc Base & Nền tảng Đa ngôn ngữ** | Đã xong | Hoàn thành | Monorepo, `docker-compose.yml`, SQL DDL, Hexagonal Ports, 4 Microservices, CLI & Web UI i18n EN/VI, bộ test pass |
| **Giai đoạn 1** | **Hạ tầng Dữ liệu Thật & Đồng bộ 3 Tầng** | Tuần 1 – 2 | Tiếp theo | Adapters thật cho PostgreSQL, MinIO, Qdrant, Redis Streams + Saga chống lệch dữ liệu |
| **Giai đoạn 2** | **Pipeline Đọc PDF Học thuật Chuyên sâu** | Tuần 3 – 4 | Chờ | Docling 2-cột, giữ bảng Markdown & LaTeX, OCR Việt-Anh, trích xuất `bbox` & BibTeX/DOI |
| **Giai đoạn 3** | **Động cơ RAG Đa ngôn ngữ & Trích xuất** | Tuần 5 – 6 | Chờ | `bge-m3` (Dense+Sparse), `bge-reranker-v2-m3`, dịch/mở rộng truy vấn Vi↔En, `LiteLLM`, Streaming |
| **Giai đoạn 4** | **Bảo mật RBAC, CLI Nâng cao & Web Split-Screen** | Tuần 7 – 8 | Chờ | Next.js Split-Screen (EN/VI) + `react-pdf` highlight trang, Chunk Editor UI, Admin Dashboard, CLI batch |
| **Giai đoạn 5** | **Đánh giá RAGAS, Observability & Production** | Tuần 9 – 10 | Chờ | Bộ test vàng Anh-Việt + `RAGAS`, `Langfuse`/OTel, Semantic Cache, GHCR CI/CD |

### Luồng phụ thuộc giữa các giai đoạn

```text
[Giai đoạn 0: Base Architecture + EN/VI UI/CLI Core]
        │
        ▼
[Giai đoạn 1: Postgres + MinIO + Qdrant + Redis Adapters]
        │
        ├───────────────────────────────┐
        ▼                               ▼
[Giai đoạn 2: Docling PDF & OCR]   [Giai đoạn 3: BGE-M3 + Rerank + LiteLLM]
        │                               │
        └───────────────┬───────────────┘
                        ▼
        [Giai đoạn 4: Next.js Split-Screen UI + Full CLI + Auth Hardening]
                        │
                        ▼
        [Giai đoạn 5: RAGAS Eval + Langfuse + Semantic Cache + Prod CI/CD]
```

---

## Chi tiết từng Giai đoạn Phát triển

### Giai đoạn 1: Kết nối Hạ tầng Dữ liệu Thật & Đồng bộ 3 Tầng (Tuần 1 – 2)

**Mục tiêu:** Thay thế bộ In-Memory Adapters ở Giai đoạn 0 bằng các Adapters kết nối tới PostgreSQL, MinIO, Qdrant và Redis thật trong Docker Compose; đảm bảo thêm/sửa/xóa tài liệu không bao giờ để lại rác vector hoặc file mồ côi.

#### Danh sách công việc chi tiết
1. **PostgreSQL Adapter & Migration (`adapters/postgres.py`)**:
   - Cài đặt `SQLAlchemy 2.0` + `psycopg`/`asyncpg` + `Alembic`.
   - Khởi tạo migration đầu tiên khớp với [001_init_schema.sql](../deploy/postgres/001_init_schema.sql) (bao gồm `users.preferred_language`).
   - Hiện thực đầy đủ `MetadataRepositoryPort` (bao gồm cả bảng `chunks_metadata` để phục vụ Chunk Editor UI sau này).
2. **MinIO Object Storage Adapter (`adapters/minio_storage.py`)**:
   - Dùng `minio` SDK tự động khởi tạo bucket `MINIO_BUCKET` khi service startup.
   - Hỗ trợ streaming upload/download file PDF dung lượng lớn và sinh **Presigned GET URL** có thời hạn để Web UI mở trực tiếp file PDF mà không phải proxy byte qua backend.
3. **Qdrant Hybrid Vector Adapter (`adapters/qdrant_store.py`)**:
   - Tạo Collection riêng cho từng Topic KB (`kb_{slug}`) với 2 named vectors:
     - `dense`: 1024 chiều (chuẩn `BAAI/bge-m3`), metric `Cosine`.
     - `sparse`: `SparseVectorParams` phục vụ từ khóa chính xác (thuật toán, mã hiệu, tên tác giả).
   - Tạo **Payload Indexes** trên `doc_id`, `publication_year`, `is_reference_section`, `language` để tăng tốc bộ lọc.
   - Dùng Qdrant Hybrid `Prefetch` + `FusionQuery(Fusion.RRF)` thay thế phép tính RRF trong RAM.
4. **Redis Streams Job Queue (`adapters/redis_queue.py`)**:
   - Dùng Redis Streams (`XADD`, `XGROUP CREATE`, `XREADGROUP`, `XACK`) để hỗ trợ chạy nhiều `ingestion-worker` song song.
   - Bổ sung cơ chế retry tối đa 3 lần (exponential backoff) và đẩy job lỗi vào Dead-Letter Stream (`dlq:ingestion`).
5. **Cơ chế Outbox / Compensation cho Đồng bộ 3 Tầng**:
   - Ghi nhận trạng thái đồng bộ vào bảng `ingestion_jobs` trước khi gọi mạng sang MinIO/Qdrant.
   - Xây dựng cron job đối soát định kỳ (Reconciliation Script) phát hiện và dọn dẹp các vector hoặc file raw mồ côi nếu có crash giữa chừng.

#### Tiêu chí nghiệm thu (Acceptance Criteria)
- Chạy `docker compose up -d` khởi động thành công toàn bộ 10 containers với trạng thái `healthy`.
- Upload 1 file PDF thật qua `POST /api/v1/kbs/{id}/documents` -> file xuất hiện trên MinIO Console (`:9001`), bản ghi xuất hiện trong PostgreSQL, và vector xuất hiện trên Qdrant Dashboard (`:6333/dashboard`).
- Xóa tài liệu hoặc xóa cả Topic KB -> số lượng points trên Qdrant và object trên MinIO về `0`.
- Khởi động lại container `kb-manager` hoặc `ingestion-worker` không làm mất dữ liệu hay mất job đang chờ.

---

### Giai đoạn 2: Pipeline Đọc PDF Học thuật Chuyên sâu (Tuần 3 – 4)

**Mục tiêu:** Nâng cấp `PDFParserPort` và `AcademicHierarchicalChunker` để xử lý chính xác các bài báo khoa học 2 cột, bảng biểu, công thức toán và tài liệu tiếng Việt scan.

#### Danh sách công việc chi tiết
1. **Docling / PyMuPDF4LLM Layout Parser (`adapters/docling_parser.py`)**:
   - Tích hợp `Docling` (hoặc fallback `PyMuPDF4LLM` cho máy cấu hình nhẹ) để đọc đúng thứ tự cột trong bài báo chuẩn IEEE/ACM/ACL/NeurIPS.
   - Chuyển đổi bảng biểu phức tạp sang **Markdown Table** nguyên vẹn thay vì làm vỡ hàng/cột thành chuỗi chữ rời rạc.
   - Bảo toàn công thức toán dạng LaTeX (`$...$`, `$$...$$`).
2. **OCR Đa ngôn ngữ (Anh + Việt) cho PDF Scan**:
   - Tự động phát hiện trang PDF không có text layer (`text_length < threshold`) và kích hoạt OCR (`Surya OCR` hoặc `Tesseract` với gói `vie+eng`).
3. **Trích xuất Tọa độ Highlight (`Bounding Box`)**:
   - Mở rộng `ParsedPage` và `ChunkRecord` thêm trường `bboxes: list[dict]` (`page`, `x0`, `y0`, `x1`, `y1`) để Web UI khoanh vùng chính xác đoạn trích trên trang PDF gốc.
4. **Tự động Trích xuất Metadata Thư mục (Bibliographic Extraction)**:
   - Tự động nhận diện `DOI`, `Title`, `Authors`, `Publication Year` từ trang 1 của PDF (kết hợp regex DOI + gọi API Crossref/Semantic Scholar nếu bật mạng).
5. **Tinh chỉnh Chiến lược Chunking Học thuật**:
   - Bổ sung rule giữ nguyên khối bảng (không cắt đôi bảng Markdown giữa 2 chunk).
   - Bóc tách riêng các mục `Abstract`, `Method`, `Results/Experiments`, `Limitations`, và gắn cờ `is_reference_section=True` cho `References`/`Tài liệu tham khảo`.

#### Tiêu chí nghiệm thu (Acceptance Criteria)
- Đọc chính xác tập kiểm thử gồm tối thiểu 10 tài liệu thực tế: paper 2 cột tiếng Anh có bảng số liệu, luận văn/bài báo tiếng Việt có dấu, paper có công thức LaTeX, và 1 PDF scan.
- Bảng số liệu sau khi parse giữ nguyên cấu trúc cột/hàng ở định dạng Markdown.
- Số trang (`page_number`) và tọa độ `bbox` trên mỗi `ChunkRecord` khớp với trang PDF gốc 100%.

---

### Giai đoạn 3: Động cơ RAG Đa ngôn ngữ & Trích xuất Chính xác (Tuần 5 – 6)

**Mục tiêu:** Thay `DeterministicMultilingualAIAdapter` bằng bộ mô hình AI thực chiến cho phép Researcher hỏi bằng tiếng Việt trên kho paper tiếng Anh (và ngược lại) với độ chính xác trích dẫn cao.

#### Danh sách công việc chi tiết
1. **Embedding & Reranking Đa ngôn ngữ (`BAAI/bge-m3` + `bge-reranker-v2-m3`)**:
   - Đóng gói model server riêng hoặc chạy trong `rag-query` / `ingestion-worker` (hỗ trợ cả CPU lẫn CUDA GPU).
   - Sử dụng một lần forward qua `bge-m3` để sinh đồng thời cả **Dense Vector** (1024-dim) và **Lexical Sparse Weights** đưa vào Qdrant.
   - Dùng `bge-reranker-v2-m3` chấm điểm lại Top-25 kết quả ứng viên xuống Top-5/Top-8 đưa cho LLM.
2. **Cross-Lingual Query Expansion (Mở rộng truy vấn Anh ↔ Việt)**:
   - Thêm bước nhẹ chuẩn hóa/dịch thuật thuật ngữ học thuật hai chiều (ví dụ: câu hỏi tiếng Việt sinh thêm câu truy vấn tiếng Anh tương đương) khi tìm kiếm trong Topic KB đa ngôn ngữ để tăng Recall ở pha Sparse/BM25.
3. **LLM Gateway linh hoạt qua `LiteLLM`**:
   - Cho phép chuyển đổi nóng bằng biến môi trường `.env`:
     - **Local 100% (Bảo mật tối đa)**: `Ollama` (`qwen2.5:7b-instruct` / `qwen2.5:14b`) hoặc `vLLM`.
     - **Cloud API (Tốc độ cao)**: Google `Gemini` hoặc `OpenAI`.
   - Hỗ trợ **Server-Sent Events (SSE) Streaming** tại `POST /api/v1/query/stream` để Web UI và CLI hiển thị chữ theo thời gian thực.
4. **Chế độ Trích xuất & So sánh Chuyên sâu cho Researcher**:
   - **Mode `extract`**: Không gọi LLM sinh chữ, trả về bảng các đoạn trích nguyên văn + bảng số liệu kèm link trang PDF.
   - **Mode `synthesize`**: Tổng hợp câu trả lời theo ngôn ngữ mong muốn (`vi` hoặc `en`), ép buộc prompt trích dẫn `[Tên bài báo, Trang X]`.
   - **Mode `compare`**: Trích xuất ma trận so sánh (Phương pháp, Dataset, Metric, Ưu/Nhược điểm) giữa các bài báo được truy xuất.
   - **Citation Grounding Verifier**: Hậu kiểm tra mỗi `[Tên bài báo, Trang X]` trong câu trả lời có thực sự tồn tại trong danh sách `citations` đã truy xuất hay không (tránh LLM bịa số trang).

#### Tiêu chí nghiệm thu (Acceptance Criteria)
- Truy vấn bằng tiếng Việt vào Topic KB chỉ chứa bài báo tiếng Anh trả về đúng đoạn trích liên quan ở Top-3.
- Chạy được cả 2 cấu hình `AI_PROVIDER=ollama` (local) và `AI_PROVIDER=gemini` (hoặc `openai`) chỉ bằng đổi `.env`.
- Mọi trích dẫn `[Doc, Page]` trong câu trả lời `synthesize`/`compare` đều khớp chính xác với `CitationSpan` trả về.

---

### Giai đoạn 4: Bảo mật RBAC, CLI Hoàn chỉnh & Giao diện Web Split-Screen (Tuần 7 – 8)

**Mục tiêu:** Hoàn thiện trải nghiệm sử dụng thực tế song ngữ (**English & Tiếng Việt**) cho cả **Admin**, **Lab Lead**, và **Researcher** trên Web UI lẫn Terminal CLI.

#### Danh sách công việc chi tiết
1. **Hoàn thiện Auth & Bảo mật (`auth-user`)**:
   - Bổ sung **Refresh Token** + cơ chế thu hồi token trên Redis (Token Revocation).
   - Thực thi **Storage & Query Quota**: chặn upload khi người dùng vượt quá `storage_quota_mb`, rate-limit theo user tại Gateway/Service.
   - API quản lý khóa cá nhân (Personal API Key) để researcher dùng script/CLI không cần đăng nhập lại liên tục.
2. **Giao diện Web Split-Screen Song ngữ (`clients/web-ui` — Next.js + TailwindCSS)**:
   - Kết nối `LanguageProvider`, `LanguageSwitcher` (`EN | Tiếng Việt`), và `ResearchWorkspaceShell` đã dựng ở Giai đoạn 0 vào API thật và `PATCH /api/v1/auth/preferences`.
   - **Màn hình Workspace (Split-Screen)**:
     - *Cột trái*: Bộ chọn 1 hoặc nhiều Topic KB, bộ lọc Năm xuất bản / Tác giả / Ngôn ngữ, chuyển đổi chế độ `Extract` / `Synthesize` / `Compare`, khung chat hiển thị câu trả lời streaming kèm các thẻ trích dẫn bấm được.
     - *Cột phải*: Tích hợp `react-pdf` đọc file PDF từ MinIO Presigned URL; khi bấm vào trích dẫn `[Paper A, Page 4]`, trình xem PDF tự động **nhảy đúng tới trang 4 và highlight vùng `bbox`**.
   - **Màn hình Quản lý Database Chủ đề (Topic KB Studio)**:
     - Kéo-thả upload hàng loạt nhiều PDF, xem thanh trạng thái realtime (`pending` -> `parsing` -> `embedding` -> `ready`).
     - **Chunk Inspector & Editor**: Xem toàn bộ các chunk của một tài liệu, sửa tay các đoạn lỗi OCR/ký tự và bấm "Re-embed Chunk", hoặc bấm "Re-index KB".
   - **Admin Dashboard**: Quản lý tài khoản, cấp role (`system_admin`, `lab_lead`, `researcher`), điều chỉnh quota, theo dõi hàng đợi Redis/Dead-letter jobs (đầy đủ EN/VI).
3. **Hoàn thiện CLI `rlens` (`clients/cli`)**:
   - Dùng `Rich` hiển thị bảng biểu, highlight trích dẫn đẹp trên terminal với cả `--ui-lang en` và `--ui-lang vi`.
   - Bổ sung lệnh nạp hàng loạt cả thư mục: `rlens doc import-dir ./papers/ --kb <slug> --recursive --wait`.
   - Hỗ trợ xuất kết quả trích xuất ra Markdown/BibTeX (`--export notes.md`) để researcher dán thẳng vào Obsidian/Notion/Overleaf.

#### Tiêu chí nghiệm thu (Acceptance Criteria)
- Người dùng mở Web UI tại `http://localhost:3000`, đăng nhập, chuyển đổi mượt giữa **English** và **Tiếng Việt**, tạo Topic KB mới, kéo-thả 3 PDF, hỏi và bấm vào trích dẫn để PDF viewer bên phải nhảy đúng trang.
- Tài khoản `viewer` chỉ thấy nút tìm kiếm/hỏi đáp; nút Upload/Sửa/Xóa bị vô hiệu hóa cả ở UI lẫn API (`403 Forbidden`).
- CLI `rlens doc import-dir` nạp thành công cả thư mục PDF và xuất file ghi chú Markdown.

---

### Giai đoạn 5: Kiểm định Chất lượng RAG, Tối ưu Hiệu năng & Production DevOps (Tuần 9 – 10)

**Mục tiêu:** Đưa hệ thống đạt chuẩn vận hành ổn định, đo lường được độ chính xác định lượng và tự động hóa CI/CD trên GitHub.

#### Danh sách công việc chi tiết
1. **Bộ kiểm thử Đánh giá Chất lượng RAG (`RAGAS` Benchmark)**:
   - Xây dựng bộ dữ liệu vàng (Golden Dataset) gồm 50–100 cặp Câu hỏi (Anh & Việt) – Đoạn trích chuẩn – Câu trả lời chuẩn trên tập paper mẫu.
   - Tự động đo 4 chỉ số: `Context Precision`, `Context Recall`, `Faithfulness` (độ trung thực không bịa đặt), `Answer Relevancy`.
2. **Observability & Distributed Tracing**:
   - Tích hợp `Langfuse` (hoặc `OpenTelemetry` + `Prometheus`/`Grafana`) để theo dõi độ trễ từng bước: `Vector Search ms` vs `Rerank ms` vs `LLM TTFT ms`, lượng token tiêu thụ theo từng user/chủ đề.
3. **Tối ưu Tốc độ với Semantic Cache trên Redis**:
   - Cache kết quả truy vấn theo cặp `(kb_id, query_embedding)` khi độ tương đồng > 0.96.
   - **Cơ chế Invalidation thông minh**: Khi có bất kỳ thao tác `upload_document`, `update_chunk`, `delete_document` nào trên `kb_id`, tự động xóa cache liên quan tới `kb_id` đó để không trả kết quả cũ.
4. **Sao lưu Dữ liệu & Production GitHub Actions**:
   - Viết script backup đồng bộ 3 tầng (`pg_dump` + MinIO `mc mirror` + Qdrant Snapshot API).
   - Mở rộng `.github/workflows/ci.yml`: thêm `ruff` lint, `mypy`, kiểm tra TypeScript Web UI (`tsc --noEmit` / `next build`), build & push multi-service Docker images lên **GitHub Container Registry (GHCR)** khi gắn tag release (`v*.*.*`).

#### Tiêu chí nghiệm thu (Acceptance Criteria)
- Điểm đánh giá `RAGAS` trên tập test vàng đạt ngưỡng mục tiêu (`Faithfulness >= 0.85`, `Context Recall >= 0.80`).
- Truy vấn lặp lại từ Semantic Cache phản hồi dưới `150 ms`, và tự động làm mới ngay sau khi xóa/sửa tài liệu trong KB đó.
- GitHub Actions chạy xanh toàn bộ pipeline test + lint + build Docker images cho cả 4 microservices và Web UI.

---

## Phân tích Rủi ro Kỹ thuật & Biện pháp Phòng ngừa

| Rủi ro | Mức độ ảnh hưởng | Biện pháp giảm thiểu |
| :--- | :---: | :--- |
| **Lệch dữ liệu giữa MinIO / Postgres / Qdrant** khi worker crash giữa chừng | Cao | Dùng `ingestion_jobs` tracking + Rollback khi upload lỗi + Script đối soát định kỳ ở Giai đoạn 1. |
| **PDF scan chất lượng kém hoặc công thức toán vỡ chữ** | Trung bình | Lưu song song file gốc trên MinIO + xây **Chunk Inspector & Editor** ở Giai đoạn 4 để researcher sửa trực tiếp và re-embed từng chunk. |
| **Chi phí RAM/VRAM cao khi chạy local `Docling` + `bge-m3` + `Ollama`** | Cao | Cho phép tách profile trong `docker-compose.yml` (`local-gpu` vs `cloud-api`), dùng `LiteLLM` chuyển sang Gemini/OpenAI khi máy yếu. |
| **LLM tự bịa số trang hoặc trộn kiến thức ngoài tài liệu** | Cao | Bắt buộc có **Extract Mode** (không dùng LLM) và **Citation Grounding Verifier** kiểm tra chéo số trang trong Giai đoạn 3. |
