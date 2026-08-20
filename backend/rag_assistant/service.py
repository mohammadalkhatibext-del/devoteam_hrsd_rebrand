"""Service layer for the RAG Assistant module.

Orchestrates the full ingest and query flows:
  - oracledb connection from db/pool.py
  - Cohere AsyncClient for embeddings and generation
  - Oracle 23ai VECTOR index for vector storage
  - OCI Object Storage for raw PDF/DOCX file storage
  - knowledge_base_vectors table for document tracking

Ingest pipeline lives in chunker/ingest.py — this module delegates to it.
Set ASYNC_INGEST=true to have uploads enqueued for the chunker worker container
instead of processing synchronously (default: false).
"""

from __future__ import annotations

import asyncio
import datetime
import json
import logging
import os
from typing import Any

from auth.scopes import is_ceo, is_ceo_scope
from db.pool import execute, fetchall, fetchone
from chunker.embed import get_cohere_client
from chunker.ingest import ingest_rag_document, queue_rag_document
from rag_assistant.config import TOP_K
from rag_assistant.rag.rag_pipeline import rag_query as _rag_query, rag_query_stream as _rag_query_stream

logger = logging.getLogger(__name__)

TABLE_KNOWLEDGE_BASE_VECTORS = "knowledge_base_vectors"


# ── Document ingestion ────────────────────────────────────────────────────────

async def ingest_document(
    conn: Any,
    *,
    uploaded_by: str,
    filename: str,
    mime_type: str,
    file_bytes: bytes,
    scope: str = "public",
    user_role: str = "user",
) -> dict[str, Any]:
    """Ingest a policy document into the RAG knowledge base.

    Delegates to chunker.ingest. When ASYNC_INGEST=true the file is uploaded to
    OCI and queued for the chunker worker — returns {"status": "processing", ...}.
    Otherwise processes synchronously and returns {"chunks_created": N, ...}.
    """
    if os.environ.get("ASYNC_INGEST", "false").lower() == "true":
        return await queue_rag_document(
            conn,
            uploaded_by=uploaded_by,
            filename=filename,
            mime_type=mime_type,
            file_bytes=file_bytes,
            scope=scope,
        )
    return await ingest_rag_document(
        conn,
        uploaded_by=uploaded_by,
        filename=filename,
        mime_type=mime_type,
        file_bytes=file_bytes,
        scope=scope,
    )


async def list_documents(
    conn: Any,
    *,
    user_id: str | None = None,
    user_role: str = "user",
) -> list[dict[str, Any]]:
    """Return one row per uploaded policy document visible to the caller.

    Visibility rules (must match _build_scope_clause in rag_pipeline):
      - Everyone sees scope='public' rows.
      - If user_id is provided, they also see their own scope='personal' rows.
      - Ministers additionally see all scope='minister' rows.
    """
    from rag_assistant.rag.rag_pipeline import _build_scope_clause

    scope_sql, scope_params = _build_scope_clause(user_id, user_role)

    return await fetchall(
        conn,
        f"""
        SELECT original_filename, storage_path, scope, status, created_at, chunk_count
        FROM (
            SELECT original_filename, storage_path, scope, status, created_at,
                   COUNT(*) OVER (PARTITION BY storage_path) AS chunk_count,
                   ROW_NUMBER() OVER (PARTITION BY storage_path ORDER BY created_at ASC) AS rn
            FROM {TABLE_KNOWLEDGE_BASE_VECTORS} kbv
            WHERE ({scope_sql})
        )
        WHERE rn = 1
        ORDER BY created_at ASC
        """,
        scope_params,
    )


# ── My Documents (CMS) ────────────────────────────────────────────────────────


