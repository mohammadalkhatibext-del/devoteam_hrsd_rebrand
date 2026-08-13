"""Document text extraction — single source of truth.

Replaces:
  PDF/DOCX extraction in backend/rag_assistant/service.py  → extract_for_rag()
  backend/my_agents/utils/extractor.py                    → extract_for_agent()

RAG strategy:
  PDF:  PyMuPDF (fitz) — richer layout; header/footer cleaned via text_cleaner.
  DOCX: python-docx paragraphs grouped into pseudo-pages (~3000 chars) so that
        chunk_for_rag() receives page-sized blocks.

Agent strategy:
  PDF:  pypdf — simpler, sufficient for freeform uploaded documents.
  DOCX: python-docx paragraphs joined as a single page entry.
"""

from __future__ import annotations

import io
import logging
from typing import Any

logger = logging.getLogger(__name__)

_DOCX_PAGE_SIZE = 3000  # chars per pseudo-page for RAG DOCX


# ─── RAG extraction ───────────────────────────────────────────────────────────


def extract_for_rag(
    file_bytes: bytes,
    mime_type: str,
    filename: str,
) -> list[dict[str, Any]]:
    """Extract pages from a PDF or DOCX for RAG ingestion.

    Returns list of {filename, page_number, text} dicts.
    Raises ValueError on unsupported type or unreadable content.
    """
    if mime_type == "application/pdf":
        return _extract_rag_pdf(file_bytes, filename)
    elif mime_type == "application/vnd.openxmlformats-officedocument.wordprocessingml.document":
        return _extract_rag_docx(file_bytes, filename)
    raise ValueError(f"Unsupported MIME type for RAG: {mime_type!r}")


def _extract_rag_pdf(file_bytes: bytes, filename: str) -> list[dict[str, Any]]:
    try:
        import fitz  # PyMuPDF
        from rag_assistant.preprocessing.text_cleaner import detect_repeating_lines, filter_page_text

        doc = fitz.open(stream=file_bytes, filetype="pdf")
        raw_pages = [doc.load_page(i).get_text() for i in range(len(doc))]
        doc.close()

        noise_lines = detect_repeating_lines(raw_pages)
        pages: list[dict[str, Any]] = []
        for page_num, text in enumerate(raw_pages):
            clean = filter_page_text(text, noise_lines).strip()
            if clean:
                pages.append({"filename": filename, "page_number": page_num + 1, "text": clean})
        return pages
    except Exception as exc:
        raise ValueError(f"Failed to process PDF: {exc}") from exc


def _para_text_with_bullet(p) -> str:
    """Return paragraph text, prefixing list items with '• ' so _is_list_block can detect them.

    python-docx strips native Word bullet/numbering characters from p.text, so a
    list whose items have no explicit bullet character in the raw text is treated as
    plain prose by the chunker.  Detecting the list style name or the <w:numPr>
    element (which Word inserts for every numbered/bulleted paragraph) lets us
    restore the marker before chunking, keeping all items in one chunk.
    """
    text = p.text.strip()
    if not text:
        return ""
    _WML = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    style_name = (p.style.name or "").lower() if p.style else ""
    is_list = "list" in style_name or p._element.find(f"{{{_WML}}}numPr") is not None
    return f"• {text}" if is_list else text


def _extract_rag_docx(file_bytes: bytes, filename: str) -> list[dict[str, Any]]:
    try:
        from docx import Document as DocxDocument

        docx_doc = DocxDocument(io.BytesIO(file_bytes))
        paragraphs = [_para_text_with_bullet(p) for p in docx_doc.paragraphs if p.text.strip()]
        table_text = "\n".join(
            cell.text for table in docx_doc.tables
            for row in table.rows
            for cell in row.cells
            if cell.text.strip()
        )
        pseudo_pages = _group_docx_pages(paragraphs, table_text)
        return [
            {"filename": filename, "page_number": p["page_number"], "text": p["text"]}
            for p in pseudo_pages
        ]
    except Exception as exc:
        raise ValueError(f"Failed to process DOCX: {exc}") from exc


def _group_docx_pages(paragraphs: list[str], table_text: str) -> list[dict[str, Any]]:
    pages: list[dict[str, Any]] = []
    current = ""
    page_number = 1

    for para in paragraphs:
        if not para.strip():
            continue
        candidate = (current + "\n" + para).strip() if current else para.strip()
        if len(candidate) <= _DOCX_PAGE_SIZE:
            current = candidate
        else:
            if current:
                pages.append({"page_number": page_number, "text": current})
                page_number += 1
            current = para.strip()

    if current:
        pages.append({"page_number": page_number, "text": current})

    if table_text.strip():
        if pages:
            pages[-1]["text"] = pages[-1]["text"] + "\n" + table_text
        else:
            pages.append({"page_number": 1, "text": table_text})

    return pages


# ─── Agent extraction ────────────────────────────────────────────────────────


def extract_for_agent(
    file_bytes: bytes,
    mime_type: str,
) -> list[dict[str, Any]]:
    """Extract pages from a PDF or DOCX for agent knowledge-base ingestion.

    Returns list of {page_number, text} dicts.
    Raises ValueError on unsupported type or unreadable content.
    """
    if mime_type == "application/pdf":
        return _extract_agent_pdf(file_bytes)
    elif mime_type in (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/msword",
    ):
        return _extract_agent_docx(file_bytes)
    raise ValueError(f"Unsupported MIME type for agent: {mime_type!r}")


def _extract_agent_pdf(file_bytes: bytes) -> list[dict[str, Any]]:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(file_bytes))
    pages: list[dict[str, Any]] = []
    for i, page in enumerate(reader.pages, start=1):
        text = page.extract_text() or ""
        if text.strip():
            pages.append({"page_number": i, "text": text})
        else:
            logger.debug("PDF page %d produced no extractable text — skipped", i)
    return pages


def _extract_agent_docx(file_bytes: bytes) -> list[dict[str, Any]]:
    from docx import Document

    doc = Document(io.BytesIO(file_bytes))
    lines = [para.text for para in doc.paragraphs if para.text.strip()]
    text = "\n".join(lines)
    return [{"page_number": None, "text": text}]
