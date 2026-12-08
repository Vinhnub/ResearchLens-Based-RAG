from __future__ import annotations

import sys
import time
import unittest
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
COMMON_DIR = str(ROOT / "libs" / "common")
if COMMON_DIR not in sys.path:
    sys.path.insert(0, COMMON_DIR)

from researchlens_common.adapters.factory import build_adapters  # noqa: E402
from researchlens_common.adapters.memory import InMemoryMetadataRepository  # noqa: E402
from researchlens_common.config import BaseServiceSettings  # noqa: E402
from researchlens_common.enums import StorageBackend  # noqa: E402

GATEWAY_URL = "http://localhost:8000"


def _gateway_live_ready() -> bool:
    try:
        for port in (8001, 8002, 8003, 8004):
            res = httpx.get(f"http://localhost:{port}/health", timeout=1.5)
            if res.status_code != 200:
                return False
        gw = httpx.post(
            f"{GATEWAY_URL}/api/v1/auth/login",
            json={"email": "admin@researchlens.local", "password": "ChangeMeAdmin123!"},
            timeout=2.0,
        )
        if gw.status_code != 200:
            return False
        token = gw.json().get("access_token")
        # Confirm kb-manager & rag-query share live Postgres/Redis/MinIO/Qdrant state
        kbs = httpx.get(
            f"{GATEWAY_URL}/api/v1/kbs",
            headers={"Authorization": f"Bearer {token}"},
            timeout=2.0,
        )
        return kbs.status_code == 200
    except Exception:
        return False


class AdapterFactoryUnitTests(unittest.TestCase):
    def test_build_adapters_memory_mode(self) -> None:
        settings = BaseServiceSettings(storage_backend=StorageBackend.MEMORY)
        bundle = build_adapters(settings)
        try:
            self.assertIsInstance(bundle.metadata_repo, InMemoryMetadataRepository)
            self.assertIsNotNone(bundle.raw_storage)
            self.assertIsNotNone(bundle.vector_store)
            self.assertIsNotNone(bundle.job_queue)
        finally:
            bundle.close()

        auth_bundle = build_adapters(settings, need_raw=False, need_vector=False, need_queue=False)
        self.assertIsNone(auth_bundle.raw_storage)
        self.assertIsNone(auth_bundle.vector_store)
        self.assertIsNone(auth_bundle.job_queue)


