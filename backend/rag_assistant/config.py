import os

# ── Chunking configuration ────────────────────────────────────────────────────
# Override via env vars if needed; defaults match Liyan's original values.
CHUNK_SIZE    = int(os.environ.get("RAG_CHUNK_SIZE",   1500))
CHUNK_OVERLAP = int(os.environ.get("RAG_CHUNK_OVERLAP", 320))

# ── RAG pipeline parameters ───────────────────────────────────────────────────
TOP_K      = int(os.environ.get("RAG_TOP_K",      20))
MAX_TOKENS = int(os.environ.get("RAG_MAX_TOKENS", 4000))