async def list_my_documents(
    conn: Any,
    *,
    user_id: str,
    user_role: str = "user",
) -> dict[str, list[dict[str, Any]]]:
    """Bucketed listing for the My Documents modal.

    Sections (each a list of per-document entries):
      - private  : scope='personal' rows owned by the current user.
      - minister : scope='minister' rows visible to the caller — all minister
                   docs if the caller has role='minister', otherwise only the
                   docs the caller uploaded (mirrors _build_scope_clause).
      - public   : ALL public rows. Each row carries `is_owner` so the FE can
                   show the Delete button only on docs the caller uploaded.

    Each row: { filename, document_id, scope, is_owner, chunk_count, uploaded_at }
    `document_id` is the base64url-encoded storage_path, the same token used
    by the /documents/serve endpoint.
    """
    import base64

    def encode_doc_id(storage_path: str) -> str:
        return (
            base64.urlsafe_b64encode(storage_path.encode())
            .decode()
            .rstrip("=")
        )

    # Ministers see ALL minister-scope docs; non-ministers see only their own uploads.
    minister_clause = (
        "scope = 'minister'"
        if is_ceo(user_role)
        else "scope = 'minister' AND uploaded_by = :user_id"
    )

    rows = await fetchall(
        conn,
        f"""
        SELECT d.original_filename, d.storage_path, d.scope, d.uploaded_by,
               d.created_at, d.chunk_count, u.display_name AS uploaded_by_name
        FROM (
            SELECT original_filename, storage_path, scope, uploaded_by, created_at,
                   COUNT(*) OVER (PARTITION BY storage_path, scope) AS chunk_count,
                   ROW_NUMBER() OVER (PARTITION BY storage_path, scope ORDER BY created_at ASC) AS rn
            FROM {TABLE_KNOWLEDGE_BASE_VECTORS}
            WHERE scope IN ('public', 'personal', 'minister')
              AND (
                    scope = 'public'
                 OR (scope = 'personal' AND user_id = :user_id)
                 OR ({minister_clause})
              )
        ) d
        LEFT JOIN users u ON u.user_id = d.uploaded_by
        WHERE d.rn = 1
        ORDER BY d.created_at DESC
        """,
        {"user_id": user_id},
    )

    private: list[dict[str, Any]] = []
    minister: list[dict[str, Any]] = []
    public: list[dict[str, Any]] = []

    for row in rows:
        is_owner = row["uploaded_by"] == user_id
        # Ministers can delete any minister-scope document, including those
        # uploaded by other users. Everyone else can only delete their own.
        can_delete = is_owner or (is_ceo(user_role) and is_ceo_scope(row["scope"]))
        entry = {
            "filename": row["original_filename"],
            "document_id": encode_doc_id(row["storage_path"]),
            "scope": row["scope"],
            "is_owner": is_owner,
            "can_delete": can_delete,
            "chunk_count": int(row.get("chunk_count") or 0),
            "uploaded_at": row["created_at"].isoformat() if row.get("created_at") else None,
            "uploaded_by_name": row.get("uploaded_by_name"),
        }
        if row["scope"] == "personal":
            private.append(entry)
        elif row["scope"] == "minister":
            minister.append(entry)
        else:
            public.append(entry)

    return {"private": private, "minister": minister, "public": public}


async def delete_document(
    conn: Any,
    *,
    user_id: str,
    storage_path: str,
    user_role: str = "user",
) -> int:
    """Delete a document, both from Oracle and OCI.

    Permission:
      - The caller is the uploader of at least one chunk row with this
        storage_path, OR
      - The caller has role='minister' and the rows are scope='minister'
        (ministers can delete any minister-scope document, including those
        uploaded by other users).

    Returns the number of chunk rows deleted (0 means not found / not owned).
    """
    # 1. Authorisation. Either the caller owns the doc, or they are a
    # minister deleting a minister-scope doc someone else uploaded.
    auth_row = await fetchone(
        conn,
        f"""
        SELECT
            SUM(CASE WHEN uploaded_by = :user_id THEN 1 ELSE 0 END) AS owned,
            SUM(CASE WHEN scope = 'minister' THEN 1 ELSE 0 END)     AS minister_rows
        FROM {TABLE_KNOWLEDGE_BASE_VECTORS}
        WHERE storage_path = :storage_path
        """,
        {"storage_path": storage_path, "user_id": user_id},
    )
    is_owner = bool(auth_row and int(auth_row.get("owned") or 0) > 0)
    is_minister_doc = bool(auth_row and int(auth_row.get("minister_rows") or 0) > 0)
    minister_override = user_role == "minister" and is_minister_doc
    if not is_owner and not minister_override:
        return 0

    # 2. Best-effort OCI delete first. If OCI cleanup fails we still proceed
    # with the DB delete: the row would otherwise re-surface in the listing
    # forever and continue to consume vector index space.
    object_name: str | None = None
    if storage_path.startswith("oci://"):
        parts = storage_path.split("/", 3)
        if len(parts) >= 4:
            object_name = parts[3]
    else:
        object_name = storage_path

    if object_name:
        try:
            from my_agents.service import _oci_delete  # reuse the existing helper
            await _oci_delete(object_name)
        except Exception as exc:
            logger.warning(
                "OCI delete failed for storage_path=%r object=%r: %s",
                storage_path, object_name, exc,
            )

    # 3. Delete every chunk for this storage_path. For owners we scope to
    # their own rows (preserves the existing contract). For a minister
    # acting on someone else's minister-scope doc we delete all rows for
    # this storage_path so the uploader's Minister section no longer shows
    # the document — the uploader's separate personal shadow (different
    # storage_path) is intentionally left untouched.
    if minister_override and not is_owner:
        rowcount = await execute(
            conn,
            f"""
            DELETE FROM {TABLE_KNOWLEDGE_BASE_VECTORS}
            WHERE storage_path = :storage_path
            """,
            {"storage_path": storage_path},
        )
    else:
        rowcount = await execute(
            conn,
            f"""
            DELETE FROM {TABLE_KNOWLEDGE_BASE_VECTORS}
            WHERE storage_path = :storage_path AND uploaded_by = :user_id
            """,
            {"storage_path": storage_path, "user_id": user_id},
        )
    logger.info(
        "Deleted document storage_path=%r by user=%s role=%s (%d chunk rows removed)",
        storage_path, user_id, user_role, rowcount,
    )
    return rowcount


