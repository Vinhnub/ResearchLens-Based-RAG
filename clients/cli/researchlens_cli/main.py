from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import httpx
import typer

from researchlens_common.enums import QueryMode, SearchStrategy, SupportedLanguage

# Ensure UTF-8 output on Windows consoles when available
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

app = typer.Typer(
    name="rlens",
    help="ResearchLens CLI - Quan ly nhieu Topic KB, dong bo 3 tang DB va truy van RAG da ngon ngu.",
    no_args_is_help=True,
)
auth_app = typer.Typer(help="Authenticate with ResearchLens API Gateway")
kb_app = typer.Typer(help="Manage Topic Knowledge Bases")
doc_app = typer.Typer(help="Manage PDF documents inside a Topic Knowledge Base")

app.add_typer(auth_app, name="auth")
app.add_typer(kb_app, name="kb")
app.add_typer(doc_app, name="doc")


def _session_path() -> Path:
    return Path.home() / ".researchlens_session.json"


def _load_session() -> dict[str, str]:
    path = _session_path()
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def _save_session(data: dict[str, str]) -> None:
    _session_path().write_text(json.dumps(data, indent=2), encoding="utf-8")


def _gateway_url(explicit: str | None = None) -> str:
    if explicit:
        return explicit.rstrip("/")
    return _load_session().get("gateway_url", os.environ.get("RLENS_GATEWAY_URL", "http://localhost:8000")).rstrip("/")


def _auth_headers() -> dict[str, str]:
    token = os.environ.get("RLENS_TOKEN") or _load_session().get("access_token", "")
    if not token:
        typer.echo("Error: Not authenticated. Run `rlens auth login` first.", err=True)
        raise typer.Exit(code=1)
    return {"Authorization": f"Bearer {token}"}


@auth_app.command("login")
def auth_login(
    email: str = typer.Option(..., "--email", "-e", help="Account email"),
    password: str = typer.Option(..., "--password", "-p", prompt=True, hide_input=True),
    gateway: str = typer.Option("http://localhost:8000", "--gateway", "-g"),
) -> None:
    """Sign in and cache JWT access token locally."""
    url = f"{gateway.rstrip('/')}/api/v1/auth/login"
    resp = httpx.post(url, json={"email": email, "password": password}, timeout=15.0)
    resp.raise_for_status()
    payload = resp.json()
    _save_session({"gateway_url": gateway.rstrip("/"), "access_token": payload["access_token"], "email": email})
    typer.echo(f"[OK] Logged in as {email} ({payload['user']['role']})")


@kb_app.command("list")
def kb_list(gateway: str | None = typer.Option(None, "--gateway", "-g")) -> None:
    """List Topic Knowledge Bases accessible to current user."""
    resp = httpx.get(f"{_gateway_url(gateway)}/api/v1/kbs", headers=_auth_headers(), timeout=15.0)
    resp.raise_for_status()
    for kb in resp.json().get("data", []):
        typer.echo(f"- {kb['id']} | slug={kb['slug']} | lang={kb['language_mode']} | {kb['name']}")


@kb_app.command("create")
def kb_create(
    slug: str = typer.Argument(..., help="URL-safe slug, e.g. llm-agents"),
    name: str = typer.Option(..., "--name", "-n"),
    domain: str = typer.Option("general", "--domain", "-d"),
    lang: SupportedLanguage = typer.Option(SupportedLanguage.MULTI, "--lang", "-l"),
    gateway: str | None = typer.Option(None, "--gateway", "-g"),
) -> None:
    """Create a new Topic Knowledge Base (Metadata + Vector Collection)."""
    resp = httpx.post(
        f"{_gateway_url(gateway)}/api/v1/kbs",
        headers=_auth_headers(),
        json={"slug": slug, "name": name, "topic_domain": domain, "language_mode": lang.value},
        timeout=15.0,
    )
    resp.raise_for_status()
    kb = resp.json()["data"]
    typer.echo(f"[OK] Created Topic KB '{kb['name']}' (id={kb['id']}, collection={kb['vector_collection']})")


@kb_app.command("delete")
def kb_delete(
    kb_id: str = typer.Argument(...),
    gateway: str | None = typer.Option(None, "--gateway", "-g"),
) -> None:
    """Delete a Topic KB across Raw Storage, Metadata DB, and Vector DB."""
    resp = httpx.delete(f"{_gateway_url(gateway)}/api/v1/kbs/{kb_id}", headers=_auth_headers(), timeout=20.0)
    resp.raise_for_status()
    typer.echo(f"[OK] {resp.json()['data']['details']}")


@doc_app.command("list")
def doc_list(
    kb_id: str = typer.Argument(...),
    gateway: str | None = typer.Option(None, "--gateway", "-g"),
) -> None:
    """List documents in a Topic KB."""
    resp = httpx.get(f"{_gateway_url(gateway)}/api/v1/kbs/{kb_id}/documents", headers=_auth_headers(), timeout=15.0)
    resp.raise_for_status()
    for doc in resp.json().get("data", []):
        typer.echo(f"- {doc['id']} | {doc['status']} | pages={doc['page_count']} | {doc['title']}")


