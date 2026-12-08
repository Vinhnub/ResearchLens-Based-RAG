# ResearchLens-Based-RAG — Base Architecture Guide

> **Language / Ngôn ngữ:** **English** | [Tiếng Việt](ARCHITECTURE.vi.md)

This document describes the **Microservice + Hexagonal (Ports & Adapters)** foundational architecture built in Phase 0 so the team can swap in production infrastructure adapters without rewriting core business logic.

---

## 1. Microservice Architecture Overview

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

### Strict Two-Layer Separation per Microservice
Each service under `services/<service-name>` is cleanly split into:
- **`service.py` (Pure Domain Layer)**: Depends only on the Python standard library, `pydantic` v2, and the `Port` interfaces in `libs/common/researchlens_common/ports`. Zero dependency on `FastAPI` or concrete DB drivers, enabling instant local testing and simulation.
- **`main.py` (HTTP / ASGI Adapter)**: Initializes `FastAPI`, loads `BaseServiceSettings.from_env()`, maps `ResearchLensError` exceptions to HTTP status codes, and injects concrete adapters into the domain service.

---

## 2. Three-Tier Data Synchronization (Raw + Metadata + Vector)

To prevent **orphan vectors** or cross-database drift when researchers create, edit, or delete topic knowledge bases and PDFs, every **Topic Knowledge Base** maps consistently across three storage tiers:

| Storage Tier | Topic Scoping Key | Stored Data |
| :--- | :--- | :--- |
| **Raw Storage (`RawStoragePort` / MinIO)** | Prefix `kbs/{kb_id}/` | Original PDFs (`raw/{doc_id}.pdf`) and extracted Markdown (`parsed/{doc_id}.md`). |
| **Metadata DB (`MetadataRepositoryPort` / PostgreSQL)** | Tables `topic_knowledge_bases`, `documents`, `kb_memberships` | Topic configuration, authors, year, DOI, ingestion status (`pending` -> `parsing` -> `embedding` -> `ready`/`failed`), and RBAC permissions. |
| **Vector DB (`VectorStorePort` / Qdrant)** | Isolated Collection `kb_{slug}` | Dense vectors + Sparse lexical terms + filterable payloads (`publication_year`, `authors`, `page_number`, `section_title`, `is_reference_section`). |

### Synchronized CRUD Workflows in `KBManagerService`
1. **Create Topic KB (`create_kb`)**: Persists KB metadata first, then provisions a dedicated Vector Collection. If collection provisioning fails, metadata is rolled back and `StorageSyncError` is raised.
2. **Upload Document (`upload_document`)**: Stores raw PDF bytes in `RawStoragePort`, writes a `pending` document record, and publishes an `IngestionJobMessage` to `JobQueuePort`. Any metadata/queue failure rolls back the raw object.
3. **Edit Metadata or Fix OCR Chunk Text**:
   - `update_document_metadata`: Updates PostgreSQL metadata and propagates `doc_title`, `publication_year`, `authors`, and `language` across all indexed chunks in Vector DB.
   - `update_chunk_content`: Saves corrected chunk text and enqueues `UPDATE_CHUNK_VECTOR` so `ingestion-worker` recomputes embeddings and updates the vector store.
4. **Re-index Topic KB (`trigger_reindex_kb`)**: Re-queues `REINDEX_KB` jobs from stored raw PDFs in MinIO without requiring re-upload.
5. **Delete Document / Delete KB (`delete_document` / `delete_kb`)**: Executes ordered cleanup across Vector DB -> Raw/Parsed Storage -> Metadata DB, returning a `TierSyncReport` confirming each tier's outcome.

---

## 3. Role-Based Access Control (`RBACPolicy`)

| Action | `system_admin` | `lab_lead` | `researcher` |
| :--- | :---: | :---: | :---: |
| Manage users, change roles, list all accounts | Yes | No | No |
| Create **Private Topic KBs** and manage own documents | Yes | Yes | Yes |
| Create **Shared Topic KBs** for research groups | Yes | Yes | No |
| Grant `viewer` / `editor` memberships on a KB | Yes | Owned / managed KBs | Owned KBs |
| Read & Query (`EXTRACT`, `SYNTHESIZE`, `COMPARE`) | All KBs | Owned / Shared / Public | Owned / Shared / Public |
| Upload / Edit / Delete documents in a Shared KB | Yes | When `owner`/`editor` | Only when granted `editor` |

---

## 4. API Endpoints & Traefik Gateway Routing (`:8000`)

