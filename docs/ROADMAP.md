# ResearchLens-Based-RAG — Detailed Phase-by-Phase Development Roadmap

> **Language / Ngôn ngữ:** **English** | [Tiếng Việt](ROADMAP.vi.md)

This roadmap defines the complete delivery plan for **ResearchLens-Based-RAG** beyond **Phase 0 (Base Foundation)**. It spans **5 structured phases** (estimated 10 weeks for 1–2 full-stack/AI engineers), including concrete engineering tasks, acceptance criteria, dependency order, and risk mitigations.

---

## Milestone Summary & Progress

| Phase | Name | Est. Duration | Status | Core Deliverables |
| :--- | :--- | :---: | :---: | :--- |
| **Phase 0** | **Base Architecture & Bilingual Foundation** | Done | Completed | Monorepo, `docker-compose.yml`, SQL DDL, Hexagonal Ports, 4 Microservices, EN/VI CLI & Web UI i18n, passing test suite |
| **Phase 1** | **Live Data Infrastructure & 3-Tier Sync** | Weeks 1–2 | Next | Real adapters for PostgreSQL, MinIO, Qdrant, Redis Streams + Outbox/Saga consistency |
| **Phase 2** | **Academic PDF Intelligence Pipeline** | Weeks 3–4 | Planned | Docling 2-column layout, Markdown tables, LaTeX math, EN/VI OCR, `bbox` & DOI/BibTeX extraction |
| **Phase 3** | **Multilingual RAG & Grounded Extraction** | Weeks 5–6 | Planned | `bge-m3` (Dense+Sparse), `bge-reranker-v2-m3`, EN↔VI query expansion, `LiteLLM`, SSE streaming |
| **Phase 4** | **RBAC Hardening, Full CLI & Split-Screen UI** | Weeks 7–8 | Planned | Full Next.js Split-Screen + `react-pdf` page highlighting, Chunk Editor UI, Admin Console, batch CLI |
| **Phase 5** | **RAGAS Evaluation, Observability & Prod DevOps** | Weeks 9–10 | Planned | Bilingual golden QA dataset + `RAGAS`, `Langfuse`/OTel, Redis Semantic Cache, GHCR CI/CD |

### Phase Dependency Flow

```text
[Phase 0: Base Architecture + EN/VI UI/CLI Core]
        │
        ▼
[Phase 1: Postgres + MinIO + Qdrant + Redis Adapters]
        │
        ├───────────────────────────────┐
        ▼                               ▼
[Phase 2: Docling PDF & OCR]      [Phase 3: BGE-M3 + Rerank + LiteLLM]
        │                               │
        └───────────────┬───────────────┘
                        ▼
        [Phase 4: Next.js Split-Screen UI + Full CLI + Auth Hardening]
                        │
                        ▼
        [Phase 5: RAGAS Eval + Langfuse + Semantic Cache + Prod CI/CD]
```

---

## Phase-by-Phase Engineering Plan

### Phase 1: Live Data Infrastructure & 3-Tier Synchronization (Weeks 1–2)

**Objective:** Replace the Phase 0 in-memory adapters with production adapters connected to PostgreSQL, MinIO, Qdrant, and Redis inside Docker Compose, guaranteeing zero orphan vectors or dangling raw objects across CRUD operations.

#### Detailed Tasks
1. **PostgreSQL Adapter & Migrations (`adapters/postgres.py`)**:
   - Configure `SQLAlchemy 2.0` + `asyncpg`/`psycopg` + `Alembic`.
   - Generate the initial migration matching [001_init_schema.sql](../deploy/postgres/001_init_schema.sql) (including `users.preferred_language`).
   - Implement `MetadataRepositoryPort` fully, adding a `chunks_metadata` table to power the Chunk Inspector UI.
2. **MinIO Object Storage Adapter (`adapters/minio_storage.py`)**:
   - Auto-provision `MINIO_BUCKET` on service startup via the `minio` SDK.
   - Support streaming uploads/downloads for large PDFs and issue time-limited **Presigned GET URLs** so the Web UI renders PDFs directly without proxying bytes through API servers.
3. **Qdrant Hybrid Vector Adapter (`adapters/qdrant_store.py`)**:
   - Provision one isolated Collection per Topic KB (`kb_{slug}`) with two named vector spaces:
     - `dense`: 1024-dim (`BAAI/bge-m3`), `Cosine` distance.
     - `sparse`: `SparseVectorParams` for exact algorithmic terms, identifiers, and author/citation matching.
   - Create **Payload Indexes** on `doc_id`, `publication_year`, `is_reference_section`, and `language`.
   - Execute Qdrant Hybrid `Prefetch` + `FusionQuery(Fusion.RRF)` natively.
4. **Redis Streams Job Queue (`adapters/redis_queue.py`)**:
   - Use Redis Streams (`XADD`, `XGROUP CREATE`, `XREADGROUP`, `XACK`) for horizontally scaled `ingestion-worker` instances.
   - Add exponential backoff retries (max 3 attempts) and route permanent failures to `dlq:ingestion`.
