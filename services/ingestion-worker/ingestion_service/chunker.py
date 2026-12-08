from __future__ import annotations

import re
import uuid

from researchlens_common.schemas.kb import ChunkRecord, DocumentRead, ParsedDocument


class AcademicHierarchicalChunker:
    """Builds parent-child chunks by academic section while tagging bibliography sections."""

    _HEADING_LINE_RE = re.compile(r"^#{1,3}\s+(.+)$")
    _REF_KEYWORDS = ("references", "bibliography", "tai lieu tham khao", "tài liệu tham khảo")

    def chunk_document(
        self,
        doc: DocumentRead,
        parsed: ParsedDocument,
        *,
        chunk_size: int = 400,
        chunk_overlap: int = 60,
    ) -> list[ChunkRecord]:
        chunks: list[ChunkRecord] = []
        current_section = "Body"

        for page in parsed.pages:
            section_blocks: list[tuple[str, str]] = []
            buffer_lines: list[str] = []

            for line in page.text.splitlines():
                heading_match = self._HEADING_LINE_RE.match(line.strip())
                if heading_match:
                    if buffer_lines:
                        section_blocks.append((current_section, "\n".join(buffer_lines).strip()))
                        buffer_lines = []
                    current_section = heading_match.group(1).strip()
                else:
                    buffer_lines.append(line)

            if buffer_lines:
                section_blocks.append((current_section, "\n".join(buffer_lines).strip()))

            for section_title, section_text in section_blocks:
                if not section_text:
                    continue
                parent_id = str(uuid.uuid4())
                is_ref = any(kw in section_title.lower() for kw in self._REF_KEYWORDS)
                for child_text in self._split_text(section_text, chunk_size=chunk_size, overlap=chunk_overlap):
                    chunks.append(
                        ChunkRecord(
                            chunk_id=str(uuid.uuid4()),
                            parent_id=parent_id,
                            parent_text=section_text,
                            doc_id=doc.id,
                            doc_title=doc.title,
                            kb_id=doc.kb_id,
                            page_number=page.page_number,
                            section_title=section_title,
                            text=child_text,
                            language=parsed.detected_language,
                            publication_year=doc.publication_year,
                            authors=doc.authors,
                            is_reference_section=is_ref,
                        )
                    )
        return chunks

    @staticmethod
    def _split_text(text: str, *, chunk_size: int, overlap: int) -> list[str]:
        words = text.split()
        if len(words) <= chunk_size:
            return [text]
        step = max(1, chunk_size - overlap)
        windows: list[str] = []
        for start in range(0, len(words), step):
            slice_words = words[start : start + chunk_size]
            if not slice_words:
                break
            windows.append(" ".join(slice_words))
            if start + chunk_size >= len(words):
                break
        return windows