| Microservice | Gateway Route Prefix | Primary Endpoints |
| :--- | :--- | :--- |
| **`auth-user`** (`:8001`) | `/api/v1/auth/*`, `/api/v1/users/*`, `/api/v1/kbs/*/members` | `POST /api/v1/auth/register`, `POST /api/v1/auth/login`, `GET /api/v1/auth/me`, `PATCH /api/v1/auth/preferences`, `GET /api/v1/users`, `PATCH /api/v1/users/{user_id}/role`, `POST /api/v1/kbs/{kb_id}/members` |
| **`kb-manager`** (`:8002`) | `/api/v1/kbs/*` | `POST /api/v1/kbs`, `GET /api/v1/kbs`, `PATCH /api/v1/kbs/{kb_id}`, `DELETE /api/v1/kbs/{kb_id}`, `POST /api/v1/kbs/{kb_id}/documents`, `GET /api/v1/kbs/{kb_id}/documents`, `PATCH /api/v1/kbs/{kb_id}/documents/{doc_id}`, `DELETE /api/v1/kbs/{kb_id}/documents/{doc_id}`, `PATCH /api/v1/kbs/{kb_id}/chunks/{chunk_id}`, `POST /api/v1/kbs/{kb_id}/reindex` |
| **`ingestion-worker`** (`:8003`) | `/api/v1/worker/*` | `GET /health`, `POST /api/v1/worker/process-next`, `POST /api/v1/worker/drain` |
| **`rag-query`** (`:8004`) | `/api/v1/query` | `GET /health`, `POST /api/v1/query` (supports `mode`: `extract` / `synthesize` / `compare`, `strategy`: `hybrid` / `dense` / `sparse`, `year_from`, `year_to`, `authors`) |

---

## 5. Plugging in Production Adapters

To replace the in-memory reference adapters (`researchlens_common.adapters.memory`) with production infrastructure, implement the corresponding port interfaces under `libs/common/researchlens_common/adapters/`:

1. **PostgreSQL (`MetadataRepositoryPort`)**: Create `adapters/postgres.py` using `SQLAlchemy 2.0` + `asyncpg` aligned with [001_init_schema.sql](../deploy/postgres/001_init_schema.sql).
2. **MinIO (`RawStoragePort`)**: Create `adapters/minio_storage.py` using `minio` or `boto3` targeting `MINIO_ENDPOINT` and `MINIO_BUCKET`.
3. **Qdrant (`VectorStorePort`)**: Create `adapters/qdrant_store.py` using `qdrant-client` with named `dense` + `sparse` vectors and `query_points(..., prefetch=..., query=FusionQuery(fusion=Fusion.RRF))`.
4. **Redis Streams (`JobQueuePort`)**: Create `adapters/redis_queue.py` using Redis Streams (`XADD` / `XREADGROUP`) for horizontally scaled `ingestion-worker` replicas.
5. **Docling PDF Parser (`PDFParserPort`)**: Create `adapters/docling_parser.py` emitting per-page Markdown with preserved tables, LaTeX math, and bounding boxes.
6. **BGE-M3 & LiteLLM (`MultilingualEmbedderPort`, `RerankerPort`, `LLMGeneratorPort`)**: Create `adapters/ai_stack.py` connecting `FlagEmbedding` (`BAAI/bge-m3`, `BAAI/bge-reranker-v2-m3`) and `litellm` (supporting local `Ollama`/`vLLM` and cloud `Gemini`/`OpenAI`).
7. **Dependency Wiring**: Update only `create_app()` in each service's `main.py` — **no domain logic in `service.py` needs modification**.

---

## 6. Bilingual UI/UX & Cross-Lingual RAG Design (EN / VI)

ResearchLens separates **interface localization** from **cross-lingual retrieval**:
- **Web UI Localization (`clients/web-ui/src/i18n/`)**:
  - `TranslationDictionary` enforces strict key parity between English (`dictionaries/en.ts`) and Vietnamese (`dictionaries/vi.ts`).
  - `LanguageProvider` resolves initial locale from `localStorage` or browser `navigator.language`, updates `<html lang>`, and syncs with `ResearchLensClient.setLocale()` (`Accept-Language` header).
  - `LanguageSwitcher` provides one-click `EN | Tiếng Việt` switching across navigation, Topic KB cards, query filters, PDF inspector labels, and error states.
- **CLI Localization (`clients/cli/researchlens_cli/i18n.py`)**:
  - Supports `--ui-lang en|vi` (or `RLENS_UI_LANG`, or persisted login session `ui_lang`).
- **User Preference Persistence (`auth-user`)**:
  - `users.preferred_language` stores each user's default UI/answer language and can be updated via `PATCH /api/v1/auth/preferences`.
- **Cross-Lingual Retrieval (`rag-query`)**:
  - Queries in Vietnamese retrieve English or Vietnamese papers transparently via multilingual embeddings; `response_language` controls whether grounded answers and citations (`Page`/`Trang`, `Section`/`Mục`) render in English or Vietnamese.