# ── Query ─────────────────────────────────────────────────────────────────────

async def query(
    *,
    conn: Any,
    user_query: str,
    top_k: int = TOP_K,
    user_id: str | None = None,
    user_role: str = "user",
    chat_id: str | None = None,
    filenames: list[str] | None = None,
    newly_uploaded: list[str] | None = None,
) -> dict[str, Any]:
    """
    Run the RAG query pipeline using Oracle vector search.

    When chat_id is supplied the flow is:
      1. Load memory summary + last 2 raw turns from Oracle.
      2. Single Cohere pre-check call: classifies intent + reformulates query.
           intent = "chitchat"        → return LLM-generated conversational reply immediately
                                        (no vector search, no document retrieval).
           intent = "summary_request" → answer entirely from conversation history
                                        (no vector search, no document retrieval).
           intent = "follow_up"       → run RAG with self-contained reformulated query.
           intent = "new_question"    → run RAG with original query.
      3. Inject memory context (summary + last 2 raw turns) into the RAG prompt.
      4. Fire-and-forget: update Chat Observer memory after every turn.

    Maximum 2 Cohere calls per turn regardless of intent.

    Returns:
        {"answer": str, "citations": [...]}
    """
    from rag_assistant.memory import (
        load_context_for_query,
        classify_and_reformulate,
        build_memory_context,
        update_memory,
        answer_from_history,
    )

    co = get_cohere_client()

    # ── Step 1: Load memory ───────────────────────────────────────────────────
    summary: dict = {}
    recent_turns: list = []

    if chat_id:
        try:
            summary, recent_turns = await load_context_for_query(conn, chat_id)
        except Exception as exc:
            logger.warning("Memory load failed chat_id=%s: %s", chat_id, exc)

    # ── Step 2: Single pre-check — classify intent + reformulate ─────────────
    # Always runs when chat_id is present so first-turn greetings are caught too.
    intent = "new_question"
    reformulated = user_query
    pre_check: dict = {}

    if chat_id:
        try:
            pre_check = await classify_and_reformulate(co, user_query, summary, recent_turns, newly_uploaded)
            intent = pre_check["intent"]
            reformulated = pre_check["reformulated_query"]
            logger.debug(
                "Pre-check chat_id=%s intent=%s reformulated=%r",
                chat_id, intent, reformulated,
            )
        except Exception as exc:
            logger.warning("Pre-check failed chat_id=%s: %s", chat_id, exc)

    # ── Step 3: Branch on intent ──────────────────────────────────────────────
    if intent == "chitchat":
        # Return the LLM-generated conversational reply — no RAG, no citations.
        # chitchat_response is always non-empty when intent == "chitchat".
        result = {"answer": pre_check.get("chitchat_response", ""), "citations": []}
    elif intent == "summary_request" and chat_id:
        # Skip RAG entirely — answer from full conversation history
        result = await answer_from_history(co, conn, chat_id, user_query)
    else:
        # Build memory context block for injection into the RAG prompt
        conversation_context = (
            build_memory_context(summary, recent_turns)
            if (summary or recent_turns) else ""
        )
        # Run RAG with (possibly reformulated) self-contained query
        result = await _rag_query(
            co, conn, reformulated,
            top_k=top_k,
            user_id=user_id,
            user_role=user_role,
            conversation_context=conversation_context,
            filenames=filenames or None,
            newly_uploaded=newly_uploaded or None,
        )

    # ── Step 4: Update Chat Observer memory async (fire-and-forget) ──────────
    if chat_id:
        asyncio.create_task(
            update_memory(
                co=co,
                chat_id=chat_id,
                user_id=user_id or "",
                user_question=user_query,
                assistant_answer=result.get("answer", ""),
                existing_summary=summary,
                newly_uploaded=newly_uploaded or None,
                intent=intent,
            )
        )

    return result