@doc_app.command("upload")
def doc_upload(
    pdf_path: Path = typer.Argument(..., exists=True, readable=True),
    kb_id: str = typer.Option(..., "--kb", help="Target Topic KB ID"),
    title: str | None = typer.Option(None, "--title", "-t"),
    year: int | None = typer.Option(None, "--year", "-y"),
    gateway: str | None = typer.Option(None, "--gateway", "-g"),
) -> None:
    """Upload a PDF paper to a Topic KB and queue async ingestion."""
    with pdf_path.open("rb") as handle:
        resp = httpx.post(
            f"{_gateway_url(gateway)}/api/v1/kbs/{kb_id}/documents",
            headers=_auth_headers(),
            files={"file": (pdf_path.name, handle, "application/pdf")},
            data={"title": title or pdf_path.stem, "publication_year": str(year) if year else ""},
            timeout=60.0,
        )
    resp.raise_for_status()
    doc = resp.json()["data"]
    typer.echo(f"[OK] Uploaded '{doc['title']}' (doc_id={doc['id']}, status={doc['status']})")


@doc_app.command("delete")
def doc_delete(
    kb_id: str = typer.Argument(...),
    doc_id: str = typer.Argument(...),
    gateway: str | None = typer.Option(None, "--gateway", "-g"),
) -> None:
    """Delete a document from Raw Storage, Metadata DB, and Vector DB."""
    resp = httpx.delete(
        f"{_gateway_url(gateway)}/api/v1/kbs/{kb_id}/documents/{doc_id}",
        headers=_auth_headers(),
        timeout=20.0,
    )
    resp.raise_for_status()
    typer.echo(f"[OK] {resp.json()['data']['details']}")


@app.command("search")
def search_cmd(
    query: str = typer.Argument(..., help="Search query in English or Vietnamese"),
    kb: list[str] = typer.Option(..., "--kb", help="One or more Topic KB IDs"),
    strategy: SearchStrategy = typer.Option(SearchStrategy.HYBRID, "--strategy", "-s"),
    top_k: int = typer.Option(5, "--top-k", "-k"),
    year_from: int | None = typer.Option(None, "--year-from"),
    gateway: str | None = typer.Option(None, "--gateway", "-g"),
) -> None:
    """Extract verbatim passages matching query without generative synthesis."""
    resp = httpx.post(
        f"{_gateway_url(gateway)}/api/v1/query",
        headers=_auth_headers(),
        json={
            "query": query,
            "kb_ids": kb,
            "mode": QueryMode.EXTRACT.value,
            "strategy": strategy.value,
            "top_k": top_k,
            "year_from": year_from,
        },
        timeout=30.0,
    )
    resp.raise_for_status()
    data = resp.json()["data"]
    typer.echo(data["answer"])
    for idx, cite in enumerate(data["citations"], start=1):
        typer.echo(f"  [{idx}] {cite['doc_title']} (p.{cite['page_number']}, {cite['section_title']}) score={cite['score']}")
        typer.echo(f"      {cite['snippet'][:180]}")


@app.command("ask")
def ask_cmd(
    query: str = typer.Argument(..., help="Research question in English or Vietnamese"),
    kb: list[str] = typer.Option(..., "--kb", help="One or more Topic KB IDs"),
    mode: QueryMode = typer.Option(QueryMode.SYNTHESIZE, "--mode", "-m"),
    lang: SupportedLanguage = typer.Option(SupportedLanguage.MULTI, "--lang", "-l"),
    top_k: int = typer.Option(5, "--top-k", "-k"),
    gateway: str | None = typer.Option(None, "--gateway", "-g"),
) -> None:
    """Run grounded multi-topic RAG synthesis or cross-paper comparison."""
    resp = httpx.post(
        f"{_gateway_url(gateway)}/api/v1/query",
        headers=_auth_headers(),
        json={
            "query": query,
            "kb_ids": kb,
            "mode": mode.value,
            "strategy": SearchStrategy.HYBRID.value,
            "response_language": lang.value,
            "top_k": top_k,
        },
        timeout=60.0,
    )
    resp.raise_for_status()
    data = resp.json()["data"]
    typer.echo(data["answer"])