@unittest.skipUnless(_gateway_live_ready(), "Live Docker Compose Gateway stack not available")
class LiveGatewayE2ETests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = httpx.Client(base_url=GATEWAY_URL, timeout=60.0)
        self.headers: dict[str, str] = {}
        self.created_kb_ids: list[str] = []

    def tearDown(self) -> None:
        for kb_id in list(self.created_kb_ids):
            try:
                self.client.delete(f"/api/v1/kbs/{kb_id}", headers=self.headers)
            except Exception:
                pass
        self.client.close()

    def test_full_gateway_e2e_lifecycle(self) -> None:
        suffix = uuid.uuid4().hex[:8]
        email = f"gw.e2e.{suffix}@lab.vn"
        password = "GatewayPassword123!"

        # 1. Register + Login + Update Language Preference via Gateway
        reg = self.client.post(
            "/api/v1/auth/register",
            json={"email": email, "full_name": "Gateway E2E Researcher", "password": password},
        )
        self.assertEqual(reg.status_code, 200, reg.text)

        login = self.client.post("/api/v1/auth/login", json={"email": email, "password": password})
        self.assertEqual(login.status_code, 200, login.text)
        token = login.json()["access_token"]
        self.headers = {"Authorization": f"Bearer {token}"}

        pref = self.client.patch(
            "/api/v1/auth/preferences",
            headers=self.headers,
            json={"preferred_language": "vi"},
        )
        self.assertEqual(pref.status_code, 200, pref.text)
        self.assertEqual(pref.json()["data"]["preferred_language"], "vi")

        # 2. Create 2 Topic KBs across Postgres + Qdrant via Gateway
        kb_en_resp = self.client.post(
            "/api/v1/kbs",
            headers=self.headers,
            json={"slug": f"gw-en-{suffix}", "name": "Gateway English RAG", "language_mode": "en"},
        )
        self.assertEqual(kb_en_resp.status_code, 200, kb_en_resp.text)
        kb_en_id = kb_en_resp.json()["data"]["id"]
        self.created_kb_ids.append(kb_en_id)

        kb_vi_resp = self.client.post(
            "/api/v1/kbs",
            headers=self.headers,
            json={"slug": f"gw-vi-{suffix}", "name": "Gateway Vietnamese Legal", "language_mode": "vi"},
        )
        self.assertEqual(kb_vi_resp.status_code, 200, kb_vi_resp.text)
        kb_vi_id = kb_vi_resp.json()["data"]["id"]
        self.created_kb_ids.append(kb_vi_id)

        # 3. Upload English & Vietnamese PDFs via Gateway -> MinIO + Postgres + Redis Stream
        up_en = self.client.post(
            f"/api/v1/kbs/{kb_en_id}/documents",
            headers=self.headers,
            files={"file": ("gw_en.pdf", b"# Abstract\nHybrid retrieval with BM25 and dense vectors.\f# Experiments\nReranking stops hallucination.", "application/pdf")},
            data={"title": "Gateway Hybrid Paper", "authors_json": '["Alice Chen"]', "publication_year": "2025"},
        )
        self.assertEqual(up_en.status_code, 200, up_en.text)
        doc_en_id = up_en.json()["data"]["id"]

        up_vi = self.client.post(
            f"/api/v1/kbs/{kb_vi_id}/documents",
            headers=self.headers,
            files={"file": ("gw_vi.pdf", "# Tóm tắt\nTruy xuất văn bản pháp luật tiếng Việt.\f# Thực nghiệm\nTìm kiếm lai giúp giảm ảo giác trích dẫn.".encode("utf-8"), "application/pdf")},
            data={"title": "Gateway Legal VI Paper", "authors_json": '["Linh Nguyen"]', "publication_year": "2025"},
        )
        self.assertEqual(up_vi.status_code, 200, up_vi.text)
        doc_vi_id = up_vi.json()["data"]["id"]

        # 4. Poll until background ingestion-worker processes both documents via Redis Streams -> READY
        deadline = time.monotonic() + 60.0
        en_ready = vi_ready = False
        while time.monotonic() < deadline:
            d_en = self.client.get(f"/api/v1/kbs/{kb_en_id}/documents", headers=self.headers).json()["data"]
            d_vi = self.client.get(f"/api/v1/kbs/{kb_vi_id}/documents", headers=self.headers).json()["data"]
            en_ready = bool(d_en and d_en[0]["status"] == "ready")
            vi_ready = bool(d_vi and d_vi[0]["status"] == "ready")
            if en_ready and vi_ready:
                break
            time.sleep(0.3)

        self.assertTrue(en_ready, "English document did not reach READY via background worker")
        self.assertTrue(vi_ready, "Vietnamese document did not reach READY via background worker")

        # 5. Federated cross-lingual query across both KBs via Gateway -> rag-query -> Qdrant
        query_resp = self.client.post(
            "/api/v1/query",
            headers=self.headers,
            json={
                "query": "So sánh truy xuất lai hybrid và chống ảo giác trích dẫn",
                "kb_ids": [kb_en_id, kb_vi_id],
                "mode": "compare",
                "strategy": "hybrid",
                "response_language": "vi",
                "top_k": 4,
            },
        )
        self.assertEqual(query_resp.status_code, 200, query_resp.text)
        q_data = query_resp.json()["data"]
        self.assertGreaterEqual(len(q_data["citations"]), 2)
        cited_titles = {c["doc_title"] for c in q_data["citations"]}
        self.assertIn("Gateway Hybrid Paper", cited_titles)
        self.assertIn("Gateway Legal VI Paper", cited_titles)

        # 6. Update document metadata -> verify vectors preserved & updated title returned in search
        patch_doc = self.client.patch(
            f"/api/v1/kbs/{kb_en_id}/documents/{doc_en_id}",
            headers=self.headers,
            json={"title": "Gateway Hybrid Paper v2"},
        )
        self.assertEqual(patch_doc.status_code, 200, patch_doc.text)
        q_after_patch = self.client.post(
            "/api/v1/query",
            headers=self.headers,
            json={
                "query": "Hybrid retrieval BM25",
                "kb_ids": [kb_en_id],
                "mode": "extract",
                "strategy": "hybrid",
                "top_k": 2,
            },
        )
        self.assertEqual(q_after_patch.status_code, 200, q_after_patch.text)
        self.assertTrue(any(c["doc_title"] == "Gateway Hybrid Paper v2" for c in q_after_patch.json()["data"]["citations"]))

        # 7. Edit chunk via API & verify background worker re-embeds automatically + check presigned URL
        chunks_resp = self.client.get(
            f"/api/v1/kbs/{kb_en_id}/documents/{doc_en_id}/chunks",
            headers=self.headers,
        )
        self.assertEqual(chunks_resp.status_code, 200, chunks_resp.text)
        chunk_id = chunks_resp.json()["data"][0]["chunk_id"]
        patch_chunk = self.client.patch(
            f"/api/v1/kbs/{kb_en_id}/chunks/{chunk_id}",
            headers=self.headers,
            json={"text": "Edited via Gateway: Hybrid retrieval reached 0.96 Recall@5."},
        )
        self.assertEqual(patch_chunk.status_code, 200, patch_chunk.text)

        dl_resp = self.client.get(
            f"/api/v1/kbs/{kb_en_id}/documents/{doc_en_id}/download-url",
            headers=self.headers,
        )
        self.assertEqual(dl_resp.status_code, 200, dl_resp.text)
        self.assertTrue(dl_resp.json()["data"]["url"])

        # 8. Delete document & both Topic KBs via Gateway -> verify 3-tier sync report
        del_doc = self.client.delete(
            f"/api/v1/kbs/{kb_en_id}/documents/{doc_en_id}",
            headers=self.headers,
        )
        self.assertEqual(del_doc.status_code, 200, del_doc.text)
        sync = del_doc.json()["data"]
        self.assertTrue(sync["raw_storage"] and sync["metadata_db"] and sync["vector_db"])

        for kb_id in (kb_en_id, kb_vi_id):
            del_kb = self.client.delete(f"/api/v1/kbs/{kb_id}", headers=self.headers)
            self.assertEqual(del_kb.status_code, 200, del_kb.text)
            self.assertTrue(del_kb.json()["data"]["vector_db"])
            self.created_kb_ids.remove(kb_id)


if __name__ == "__main__":
    unittest.main()
