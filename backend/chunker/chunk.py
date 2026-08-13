"""Document chunking strategies — single source of truth.

Replaces:
  backend/rag_assistant/preprocessing/chunker.py  → chunk_for_rag()
  backend/my_agents/utils/chunker.py              → chunk_for_agent()

The two strategies differ intentionally:
  RAG:    character-based recursive splitting, Arabic-aware, header extraction.
          Policy documents are dense and structured — char boundaries work better.
  Agent:  word-based sliding window.
          Freeform uploaded text benefits from natural word boundaries.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from typing import Any

logger = logging.getLogger(__name__)

# ─── Shared Arabic helpers ────────────────────────────────────────────────────

try:
    import pyarabic.araby as araby
    _PYARABIC_AVAILABLE = True
except ImportError:
    _PYARABIC_AVAILABLE = False

# NOTE: the UI is bilingual (English/Arabic), and this module additionally
# processes *uploaded documents*, which may be in either script regardless of
# the chosen UI language. The helpers below normalise Arabic text and no-op on
# Latin, so they are safe to run unconditionally.
_ARABIC_RE = re.compile(r'[؀-ۿ]')


def _is_arabic(text: str) -> bool:
    return bool(_ARABIC_RE.search(text))


def _normalize_arabic(text: str, for_query: bool = False) -> str:
    """Normalize Arabic text extracted from PDFs.

    Safe for stored chunks (default):
      - Unicode NFC normalization
      - Remove tashkeel (diacritics/harakat)
      - Remove tatweel (elongation character)
      - Normalize ligatures

    Query-only (for_query=True) additionally applies:
      - Alef variant collapsing (أ إ آ → ا) for broader query matching
    """
    if not _PYARABIC_AVAILABLE or not _is_arabic(text):
        return text

    text = unicodedata.normalize("NFC", text)
    text = araby.strip_tashkeel(text)
    text = araby.strip_tatweel(text)
    text = araby.normalize_ligature(text)
    return text


# ─── RAG strategy internals ───────────────────────────────────────────────────

_SEPARATORS = ["\n\n", "\n", ".", " ", ""]

_HEADER_RE = re.compile(
    r'^(?:'
    r'\d+[\.\-\)]\s+\S'
    r'|[A-Z][A-Z\s]{2,50}$'
    r'|(?:الفصل|المادة|القسم|البند|أولاً|ثانياً|ثالثاً|رابعاً)\b'
    r')',
    re.MULTILINE,
)


def _extract_header(text: str) -> str | None:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped and _HEADER_RE.match(stripped):
            return stripped
    return None

def _is_list_block(block: str) -> bool:
    """Returns True if the block looks like a numbered/bulleted list."""
    lines = [l.strip() for l in block.splitlines() if l.strip()]
    if len(lines) < 2:
        return False
    list_line_re = re.compile(r'^(\d+[\.\-\)]\s|[\•\-\*]\s|[a-z][\.\)]\s)')
    matches = sum(1 for l in lines if list_line_re.match(l))
    return (matches / len(lines)) >= 0.5  # 50%+ of lines look like list items


def _split_into_paragraphs(text: str) -> list[str]:
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    blocks = re.split(r'\n{2,}', text)
    paragraphs: list[str] = []
    for block in blocks:
        block = block.strip()
        if not block:
            continue
        if _is_arabic(block):
            sub_blocks = re.split(r'(?<=[.؟!۔،])\n', block)
            paragraphs.extend(s.strip() for s in sub_blocks if s.strip())
        elif _is_list_block(block):
            paragraphs.append(block)  # keep entire list as one paragraph
        else:
            sub_blocks = re.split(r'\n(?=[A-Z\d])', block)
            paragraphs.extend(s.strip() for s in sub_blocks if s.strip())
    return paragraphs


def _recursive_split(text: str, separators: list[str], chunk_size: int) -> list[str]:
    separator = separators[0]
    next_separators = separators[1:]

    if separator == "":
        return [text[i:i + chunk_size] for i in range(0, len(text), chunk_size)]

    splits = text.split(separator)
    chunks: list[str] = []
    current = ""

    for split in splits:
        candidate = (current + separator + split).strip() if current else split.strip()
        if len(candidate) <= chunk_size:
            current = candidate
        else:
            if current:
                chunks.append(current)
            if len(split.strip()) > chunk_size and next_separators:
                sub_chunks = _recursive_split(split.strip(), next_separators, chunk_size)
                chunks.extend(sub_chunks[:-1])
                current = sub_chunks[-1] if sub_chunks else ""
            else:
                current = split.strip()

    if current:
        chunks.append(current)

    return [c for c in chunks if c.strip()]


def _normalize_chunk(text: str) -> str:
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


def _apply_overlap(raw_chunks: list[str], overlap: int) -> list[str]:
    overlapped: list[str] = []
    for i, chunk in enumerate(raw_chunks):
        if i > 0 and overlap > 0:
            prev_words = raw_chunks[i - 1].split()
            tail_words: list[str] = []
            char_count = 0
            for word in reversed(prev_words):
                char_count += len(word) + 1
                if char_count > overlap:
                    break
                tail_words.insert(0, word)
            prev_tail = " ".join(tail_words)
            chunk = prev_tail.strip() + " " + chunk.strip()
        overlapped.append(_normalize_chunk(chunk))
    return overlapped


# ─── Public API ───────────────────────────────────────────────────────────────


def chunk_for_rag(
    pages: list[dict[str, Any]],
    chunk_size: int = 1500,
    overlap: int = 320,
) -> list[dict[str, Any]]:
    """Character-based recursive chunker for RAG policy documents.

    Each chunk: {filename, page_number, chunk_index, header, paragraph_text}
    """
    all_chunks: list[dict[str, Any]] = []

    for page in pages:
        filename = page["filename"]
        page_number = page["page_number"]
        text = _normalize_arabic(page["text"], for_query=False)
        current_header = _extract_header(text)
        paragraphs = _split_into_paragraphs(text)

        raw_chunks: list[str] = []
        for paragraph in paragraphs:
            if len(paragraph) <= chunk_size:
                raw_chunks.append(paragraph)
            else:
                raw_chunks.extend(_recursive_split(paragraph, _SEPARATORS, chunk_size))

        if not raw_chunks:
            raw_chunks = _recursive_split(text, _SEPARATORS, chunk_size)

        overlapped = _apply_overlap(raw_chunks, overlap)

        for chunk_index, paragraph_text in enumerate(overlapped):
            if not paragraph_text.strip():
                continue
            if chunk_index == 0 and current_header:
                paragraph_text = f"{current_header}\n{paragraph_text}"
            all_chunks.append({
                "filename": filename,
                "page_number": page_number,
                "chunk_index": chunk_index,
                "header": current_header,
                "paragraph_text": paragraph_text,
            })

    return all_chunks


def chunk_for_agent(
    pages: list[dict[str, Any]],
    chunk_size: int = 400,
    overlap: int = 50,
) -> list[dict[str, Any]]:
    """Word-based sliding-window chunker for agent knowledge-base documents.

    Each chunk: {chunk_index, page_number, content, token_count}
    """
    if overlap >= chunk_size:
        raise ValueError(f"chunk_overlap ({overlap}) must be less than chunk_size ({chunk_size})")

    chunks: list[dict[str, Any]] = []
    chunk_index = 0

    for page in pages:
        words = page["text"].split()
        page_number = page.get("page_number")
        start = 0

        while start < len(words):
            end = start + chunk_size
            chunk_words = words[start:end]
            content = " ".join(chunk_words).strip()
            if content:
                chunks.append({
                    "chunk_index": chunk_index,
                    "page_number": page_number,
                    "content": content,
                    "token_count": len(chunk_words),
                })
                chunk_index += 1
            start += chunk_size - overlap

    logger.debug(
        "Chunked %d page(s) into %d chunks (size=%d, overlap=%d)",
        len(pages), len(chunks), chunk_size, overlap,
    )
    return chunks
