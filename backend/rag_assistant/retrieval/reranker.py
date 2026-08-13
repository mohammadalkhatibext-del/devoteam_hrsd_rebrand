"""Reranking module — wraps Cohere rerank-multilingual-v3.0.

Chosen over rerank-v3.0 (English-only) because this system is bilingual (Arabic + English).
rerank-multilingual-v3.0 handles both languages natively in a single call.

Responsibilities:
  - Take a list of candidate chunks and a query
  - Return them reordered by relevance score (highest first), trimmed to top_n
  - Gracefully fall back to original order if rerank call fails
"""

import logging
import os

import cohere

logger = logging.getLogger(__name__)

RERANK_MODEL = os.environ.get("COHERE_RERANK_MODEL", "rerank-multilingual-v3.0")


async def rerank_chunks(
    co: cohere.AsyncClient,
    query: str,
    chunks: list[str],
    metadatas: list[dict],
    top_n: int,
) -> tuple[list[str], list[dict]]:
    """
    Rerank candidate chunks against the query using Cohere rerank-multilingual-v3.0.

    Args:
        co:        Cohere async client.
        query:     The user's question (Arabic or English).
        chunks:    Flat list of chunk texts in original retrieval order.
        metadatas: Parallel list of metadata dicts (same index as chunks).
        top_n:     How many top results to return after reranking.

    Returns:
        (reranked_chunks, reranked_metadatas) — both trimmed to top_n, best first.
        Falls back to original order (trimmed to top_n) if the rerank call fails.
    """
    if not chunks:
        return [], []

    try:
        response = await co.rerank(
            model=RERANK_MODEL,
            query=query,
            documents=chunks,
            top_n=top_n,
            return_documents=False,  # we already hold the docs locally
        )

        reranked_chunks    = []
        reranked_metadatas = []
        for result in response.results:          # already sorted best-first by Cohere
            reranked_chunks.append(chunks[result.index])
            meta = dict(metadatas[result.index])
            meta["relevance_score"] = result.relevance_score
            reranked_metadatas.append(meta)

        return reranked_chunks, reranked_metadatas

    except Exception as exc:
        logger.warning(
            "Rerank call failed (%s) — falling back to original embedding order.", exc
        )
        return chunks[:top_n], metadatas[:top_n]