@app.command("demo")
def demo_cmd() -> None:
    """Run an end-to-end local in-memory simulation wiring all 4 microservice domain layers."""
    from auth_service.service import AuthUserService
    from ingestion_service.service import IngestionWorkerService
    from kb_service.service import KBManagerService
    from rag_service.service import RAGQueryService
    from researchlens_common.adapters.memory import (
        DeterministicMultilingualAIAdapter,
        InMemoryHybridVectorStore,
        InMemoryJobQueue,
        InMemoryMetadataRepository,
        InMemoryRawStorage,
        ReferenceAcademicPDFParser,
    )
    from researchlens_common.config import BaseServiceSettings
    from researchlens_common.schemas.auth import UserCreate, UserLogin
    from researchlens_common.schemas.kb import DocumentUploadRequest, TopicKBCreate
    from researchlens_common.schemas.rag import RAGQueryRequest

    settings = BaseServiceSettings.from_env(service_name="researchlens-demo")
    meta_repo = InMemoryMetadataRepository()
    raw_store = InMemoryRawStorage()
    vector_store = InMemoryHybridVectorStore()
    job_queue = InMemoryJobQueue()
    ai_adapter = DeterministicMultilingualAIAdapter()

    auth_svc = AuthUserService(meta_repo, settings)
    kb_svc = KBManagerService(
        metadata_repo=meta_repo,
        raw_storage=raw_store,
        vector_store=vector_store,
        job_queue=job_queue,
    )
    worker_svc = IngestionWorkerService(
        metadata_repo=meta_repo,
        raw_storage=raw_store,
        vector_store=vector_store,
        job_queue=job_queue,
        pdf_parser=ReferenceAcademicPDFParser(),
        embedder=ai_adapter,
    )
    rag_svc = RAGQueryService(
        metadata_repo=meta_repo,
        vector_store=vector_store,
        embedder=ai_adapter,
        reranker=ai_adapter,
        llm=ai_adapter,
    )

    researcher = auth_svc.register_user(
        UserCreate(email="linh.researcher@lab.edu.vn", full_name="Dr. Linh Nguyen", password="secret-password")
    )
    token = auth_svc.authenticate(UserLogin(email="linh.researcher@lab.edu.vn", password="secret-password"))
    claims = auth_svc.verify_token(token.access_token)
    typer.echo(f"[1/5] Auth OK: {claims.email} (role={claims.role.value})")

    kb_en = kb_svc.create_kb(
        TopicKBCreate(slug="rag-systems", name="RAG Systems & Retrieval", topic_domain="NLP"),
        actor_id=claims.sub,
        actor_role=claims.role,
    )
    kb_vi = kb_svc.create_kb(
        TopicKBCreate(slug="vietnamese-nlp", name="Vietnamese Legal NLP", topic_domain="LegalAI"),
        actor_id=claims.sub,
        actor_role=claims.role,
    )
    typer.echo(f"[2/5] Topic KBs created: '{kb_en.slug}' & '{kb_vi.slug}'")

    en_paper = (
        "# Abstract\nHybrid retrieval combining dense vectors and BM25 sparse search reduces citation errors.\n"
        "\f# Methodology\nCross-encoder reranking improves Recall@5 by 14% and mitigates hallucination.\n"
        "# References\n[1] Doe et al., 2023."
    ).encode("utf-8")
    vi_paper = (
        "# Tom tat\nHe thong truy xuat van ban phap luat tieng Viet su dung phan doan phan cap va trich dan trang.\n"
        "\f# Thuc nghiem\nKet hop tim kiem lai giup giam ao giac mo hinh khi doi chieu dieu luat."
    ).encode("utf-8")

    doc_en, _ = kb_svc.upload_document(
        kb_en.id,
        DocumentUploadRequest(
            title="Hybrid Retrieval & Reranking Survey",
            filename="hybrid_rag_2025.pdf",
            authors=["A. Smith"],
            publication_year=2025,
        ),
        en_paper,
        actor_id=claims.sub,
        actor_role=claims.role,
    )
    doc_vi, _ = kb_svc.upload_document(
        kb_vi.id,
        DocumentUploadRequest(
            title="Truy Xuat Phap Luat Tieng Viet",
            filename="legal_vi_2025.pdf",
            authors=["L. Nguyen"],
            publication_year=2025,
        ),
        vi_paper,
        actor_id=claims.sub,
        actor_role=claims.role,
    )

    jobs_done = worker_svc.drain_queue()
    typer.echo(f"[3/5] Ingestion Worker processed {jobs_done} PDF jobs.")

    result = rag_svc.query(
        RAGQueryRequest(
            query="So sanh truy xuat lai hybrid va chong ao giac trich dan",
            kb_ids=[kb_en.id, kb_vi.id],
            mode=QueryMode.COMPARE,
            strategy=SearchStrategy.HYBRID,
            response_language=SupportedLanguage.VI,
            top_k=3,
        ),
        actor_id=claims.sub,
        actor_role=claims.role,
    )
    typer.echo(f"[4/5] Cross-lingual Federated Query ({len(result.citations)} citations):")
    typer.echo(result.answer)

    sync_report = kb_svc.delete_document(kb_en.id, doc_en.id, actor_id=claims.sub, actor_role=claims.role)
    typer.echo(
        f"[5/5] 3-Tier Delete Sync: raw={sync_report.raw_storage}, "
        f"meta={sync_report.metadata_db}, vector={sync_report.vector_db} -> {sync_report.details}"
    )
    typer.echo(f"      Remaining vectors in '{kb_en.slug}': {vector_store.count_chunks(kb_en.vector_collection)}")
    typer.echo(f"      Remaining docs in '{kb_vi.slug}': {len(kb_svc.list_documents(kb_vi.id, actor_id=claims.sub, actor_role=claims.role))} ({doc_vi.title})")


if __name__ == "__main__":
    app()