def _json_default(obj: Any) -> Any:
    if isinstance(obj, (datetime.datetime, datetime.date)):
        return obj.isoformat()
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


async def query_stream(
    *,
    conn: Any,
    user_query: str,
    top_k: int = TOP_K,
    user_id: str | None = None,
    user_role: str = "user",
    chat_id: str | None = None,
    filenames: list[str] | None = None,
    newly_uploaded: list[str] | None = None,
):
    """
    Streaming version of query(). Async generator that yields raw JSON strings:
      json.dumps({"status": "..."})
      json.dumps({"token": "..."})
      json.dumps({"error": "..."})
      json.dumps({"done": True, "citations": [...]})

    The router's event_generator() wraps each yielded string with 'data: ...\\n\\n'.
    """
    from rag_assistant.memory import (
        load_context_for_query,
        classify_and_reformulate,
        build_memory_context,
        update_memory,
        answer_from_history,
    )

    co = get_cohere_client()

    # ── Step 1: Load memory ───────────────────────────────────────────────────
    summary: dict = {}
    recent_turns: list = []
    if chat_id:
        try:
            summary, recent_turns = await load_context_for_query(conn, chat_id)
        except Exception as exc:
            logger.warning("Memory load failed chat_id=%s: %s", chat_id, exc)

    # ── Step 2: Pre-check — classify intent + reformulate ─────────────────────
    intent = "new_question"
    reformulated = user_query
    pre_check: dict = {}
    if chat_id:
        try:
            pre_check = await classify_and_reformulate(co, user_query, summary, recent_turns, newly_uploaded)
            intent = pre_check["intent"]
            reformulated = pre_check["reformulated_query"]
        except Exception as exc:
            logger.warning("Pre-check failed chat_id=%s: %s", chat_id, exc)

    # ── Step 3: Branch on intent ──────────────────────────────────────────────
    final_answer = ""
    final_citations: list = []

    if intent == "chitchat":
        final_answer = pre_check.get("chitchat_response", "")
        yield json.dumps({"token": final_answer})

    elif intent == "summary_request" and chat_id:
        result = await answer_from_history(co, conn, chat_id, user_query)
        final_answer = result.get("answer", "")
        yield json.dumps({"token": final_answer})

    else:
        conversation_context = (
            build_memory_context(summary, recent_turns)
            if (summary or recent_turns) else ""
        )
        async for event in _rag_query_stream(
            co, conn, reformulated,
            top_k=top_k,
            user_id=user_id,
            user_role=user_role,
            conversation_context=conversation_context,
            filenames=filenames or None,
            newly_uploaded=newly_uploaded or None,
        ):
            if event["type"] == "token":
                final_answer += event["text"]
                yield json.dumps({"token": event["text"]})
            elif event["type"] == "error":
                yield json.dumps({"error": event["message"]})
                return
            elif event["type"] == "done":
                # Early exit (no relevant docs): answer carries the message, no tokens
                if not final_answer:
                    final_answer = event["answer"]
                    yield json.dumps({"token": final_answer})
                final_citations = event["citations"]

    # ── Step 4: Fire-and-forget memory update ─────────────────────────────────
    if chat_id:
        asyncio.create_task(
            update_memory(
                co=co,
                chat_id=chat_id,
                user_id=user_id or "",
                user_question=user_query,
                assistant_answer=final_answer,
                existing_summary=summary,
                newly_uploaded=newly_uploaded or None,
                intent=intent,
            )
        )

    yield json.dumps({"done": True, "citations": final_citations}, default=_json_default)
