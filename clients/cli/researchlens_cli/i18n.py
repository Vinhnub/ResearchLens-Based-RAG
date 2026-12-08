from __future__ import annotations

import os
from typing import Literal

UILang = Literal["en", "vi"]

MESSAGES: dict[str, dict[str, str]] = {
    "en": {
        "not_authenticated": "Error: Not authenticated. Run `rlens auth login` first.",
        "login_ok": "[OK] Logged in as {email} ({role}) [ui={lang}]",
        "kb_created": "[OK] Created Topic KB '{name}' (id={id}, collection={collection})",
        "kb_deleted": "[OK] {details}",
        "doc_uploaded": "[OK] Uploaded '{title}' (doc_id={id}, status={status})",
        "doc_deleted": "[OK] {details}",
        "demo_step1": "[1/5] Auth OK: {email} (role={role})",
        "demo_step2": "[2/5] Topic KBs created: '{kb_en}' & '{kb_vi}'",
        "demo_step3": "[3/5] Ingestion Worker processed {jobs} PDF jobs.",
        "demo_step4": "[4/5] Cross-lingual Federated Query ({count} citations):",
        "demo_step5": "[5/5] 3-Tier Delete Sync: raw={raw}, meta={meta}, vector={vector} -> {details}",
        "demo_remaining_vectors": "      Remaining vectors in '{slug}': {count}",
        "demo_remaining_docs": "      Remaining docs in '{slug}': {count} ({title})",
    },
    "vi": {
        "not_authenticated": "Lỗi: Bạn chưa đăng nhập. Hãy chạy `rlens auth login` trước.",
        "login_ok": "[OK] Đã đăng nhập với {email} (vai trò={role}) [ui={lang}]",
        "kb_created": "[OK] Đã tạo Kho Chủ đề '{name}' (id={id}, collection={collection})",
        "kb_deleted": "[OK] {details}",
        "doc_uploaded": "[OK] Đã tải lên '{title}' (doc_id={id}, trạng thái={status})",
        "doc_deleted": "[OK] {details}",
        "demo_step1": "[1/5] Xác thực thành công: {email} (vai trò={role})",
        "demo_step2": "[2/5] Đã tạo 2 Kho Chủ đề: '{kb_en}' & '{kb_vi}'",
        "demo_step3": "[3/5] Worker đã xử lý {jobs} tác vụ PDF.",
        "demo_step4": "[4/5] Truy vấn xuyên ngôn ngữ đa chủ đề ({count} trích dẫn):",
        "demo_step5": "[5/5] Đồng bộ xóa 3 tầng: raw={raw}, meta={meta}, vector={vector} -> {details}",
        "demo_remaining_vectors": "      Số vector còn lại trong '{slug}': {count}",
        "demo_remaining_docs": "      Số tài liệu còn lại trong '{slug}': {count} ({title})",
    },
}


def get_ui_lang(cli_opt: str | None = None, session: dict[str, str] | None = None) -> str:
    """Resolve CLI UI language from --ui-lang, RLENS_UI_LANG, or saved session."""
    candidate = cli_opt or os.environ.get("RLENS_UI_LANG") or (session or {}).get("ui_lang") or "en"
    return "vi" if candidate.lower().startswith("vi") else "en"


def msg(key: str, lang: str = "en", **kwargs: object) -> str:
    """Format a localized CLI message."""
    bundle = MESSAGES.get(lang, MESSAGES["en"])
    template = bundle.get(key, MESSAGES["en"][key])
    return template.format(**kwargs)
