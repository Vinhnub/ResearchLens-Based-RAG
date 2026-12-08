# ResearchLens-Based-RAG

A **microservice-based, bilingual (English / Vietnamese) RAG platform** built specifically for **academic researchers**. It organizes PDF research collections into isolated topic databases, supports cross-lingual search and extraction with page-level citations, and keeps **Raw Storage, Metadata DB, and Vector DB** strictly synchronized.

> **Current Status:** **Phase 0 (Base Architecture & Bilingual Foundation) Complete** — Monorepo layout, Docker Compose stack, PostgreSQL DDL, Hexagonal Ports/Adapters, 4 decoupled microservices (`auth-user`, `kb-manager`, `ingestion-worker`, `rag-query`), bilingual EN/VI CLI (`rlens`), bilingual EN/VI Next.js Web UI foundation, and passing automated test suite.

---

## 1. Documentation (English & Vietnamese)

| Document | English | Tiếng Việt |
| :--- | :--- | :--- |
| **Architecture & Adapter Guide** | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | [docs/ARCHITECTURE.vi.md](docs/ARCHITECTURE.vi.md) |
| **5-Phase Development Roadmap** | [docs/ROADMAP.md](docs/ROADMAP.md) | [docs/ROADMAP.vi.md](docs/ROADMAP.vi.md) |
| **Web UI Foundation** | [clients/web-ui/README.md](clients/web-ui/README.md) | — |

---

## 2. Core Foundational Capabilities

- **Decoupled Microservice Architecture (Hexagonal Ports & Adapters)**:
  - `auth-user` (`:8001`): User registration, HS256 JWT authentication, user language preference (`en`/`vi`), RBAC (`system_admin`, `lab_lead`, `researcher`), and per-topic KB permissions (`viewer`, `editor`, `owner`).
  - `kb-manager` (`:8002`): Multi-topic **Knowledge Base** management with 3-tier synchronized CRUD (`Raw Storage` + `Metadata DB` + `Vector DB`), metadata syncing, OCR chunk editing, and full KB re-indexing.
  - `ingestion-worker` (`:8003`): Asynchronous page-aware PDF parsing and **Parent–Child hierarchical chunking**, automatically flagging `References` / `Tài liệu tham khảo` sections to prevent bibliography noise during retrieval.
  - `rag-query` (`:8004`): Single-topic and federated multi-topic search supporting Hybrid Retrieval (Dense + Sparse + Reciprocal Rank Fusion), reranking, year/author filters, and three modes (`extract`, `synthesize`, `compare`).
- **Bilingual UI/UX (`EN` & `Tiếng Việt`)**:
  - **Web UI (`clients/web-ui`)**: Split-screen researcher workspace shell with instant `EN | Tiếng Việt` switcher, typed i18n dictionaries (`en.ts`, `vi.ts`), `localStorage` + browser locale detection, and `Accept-Language` API propagation.
  - **CLI (`rlens`)**: Typer-based CLI supporting `--ui-lang en|vi`, `RLENS_UI_LANG`, session preference persistence, and bilingual end-to-end simulation via `rlens demo`.
- **Docker & CI Infrastructure**: Configured with `Traefik` API Gateway, `PostgreSQL 16`, `Qdrant`, `MinIO`, and `Redis` in [docker-compose.yml](docker-compose.yml), plus GitHub Actions CI in [.github/workflows/ci.yml](.github/workflows/ci.yml).

---

## 3. Monorepo Structure

```text
ResearchLens-Based-RAG/
├── .github/workflows/ci.yml          # GitHub Actions CI (compile, unittest, CLI, compose validation)
├── deploy/
│   ├── postgres/001_init_schema.sql  # PostgreSQL 16 DDL (Users, Topic KBs, Documents, Jobs, Logs)
│   └── traefik/dynamic.yml           # API Gateway routing across all 4 microservices + Web UI
├── docs/
│   ├── ARCHITECTURE.md               # English architecture & adapter implementation guide
│   ├── ARCHITECTURE.vi.md            # Vietnamese architecture & adapter implementation guide
│   ├── ROADMAP.md                    # English 5-phase detailed development roadmap
│   └── ROADMAP.vi.md                 # Vietnamese 5-phase detailed development roadmap
├── libs/common/researchlens_common/  # Shared schemas, RBAC/JWT, Hexagonal Ports & Reference Adapters
├── services/
│   ├── auth-user/                    # Authentication, RBAC & user language preference service
│   ├── kb-manager/                   # Multi-topic KB CRUD & 3-tier storage synchronization service
│   ├── ingestion-worker/             # PDF parsing, hierarchical chunking & vector indexing worker
│   └── rag-query/                    # Cross-lingual Hybrid Search, Rerank & Citation RAG service
├── clients/
│   ├── cli/                          # Bilingual CLI `rlens` (Typer + httpx) with `rlens demo`
│   └── web-ui/                       # Bilingual Next.js Split-Screen workspace & typed API client
├── tests/test_base_architecture.py   # End-to-end integration test suite
├── docker-compose.yml                # Full-stack Docker Compose definition
└── .env.example                      # Sample environment configuration
```

---

## 4. Quickstart with Python (No Docker Required)

Every domain service in the base architecture is isolated from heavy infrastructure drivers, allowing full local testing and end-to-end simulation with Python `>= 3.11` (`pydantic`, `typer`, `httpx`):

1. **Run the automated test suite (`unittest`)**:
   ```powershell
   python -m unittest discover -s tests -v
   ```
2. **Run the bilingual end-to-end CLI demo (`en` or `vi`)**:
   ```powershell
   $env:PYTHONPATH = "libs/common;services/auth-user;services/kb-manager;services/ingestion-worker;services/rag-query;clients/cli"
   python -m researchlens_cli.main --help
   python -m researchlens_cli.main demo --ui-lang en
   python -m researchlens_cli.main demo --ui-lang vi
   ```
   The `demo` command executes a 5-step simulation: JWT authentication -> creating two Topic KBs (`rag-systems` & `vietnamese-nlp`) -> ingesting English & Vietnamese papers -> running a cross-lingual federated query with page-level citations -> deleting a document and verifying clean 3-tier synchronization.

---

## 5. Running the Full Stack with Docker Compose

When Docker and Docker Compose are installed:

```bash
cp .env.example .env
docker compose up -d --build
```

Service endpoints once healthy:
- **API Gateway (Traefik)**: `http://localhost:8000`
- **Traefik Dashboard**: `http://localhost:8080`
- **Qdrant Dashboard**: `http://localhost:6333/dashboard`
- **MinIO Console**: `http://localhost:9001`
- **Web UI**: `http://localhost:3000`
