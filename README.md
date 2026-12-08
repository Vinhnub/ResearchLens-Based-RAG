# ResearchLens-Based-RAG

Hệ thống **RAG (Retrieval-Augmented Generation)** kiến trúc **Microservice** thiết kế chuyên biệt cho **Researcher**, giúp quản lý nhiều cơ sở dữ liệu tài liệu PDF theo từng chủ đề, tìm kiếm xuyên ngôn ngữ (Anh ↔ Việt), trích xuất chính xác kèm số trang và đồng bộ dữ liệu an toàn giữa **Raw Storage – Metadata DB – Vector DB**.

> **Trạng thái hiện tại:** Đã hoàn thành **Giai đoạn 0 (Kiến trúc Base Nền tảng)** — đầy đủ khung Monorepo, Docker Compose, PostgreSQL DDL, Hexagonal Ports/Adapters, 4 Microservices (`auth-user`, `kb-manager`, `ingestion-worker`, `rag-query`), CLI (`rlens`), nền tảng TypeScript API Client cho Web UI, và bộ test tự động chạy pass.

---

## 1. Tài liệu Chuyên sâu

- **[Kiến trúc Hệ thống & Hướng dẫn Mở rộng Adapter (ARCHITECTURE.md)](docs/ARCHITECTURE.md)**
- **[Kế hoạch Phát triển Chi tiết 5 Giai đoạn (ROADMAP.md)](docs/ROADMAP.md)**

---

## 2. Tính năng Nền tảng Đã Có Sẵn

- **Kiến trúc Microservice tách lớp (Hexagonal Ports & Adapters)**:
  - `auth-user` (`:8001`): Đăng ký, đăng nhập JWT (`HS256`), phân quyền RBAC (`system_admin`, `lab_lead`, `researcher`), phân quyền theo từng Topic KB (`viewer`, `editor`, `owner`).
  - `kb-manager` (`:8002`): Quản lý nhiều **Topic Knowledge Base** độc lập; thêm/sửa/xóa đồng bộ 3 tầng (`Raw Storage` + `Metadata DB` + `Vector DB`), chỉnh sửa metadata, sửa nội dung chunk lỗi OCR và Re-index toàn bộ chủ đề.
  - `ingestion-worker` (`:8003`): Xử lý bất đồng bộ PDF theo trang & tiêu đề mục (`Parent-Child Chunking`), tự động gắn cờ mục `References` / `Tài liệu tham khảo` để loại trừ nhiễu khi tìm kiếm mặc định.
  - `rag-query` (`:8004`): Truy vấn đơn chủ đề hoặc gộp nhiều chủ đề (`Federated Search`), hỗ trợ Hybrid Search (Dense + Sparse + RRF) + Reranking, lọc theo năm/tác giả, và 3 chế độ (`extract`, `synthesize`, `compare`).
- **Hỗ trợ cả CLI (`rlens`) và nền tảng Web UI (TypeScript / Next.js)**.
- **Hạ tầng Docker & CI**: Cấu hình sẵn `Traefik` API Gateway, `PostgreSQL 16`, `Qdrant`, `MinIO`, `Redis` trong [docker-compose.yml](docker-compose.yml) và pipeline CI tại [.github/workflows/ci.yml](.github/workflows/ci.yml).

---

## 3. Cấu trúc Monorepo

```text
ResearchLens-Based-RAG/
├── .github/workflows/ci.yml          # GitHub Actions CI kiểm tra compile, unittest, CLI, compose
├── deploy/
│   ├── postgres/001_init_schema.sql  # DDL chuẩn PostgreSQL 16 (Users, KBs, Documents, Jobs, Logs)
│   └── traefik/dynamic.yml           # Định tuyến API Gateway cho 4 microservices + Web UI
├── docs/
│   ├── ARCHITECTURE.md               # Chi tiết kiến trúc 3 tầng DB, RBAC, API & hướng dẫn Adapter
│   └── ROADMAP.md                    # Lộ trình phát triển chi tiết 5 giai đoạn tiếp theo
├── libs/common/researchlens_common/  # Shared schemas, RBAC/JWT, Hexagonal Ports & Reference Adapters
├── services/
│   ├── auth-user/                    # Microservice Auth & RBAC
│   ├── kb-manager/                   # Microservice Quản lý nhiều Topic KB & Đồng bộ 3 tầng DB
│   ├── ingestion-worker/             # Worker đọc PDF, băm phân cấp theo mục, tạo vector
│   └── rag-query/                    # Microservice Hybrid Search, Rerank & Trích dẫn đa ngôn ngữ
├── clients/
│   ├── cli/                          # CLI `rlens` (Typer + httpx) kèm lệnh `rlens demo`
│   └── web-ui/                       # Nền tảng Next.js + Typed API Client cho Split-Screen UI
├── tests/test_base_architecture.py   # Bộ kiểm thử tích hợp end-to-end toàn bộ luồng nghiệp vụ
├── docker-compose.yml                # Khởi chạy toàn bộ hạ tầng bằng Docker
└── .env.example                      # Biến môi trường mẫu
```

---

## 4. Chạy Kiểm thử & Demo Ngay Bằng Python (Không cần Docker)

Mọi domain service trong bản Base đều tách khỏi driver hạ tầng nặng, cho phép bạn chạy kiểm thử và mô phỏng toàn bộ hệ thống ngay trên máy local (yêu cầu Python `>= 3.11` với `pydantic`, `typer`, `httpx`):

1. **Chạy toàn bộ bộ test tự động (`unittest`)**:
   ```powershell
   python -m unittest discover -s tests -v
   ```
2. **Chạy Demo End-to-End bằng CLI (`rlens demo`)**:
   ```powershell
   $env:PYTHONPATH = "libs/common;services/auth-user;services/kb-manager;services/ingestion-worker;services/rag-query;clients/cli"
   python -m researchlens_cli.main --help
   python -m researchlens_cli.main demo
   ```
   Lệnh `demo` sẽ tự động chạy đủ 5 bước: Đăng nhập JWT -> Tạo 2 Topic KB (`rag-systems` & `vietnamese-nlp`) -> Nạp & xử lý tài liệu PDF Anh/Việt -> Truy vấn xuyên ngôn ngữ bằng tiếng Việt kèm trích dẫn trang -> Xóa tài liệu và kiểm tra đồng bộ sạch trên cả 3 tầng lưu trữ.

---

## 5. Khởi chạy Hệ thống bằng Docker Compose

Khi môi trường đã cài đặt Docker & Docker Compose:

```bash
cp .env.example .env
docker compose up -d --build
```

Sau khi các container khởi động xong:
- **API Gateway (Traefik)**: `http://localhost:8000`
- **Traefik Dashboard**: `http://localhost:8080`
- **Qdrant Dashboard**: `http://localhost:6333/dashboard`
- **MinIO Console**: `http://localhost:9001`