5. **Outbox / Compensation & Reconciliation**:
   - Track synchronization state in `ingestion_jobs` prior to remote MinIO/Qdrant mutations.
   - Add a scheduled reconciliation job that detects and cleans up orphan vectors or raw objects left by mid-flight worker crashes.

#### Acceptance Criteria
- `docker compose up -d` brings all 10 containers to `healthy`.
- Uploading a real PDF via `POST /api/v1/kbs/{id}/documents` persists the file in MinIO (`:9001`), row in PostgreSQL, and points in Qdrant (`:6333/dashboard`).
- Deleting a document or an entire Topic KB drops Qdrant points and MinIO objects to `0`.
- Restarting `kb-manager` or `ingestion-worker` mid-queue loses zero queued jobs.

---

### Phase 2: Academic PDF Intelligence Pipeline (Weeks 3–4)

**Objective:** Upgrade `PDFParserPort` and `AcademicHierarchicalChunker` to accurately parse two-column scientific papers, dense tables, mathematical formulas, and scanned Vietnamese/English PDFs.

#### Detailed Tasks
1. **Docling / PyMuPDF4LLM Layout Parser (`adapters/docling_parser.py`)**:
   - Integrate `Docling` (with lightweight `PyMuPDF4LLM` fallback) to preserve multi-column reading order in IEEE/ACM/ACL/NeurIPS papers.
   - Convert complex tables into intact **Markdown tables** instead of flattening columns into unreadable text.
   - Preserve mathematical equations as LaTeX (`$...$`, `$$...$$`).
2. **Bilingual OCR Fallback (English + Vietnamese)**:
   - Detect scanned pages lacking a text layer (`text_length < threshold`) and invoke OCR (`Surya OCR` or `Tesseract` with `vie+eng`).
3. **Bounding-Box Coordinate Extraction (`bbox`)**:
   - Extend `ParsedPage` and `ChunkRecord` with `bboxes: list[dict]` (`page`, `x0`, `y0`, `x1`, `y1`) so the Split-Screen PDF viewer highlights exact source regions.
4. **Automatic Bibliographic Metadata Extraction**:
   - Extract `DOI`, `Title`, `Authors`, and `Publication Year` from page 1 (via regex + optional Crossref/Semantic Scholar enrichment).
5. **Academic Chunking Refinements**:
   - Keep Markdown tables atomic (never split a table across two chunks).
   - Detect `Abstract`, `Method`, `Results/Experiments`, `Limitations`, and flag `References`/`Tài liệu tham khảo` with `is_reference_section=True`.

#### Acceptance Criteria
- Cleanly parses a benchmark corpus of >= 10 real academic PDFs: 2-column English papers with tables, Vietnamese theses with diacritics, math-heavy papers, and scanned PDFs.
- Extracted tables retain valid Markdown column/row alignment.
- `page_number` and `bbox` coordinates on each `ChunkRecord` match the original PDF page 100%.

---

### Phase 3: Multilingual RAG Engine & Grounded Extraction (Weeks 5–6)

**Objective:** Replace `DeterministicMultilingualAIAdapter` with production multilingual models so researchers can query in Vietnamese across English papers (and vice versa) with verified page citations.

#### Detailed Tasks
1. **Multilingual Embedding & Reranking (`BAAI/bge-m3` + `bge-reranker-v2-m3`)**:
   - Run model inference (CPU or CUDA GPU) to emit both **Dense Vectors** (1024-dim) and **Lexical Sparse Weights** in a single `bge-m3` pass.
   - Rerank top-25 hybrid candidates down to top-5/top-8 using `bge-reranker-v2-m3`.
2. **Cross-Lingual Query Expansion (EN ↔ VI)**:
   - Add lightweight bilingual academic term translation/expansion so Vietnamese queries match sparse English keywords (and vice versa) across multi-language KBs.
3. **Flexible LLM Gateway via `LiteLLM`**:
   - Switch providers purely via `.env`:
     - **100% Local (Privacy-first)**: `Ollama` (`qwen2.5:7b-instruct` / `qwen2.5:14b`) or `vLLM`.
     - **Cloud API**: Google `Gemini` or `OpenAI`.
   - Expose **Server-Sent Events (SSE) Streaming** at `POST /api/v1/query/stream` for real-time token rendering.
4. **Researcher Query Modes & Citation Grounding Verifier**:
   - **`extract`**: Zero LLM generation; returns verbatim passages and tables with page links.
   - **`synthesize`**: Generates grounded answers in the requested language (`en` or `vi`) with strict `[Doc Title, Page X]` citations.
   - **`compare`**: Produces structured multi-paper comparison matrices (Method, Dataset, Metrics, Limitations).
   - **Citation Verifier**: Post-validates every `[Doc, Page]` citation emitted by the LLM against retrieved `CitationSpan` records.

