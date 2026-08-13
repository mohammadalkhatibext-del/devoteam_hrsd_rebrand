"""Cohere embedding — single source of truth for all embed calls in the platform.

Replaces:
  backend/rag_assistant/embeddings/embedder.py
  _embed_texts() in backend/my_agents/service.py
"""

from __future__ import annotations

import logging
import os

import cohere

logger = logging.getLogger(__name__)


_cohere_client: cohere.AsyncClient | None = None


def get_cohere_client() -> cohere.AsyncClient:
    """Return a process-wide Cohere async client.

    Reusing one client keeps the underlying httpx connection pool (TLS session
    + HTTP/2 keep-alive) warm across requests, so the first token of every
    chat stream arrives without a fresh handshake — without this, message #1
    of a session pays a cold TCP+TLS+HTTP/2 setup that buffers the upstream
    response into a single burst and breaks the visual streaming effect.
    """
    global _cohere_client
    if _cohere_client is None:
        base_url: str | None = os.environ.get("COHERE_BASE_URL") or None
        _cohere_client = cohere.AsyncClient(
            api_key=os.environ["COHERE_API_KEY"],
            base_url=base_url,
        )
    return _cohere_client


async def get_embeddings_batch(
    co: cohere.AsyncClient,
    texts: list[str],
    input_type: str = "search_document",
) -> list[list[float]] | None:
    """Embed a batch of texts with Cohere embed-v4.0.

    input_type must be:
      "search_document"  when indexing chunks at ingest time
      "search_query"     when embedding a user question at query time

    Returns a list of float vectors, or None on failure.
    """
    model = os.environ.get("COHERE_EMBED_MODEL", "embed-v4.0")
    try:
        response = await co.embed(
            texts=texts,
            model=model,
            input_type=input_type,
            embedding_types=["float"],  # required for embed-v4.0
        )
        raw = response.embeddings
        if isinstance(raw, list):
            return raw  # type: ignore[return-value]
        return raw.float_  # type: ignore[union-attr]
    except Exception as exc:
        logger.error("Cohere embed error: %s", exc)
        return None


async def get_embedding(
    co: cohere.AsyncClient,
    text: str,
    input_type: str = "search_document",
) -> list[float] | None:
    """Convenience wrapper — embed a single text and return its vector."""
    result = await get_embeddings_batch(co, [text], input_type=input_type)
    return result[0] if result else None