#### Acceptance Criteria
- Vietnamese queries against an English-only Topic KB surface the right passages in Top-3.
- Both `AI_PROVIDER=ollama` and `AI_PROVIDER=gemini`/`openai` work via `.env` without code changes.
- Every citation emitted in `synthesize`/`compare` maps to a verified retrieved `CitationSpan`.

---

### Phase 4: RBAC Hardening, Complete CLI & Bilingual Split-Screen Web UI (Weeks 7–8)

**Objective:** Deliver a polished bilingual (`EN | Tiếng Việt`) experience for `system_admin`, `lab_lead`, and `researcher` across both Web UI and CLI.

#### Detailed Tasks
1. **Auth & Quota Hardening (`auth-user`)**:
   - Add **Refresh Token rotation** + Redis token revocation list.
   - Enforce per-user `storage_quota_mb` on uploads and per-user rate limiting.
   - Support Personal API Keys for automated CLI scripts.
2. **Bilingual Next.js Split-Screen UI (`clients/web-ui`)**:
   - Wire the Phase 0 `LanguageProvider`, `LanguageSwitcher`, and `ResearchWorkspaceShell` to live Gateway APIs and user `preferred_language` persistence.
   - **Split-Screen Workspace**: Left column for multi-KB selection, filters, mode toggle, and streaming citations; Right column integrating `react-pdf` with MinIO Presigned URLs to **jump directly to the cited page and highlight `bbox`**.
   - **Topic KB Studio & Chunk Inspector**: Drag-and-drop multi-PDF upload with live status updates, plus inline **Chunk Editor** to fix OCR typos and trigger re-embedding.
   - **Admin Console**: Manage users, roles, storage quotas, and Redis/DLQ ingestion queues (fully localized in EN/VI).
3. **Complete `rlens` CLI (`clients/cli`)**:
   - Rich terminal formatting for tables and highlighted citations in both `--ui-lang en` and `--ui-lang vi`.
   - Batch folder ingestion (`rlens doc import-dir ./papers --kb <slug> --recursive --wait`) and Markdown/BibTeX export (`--export notes.md`).

#### Acceptance Criteria
- End-to-end Web UI flow works in both **English** and **Tiếng Việt**: sign in, toggle `EN | Tiếng Việt`, create a KB, upload 3 PDFs, run a query, and click a citation to jump the PDF viewer to the exact page.
- `viewer` members see read-only controls and receive `403 Forbidden` on write endpoints.
- `rlens doc import-dir` ingests folders reliably and exports citation notes.

---

### Phase 5: RAGAS Evaluation, Observability & Production DevOps (Weeks 9–10)

**Objective:** Quantify retrieval/generation quality, add distributed tracing and caching, and automate production releases.

#### Detailed Tasks
1. **Automated RAG Quality Benchmark (`RAGAS`)**:
   - Curate a bilingual (EN + VI) Golden Evaluation Dataset (50–100 Q&A + ground-truth page spans).
   - Measure `Context Precision`, `Context Recall`, `Faithfulness`, and `Answer Relevancy` automatically.
2. **Observability & Tracing**:
   - Integrate `Langfuse` or `OpenTelemetry` + `Prometheus`/`Grafana` to track per-stage latency (`Vector Search`, `Rerank`, `LLM TTFT`) and token usage per user/KB.
3. **Redis Semantic Cache with KB Invalidation**:
   - Cache query responses when `(kb_ids, query_embedding)` similarity exceeds `0.96`.
   - Automatically invalidate cached entries for a `kb_id` on any document upload, edit, chunk update, or deletion.
4. **Automated Backups & Production GitHub Actions**:
   - Add 3-tier backup scripts (`pg_dump` + MinIO `mc mirror` + Qdrant Snapshot API).
   - Extend `.github/workflows/ci.yml` with `ruff`, `mypy`, Web UI `tsc --noEmit` / `next build`, and multi-service Docker image publishing to **GHCR** on version tags (`v*.*.*`).

#### Acceptance Criteria
- `RAGAS` evaluation hits target thresholds (`Faithfulness >= 0.85`, `Context Recall >= 0.80`).
- Semantic cache hits respond in `< 150 ms` and invalidate immediately after KB mutations.
- GitHub Actions builds and tests all backend services, CLI, and Web UI cleanly.

---

## Technical Risk & Mitigation Matrix

| Risk | Impact | Mitigation |
| :--- | :---: | :--- |
| **Cross-tier drift (MinIO / Postgres / Qdrant)** on worker crash | High | `ingestion_jobs` tracking + upload rollback + Phase 1 reconciliation script. |
| **Noisy OCR or broken math equations** in scanned PDFs | Medium | Always preserve raw PDFs in MinIO + provide Phase 4 **Chunk Editor** to patch text and re-embed individual chunks. |
| **High local RAM/VRAM usage** (`Docling` + `bge-m3` + `Ollama`) | High | Support `local-gpu` vs `cloud-api` Docker profiles and `LiteLLM` switching to Gemini/OpenAI. |
| **LLM fabricating page citations** | High | Always offer zero-LLM **`extract` mode** + Phase 3 **Citation Grounding Verifier**. |
