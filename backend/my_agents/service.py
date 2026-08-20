"""Business logic for the My Agents module.

All public functions are async and accept an oracledb connection as their first
argument so that callers (routes or the trainer worker) can manage connection
lifecycle explicitly.

Schema note: custom_agents uses agent_id as its primary key.
All SQL in this file uses agent_id to reference that column.

Oracle notes:
- Positional bind variables use :1, :2, ... (not $1, $2)
- Named bind variables use :name (dict passed as params)
- Booleans stored as NUMBER(1,0): 1 = true, 0 = false
- NOW() → SYSTIMESTAMP
- DISTINCT ON → ROW_NUMBER() OVER (PARTITION BY ...) subquery
- LIMIT n → FETCH FIRST n ROWS ONLY
- JSONB → JSON (stored as string, Oracle handles it natively)
"""

from __future__ import annotations

import json
import logging
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Any, AsyncGenerator, Optional

import asyncio

from db.pool import fetchall, fetchone, execute, executemany, to_vector
from chunker.embed import get_cohere_client, get_embeddings_batch
from chunker.ingest import ingest_agent_document, queue_agent_document, oci_upload as _oci_upload

logger = logging.getLogger(__name__)


def _friendly_error(exc: Exception) -> str:
    raw = str(exc)
    if "status_code" in raw and "headers" in raw:
        if "402" in raw or "payment" in raw.lower() or "billing" in raw.lower():
            return "payment_required"
        if "429" in raw or "Trial key" in raw or "rate limit" in raw.lower():
            return "rate_limit"
        m = re.search(r"""['"]message['"]\s*:\s*['"]([^'"]+)['"]""", raw)
        if m:
            msg = m.group(1)
            if "payment" in msg.lower() or "billing" in msg.lower():
                return "payment_required"
            return msg
        return "service_error"
    if "embed" in raw.lower():
        return "embedding_failed"
    return raw

# ─── Table name constants ─────────────────────────────────────────────────────

TABLE_USERS = "users"
TABLE_CHAT_HISTORY = "chat_history"
TABLE_CUSTOM_AGENTS = "custom_agents"
TABLE_KNOWLEDGE_BASE_VECTORS = "knowledge_base_vectors"


async def _oci_delete(object_name: str) -> None:
    """Delete an object from OCI Object Storage."""
    import oci as _oci

    def _delete():
        config = _oci.config.from_file(os.environ.get("OCI_CONFIG_FILE", "~/.oci/config"))
        client = _oci.object_storage.ObjectStorageClient(config)
        namespace = os.environ["OCI_NAMESPACE"]
        bucket = os.environ["OCI_BUCKET_NAME"]
        try:
            client.delete_object(namespace, bucket, object_name)
        except _oci.exceptions.ServiceError as e:
            if e.status != 404:
                raise

    await asyncio.to_thread(_delete)




def _to_cohere_history(
    messages: list[dict[str, Any]],
) -> list[dict[str, str]]:
    """Convert DB chat-history rows to the Cohere chat_history format (USER/CHATBOT)."""
    history: list[dict[str, str]] = []
    for msg in messages:
        if msg["role"] == "user":
            history.append({"role": "USER", "message": msg["content"]})
        elif msg["role"] == "assistant":
            history.append({"role": "CHATBOT", "message": msg["content"]})
    return history


def _build_system_prompt(
    agent: dict[str, Any],
    retrieved_chunks: list[dict[str, Any]],
    is_new_chat: bool = False,
) -> str:
    """Assemble the agent's system preamble from its config and any retrieved documents."""
    parts: list[str] = [agent["system_prompt"]]

    if agent.get("learned_behavior"):
        parts.append(
            "\n\n## Learned behavior from past conversations\n"
            + agent["learned_behavior"]
        )

    if retrieved_chunks:
        section = "\n\n## Relevant documents\n"
        for i, chunk in enumerate(retrieved_chunks, start=1):
            section += f"\n[{i}] {chunk['document']}"
        parts.append(section)

    return "".join(parts)


# ─── Agent CRUD ───────────────────────────────────────────────────────────────


async def create_agent(
    conn: Any,
    *,
    user_id: str,
    name: str,
    description: Optional[str],
    system_prompt: str,
) -> dict[str, Any]:
    """Insert a new agent record into custom_agents and return its agent_id and name."""
    agent_id = str(uuid.uuid4())
    await execute(
        conn,
        f"""
        INSERT INTO {TABLE_CUSTOM_AGENTS}
          (agent_id, user_id, name, description, system_prompt,
           learned_behavior, pending_behavior, pending_behavior_chat_id,
           behavior_history, is_active, created_at, updated_at)
        VALUES (:1, :2, :3, :4, :5, NULL, NULL, NULL, '[]', 1, SYSTIMESTAMP, SYSTIMESTAMP)
        """,
        [agent_id, user_id, name, description, system_prompt],
    )
    logger.info("Created agent %s for user %s", agent_id, user_id)
    return {"agent_id": agent_id, "name": name}


async def list_agents(
    conn: Any,
    user_id: str,
) -> list[dict[str, Any]]:
    """Return all active agents owned by user_id, ordered newest-first."""
    rows = await fetchall(
        conn,
        f"""
        SELECT ca.agent_id,
               ca.name,
               ca.description,
               ca.system_prompt,
               ca.learned_behavior,
               CASE WHEN ca.pending_behavior IS NOT NULL THEN 1 ELSE 0 END AS has_pending_proposal,
               ca.trainer_last_run_at,
               ca.created_at,
               NVL(dc.document_count, 0) AS document_count
        FROM {TABLE_CUSTOM_AGENTS} ca
        LEFT JOIN (
            SELECT agent_id, COUNT(DISTINCT storage_path) AS document_count
            FROM {TABLE_KNOWLEDGE_BASE_VECTORS}
            WHERE scope = 'agent'
            GROUP BY agent_id
        ) dc ON dc.agent_id = ca.agent_id
        WHERE ca.user_id = :1 AND ca.is_active = 1
        ORDER BY ca.created_at DESC
        """,
        [user_id],
    )
    for row in rows:
        row["has_pending_proposal"] = bool(row["has_pending_proposal"])
    return rows


async def get_agent(
    conn: Any,
    agent_id: str,
    user_id: str,
) -> Optional[dict[str, Any]]:
    """Fetch a single active agent by agent_id + user_id. Returns None if not found."""
    return await fetchone(
        conn,
        f"""
        SELECT agent_id, user_id, name, description, system_prompt,
               learned_behavior, pending_behavior, trainer_last_run_at,
               is_active, created_at, updated_at
        FROM {TABLE_CUSTOM_AGENTS}
        WHERE agent_id = :1 AND user_id = :2 AND is_active = 1
        """,
        [agent_id, user_id],
    )


async def update_agent(
    conn: Any,
    agent_id: str,
    user_id: str,
    *,
    name: Optional[str] = None,
    description: Optional[str] = None,
    system_prompt: Optional[str] = None,
    learned_behavior: Optional[str] = None,
) -> bool:
    """Update one or more metadata fields on an agent. Returns True if a row was updated."""
    updates: list[str] = []
    params: dict[str, Any] = {}

    if name is not None:
        updates.append("name = :name")
        params["name"] = name
    if description is not None:
        updates.append("description = :description")
        params["description"] = description
    if system_prompt is not None:
        updates.append("system_prompt = :system_prompt")
        params["system_prompt"] = system_prompt
    if learned_behavior is not None:
        updates.append("learned_behavior = :learned_behavior")
        params["learned_behavior"] = learned_behavior

    if not updates:
        return False

    updates.append("updated_at = SYSTIMESTAMP")
    params["agent_id"] = agent_id
    params["user_id"] = user_id

    rowcount = await execute(
        conn,
        f"""
        UPDATE {TABLE_CUSTOM_AGENTS}
        SET {', '.join(updates)}
        WHERE agent_id = :agent_id AND user_id = :user_id AND is_active = 1
        """,
        params,
    )
    return rowcount > 0


async def hard_delete_agent(
    conn: Any,
    agent_id: str,
    user_id: str,
) -> bool:
    """Hard-delete an agent and every artefact tied to it.

    Verifies ownership, then permanently removes:
      - chat_history rows for this agent
      - knowledge_base_vectors chunks for this agent
      - the custom_agents row itself
      - underlying OCI objects (best effort)

    Returns True if the agent row was deleted, False if the agent does not
    exist or does not belong to this user.
    """
    # 1. Verify ownership before touching anything destructive. We accept both
    #    active and previously soft-deleted rows so older soft-deletes get
    #    fully cleaned up the next time the user deletes them again.
    owner_row = await fetchone(
        conn,
        f"""
        SELECT agent_id
        FROM {TABLE_CUSTOM_AGENTS}
        WHERE agent_id = :1 AND user_id = :2
        """,
        [agent_id, user_id],
    )
    if not owner_row:
        return False

    # 2. Collect distinct storage paths so we can remove the OCI objects after
    #    the DB rows are gone.
    paths = await fetchall(
        conn,
        f"""
        SELECT DISTINCT storage_path
        FROM {TABLE_KNOWLEDGE_BASE_VECTORS}
        WHERE agent_id = :1 AND scope = 'agent'
        """,
        [agent_id],
    )

    # 3. Delete chat_history rows (FK → custom_agents.agent_id).
    deleted_chats = await execute(
        conn,
        f"""
        DELETE FROM {TABLE_CHAT_HISTORY}
        WHERE agent_id = :1 AND user_id = :2
        """,
        [agent_id, user_id],
    )

    # 4. Delete vector chunks (FK → custom_agents.agent_id).
    deleted_chunks = await execute(
        conn,
        f"""
        DELETE FROM {TABLE_KNOWLEDGE_BASE_VECTORS}
        WHERE agent_id = :1 AND scope = 'agent'
        """,
        [agent_id],
    )

    # 5. Delete the agent row itself.
    rowcount = await execute(
        conn,
        f"""
        DELETE FROM {TABLE_CUSTOM_AGENTS}
        WHERE agent_id = :1 AND user_id = :2
        """,
        [agent_id, user_id],
    )
    if rowcount == 0:
        # Should be impossible given step 1, but guard against a concurrent delete.
        return False

    # 6. Best-effort OCI cleanup — failures are logged but do not roll back
    #    the DB delete (the bucket can be reconciled later if needed).
    for row in paths:
        storage_path = row["storage_path"]
        if not storage_path:
            continue
        if storage_path.startswith("oci://"):
            parts = storage_path.split("/", 3)
            object_name = parts[3] if len(parts) >= 4 else None
        else:
            object_name = storage_path
        if not object_name:
            continue
        try:
            await _oci_delete(object_name)
        except Exception as exc:
            logger.warning(
                "Failed to delete OCI object %s for agent %s: %s",
                object_name, agent_id, exc,
            )

    logger.info(
        "Hard-deleted agent %s for user %s (chats: %d, chunks: %d, objects: %d)",
        agent_id, user_id, deleted_chats, deleted_chunks, len(paths),
    )
    return True


# ─── Chat ─────────────────────────────────────────────────────────────────────


async def load_chat_history(
    conn: Any,
    chat_id: str,
) -> list[dict[str, Any]]:
    """Load all non-deleted messages for a chat_id ordered by sequence_number."""
    return await fetchall(
        conn,
        f"""
        SELECT role, content, sequence_number
        FROM {TABLE_CHAT_HISTORY}
        WHERE chat_id = :1 AND is_deleted = 0
        ORDER BY sequence_number ASC
        """,
        [chat_id],
    )


async def get_next_sequence_number(
    conn: Any,
    chat_id: str,
) -> int:
    """Return MAX(sequence_number) + 1 for chat_id, or 1 if the chat has no messages yet."""
    row = await fetchone(
        conn,
        f"""
        SELECT COALESCE(MAX(sequence_number), 0) + 1 AS next_seq
        FROM {TABLE_CHAT_HISTORY}
        WHERE chat_id = :1
        """,
        [chat_id],
    )
    return row["next_seq"]


async def insert_message(
    conn: Any,
    *,
    chat_id: str,
    user_id: str,
    agent_id: str,
    sequence_number: int,
    role: str,
    content: str,
    token_count: Optional[int] = None,
    chat_title: Optional[str] = None,
) -> str:
    """Insert one chat message into chat_history and return its new message_id."""
    message_id = str(uuid.uuid4())
    await execute(
        conn,
        f"""
        INSERT INTO {TABLE_CHAT_HISTORY}
          (message_id, chat_id, user_id, agent_type, agent_id, sequence_number,
           role, content, token_count, chat_title,
           trainer_processed, is_deleted, created_at)
        VALUES (:1, :2, :3, 'agent', :4, :5, :6, :7, :8, :9, 0, 0, SYSTIMESTAMP)
        """,
        [message_id, chat_id, user_id, agent_id, sequence_number,
         role, content, token_count, chat_title],
    )
    return message_id


async def query_oracle_for_agent(
    conn: Any,
    agent_id: str,
    query_embedding: list[float],
    n_results: int = 5,
    uploaded_by: str | None = None,
) -> list[dict[str, Any]]:
    """Query the agent's Oracle vector index and return the top matching chunks.

    Defence-in-depth: when `uploaded_by` is supplied the query also restricts to
    rows owned by that user. The agent_id FK already implies ownership (agents
    are user-scoped), but filtering on uploaded_by makes cross-tenant leakage
    impossible even if an agent row were ever shared.

    Returns an empty list (silently) if no embeddings exist yet for this agent.
    """
    try:
        vec = to_vector(query_embedding)
        params: dict[str, Any] = {"agent_id": agent_id, "qvec": vec, "n": n_results}
        sql = f"""
            SELECT content, page_number
            FROM {TABLE_KNOWLEDGE_BASE_VECTORS}
            WHERE agent_id = :agent_id
              AND embedding IS NOT NULL
        """
        if uploaded_by:
            sql += " AND uploaded_by = :uploaded_by"
            params["uploaded_by"] = uploaded_by
        sql += """
            ORDER BY VECTOR_DISTANCE(embedding, :qvec, COSINE)
            FETCH FIRST :n ROWS ONLY
        """
        rows = await fetchall(conn, sql, params)
        return [
            {"document": row["content"], "metadata": {"page_number": row["page_number"]}}
            for row in rows
        ]
    except Exception as exc:
        logger.warning("Oracle vector query skipped for agent %r: %s", agent_id, exc)
        return []


async def stream_chat_response(
    conn: Any,
    *,
    agent: dict[str, Any],
    chat_id: str,
    user_id: str,
    message: str,
    is_new_chat: bool,
) -> AsyncGenerator[str, None]:
    """Embed the query, retrieve context, stream a Cohere response, and persist both messages."""
    co = get_cohere_client()
    model = os.environ.get("COHERE_MODEL", "command-a-03-2025")
    agent_id: str = str(agent["agent_id"])

    # 1. Embed the user's message for RAG retrieval
    try:
        query_embeddings = await get_embeddings_batch(co, [message], input_type="search_query")
        query_embedding = query_embeddings[0]
    except Exception as exc:
        raise RuntimeError(f"Cohere embed failed: {exc}") from exc

    # 2. Retrieve relevant chunks from Oracle vector index (defence-in-depth: uploaded_by filter)
    chunks = await query_oracle_for_agent(conn, agent_id, query_embedding, uploaded_by=user_id)

    # 3. Load conversation history and compute next sequence number
    history_rows = await load_chat_history(conn, chat_id)
    next_seq = await get_next_sequence_number(conn, chat_id)

    # 4. Persist the user message
    chat_title: Optional[str] = message[:60] if is_new_chat else None
    await insert_message(
        conn,
        chat_id=chat_id,
        user_id=user_id,
        agent_id=agent_id,
        sequence_number=next_seq,
        role="user",
        content=message,
        chat_title=chat_title,
    )

    # 5. Build system prompt and Cohere chat history
    system_prompt = _build_system_prompt(agent, chunks, is_new_chat=is_new_chat)
    cohere_history = _to_cohere_history(history_rows)

    yield json.dumps({"status": "Searching knowledge base…"})

    # 6. Stream from Cohere and collect full response
    full_text = ""
    token_count: Optional[int] = None

    try:
        async for event in co.chat_stream(
            message=message,
            model=model,
            preamble=system_prompt,
            chat_history=cohere_history,
        ):
            if event.event_type == "text-generation":
                chunk_text_fragment: str = event.text
                full_text += chunk_text_fragment
                yield json.dumps({"token": chunk_text_fragment})
            elif event.event_type == "stream-end":
                try:
                    token_count = (
                        event.response.meta.tokens.output_tokens
                        if event.response and event.response.meta and event.response.meta.tokens
                        else None
                    )
                except Exception:
                    token_count = None
    except Exception as exc:
        logger.error("Cohere chat_stream error for agent %s: %s", agent_id, exc)
        yield json.dumps({"error": _friendly_error(exc)})
        return

    # 7. Persist the assistant message
    assistant_message_id = await insert_message(
        conn,
        chat_id=chat_id,
        user_id=user_id,
        agent_id=agent_id,
        sequence_number=next_seq + 1,
        role="assistant",
        content=full_text,
        token_count=token_count,
    )

    yield json.dumps({"done": True, "chat_id": chat_id, "message_id": assistant_message_id})


# ─── Document upload ──────────────────────────────────────────────────────────


async def ingest_document(
    conn: Any,
    *,
    agent_id: str,
    user_id: str,
    filename: str,
    mime_type: str,
    file_bytes: bytes,
) -> dict[str, Any]:
    """Ingest a document into an agent's knowledge base.

    Delegates to chunker.ingest. When ASYNC_INGEST=true the file is uploaded to
    OCI and queued for the chunker worker — returns {"status": "processing", ...}.
    Otherwise processes synchronously and returns {"chunks_created": N, ...}.
    """
    if os.environ.get("ASYNC_INGEST", "false").lower() == "true":
        return await queue_agent_document(
            conn,
            agent_id=agent_id,
            user_id=user_id,
            filename=filename,
            mime_type=mime_type,
            file_bytes=file_bytes,
        )
    return await ingest_agent_document(
        conn,
        agent_id=agent_id,
        user_id=user_id,
        filename=filename,
        mime_type=mime_type,
        file_bytes=file_bytes,
    )


async def list_documents(
    conn: Any,
    agent_id: str,
) -> list[dict[str, Any]]:
    """Return one row per uploaded document for an agent, with the total chunk count."""
    return await fetchall(
        conn,
        f"""
        SELECT original_filename, storage_path, status, created_at, chunk_count
        FROM (
            SELECT original_filename, storage_path, status, created_at,
                   COUNT(*) OVER (PARTITION BY storage_path) AS chunk_count,
                   ROW_NUMBER() OVER (PARTITION BY storage_path ORDER BY created_at ASC) AS rn
            FROM {TABLE_KNOWLEDGE_BASE_VECTORS}
            WHERE agent_id = :1 AND scope = 'agent'
        )
        WHERE rn = 1
        ORDER BY created_at ASC
        """,
        [agent_id],
    )


async def delete_document(
    conn: Any,
    *,
    agent_id: str,
    user_id: str,
    storage_path: str,
) -> bool:
    """Delete a document and its chunks from the DB, and the raw file from OCI."""
    # 1. Delete from OCI if applicable
    if storage_path.startswith("oci://"):
        # Format: oci://bucket_name/object_name
        parts = storage_path.split("/", 3)
        if len(parts) >= 4:
            object_name = parts[3]
            try:
                await _oci_delete(object_name)
            except Exception as exc:
                logger.warning("Failed to delete object %s from OCI: %s", object_name, exc)
    else:
        try:
            await _oci_delete(storage_path)
        except Exception as exc:
            logger.warning("Failed to delete object %s from OCI: %s", storage_path, exc)

    # 2. Delete chunks from Oracle
    rowcount = await execute(
        conn,
        f"""
        DELETE FROM {TABLE_KNOWLEDGE_BASE_VECTORS}
        WHERE agent_id = :1 AND uploaded_by = :2 AND storage_path = :3
        """,
        [agent_id, user_id, storage_path],
    )

    logger.info("Deleted document %s for agent %s (rows: %d)", storage_path, agent_id, rowcount)
    return rowcount > 0


# ─── Rating ───────────────────────────────────────────────────────────────────


async def rate_chat(
    conn: Any,
    *,
    agent_id: str,
    chat_id: str,
    user_id: str,
    rating: str,
    feedback: Optional[str],
) -> bool:
    """Apply a rating to the last assistant message in a chat. Returns True if a row was updated."""
    ownership = await fetchone(
        conn,
        f"""
        SELECT 1 AS exists_flag FROM {TABLE_CHAT_HISTORY}
        WHERE chat_id = :1 AND user_id = :2 AND agent_id = :3
        FETCH FIRST 1 ROW ONLY
        """,
        [chat_id, user_id, agent_id],
    )
    if not ownership:
        return False

    rowcount = await execute(
        conn,
        f"""
        UPDATE {TABLE_CHAT_HISTORY}
        SET rating = :rating,
            rating_feedback = :feedback,
            trainer_processed = 0
        WHERE chat_id = :chat_id
          AND role = 'assistant'
          AND sequence_number = (
              SELECT MAX(sequence_number)
              FROM {TABLE_CHAT_HISTORY}
              WHERE chat_id = :chat_id AND role = 'assistant'
          )
        """,
        {"rating": rating, "feedback": feedback, "chat_id": chat_id},
    )
    return rowcount > 0


# ─── Behavior confirm / reject ────────────────────────────────────────────────


async def confirm_behavior(
    conn: Any,
    agent_id: str,
    user_id: str,
    edited_behavior: str | None = None,
) -> bool:
    """Promote pending_behavior to learned_behavior and archive the previous value.

    Returns False if no pending proposal exists.
    """
    row = await fetchone(
        conn,
        f"""
        SELECT pending_behavior, pending_behavior_chat_id,
               learned_behavior, behavior_history
        FROM {TABLE_CUSTOM_AGENTS}
        WHERE agent_id = :1
          AND user_id   = :2
          AND is_active = 1
          AND pending_behavior IS NOT NULL
        """,
        [agent_id, user_id],
    )
    if not row:
        return False

    raw_history = row["behavior_history"]
    if isinstance(raw_history, str):
        history: list = json.loads(raw_history)
    elif raw_history is None:
        history = []
    else:
        history = list(raw_history)

    history.append(
        {
            "snapshot": row["learned_behavior"],
            "confirmed_at": datetime.now(timezone.utc).isoformat(),
            "triggered_by_chat_id": (
                str(row["pending_behavior_chat_id"])
                if row["pending_behavior_chat_id"]
                else None
            ),
            "rating_was_positive": True,
        }
    )

    final_behavior = (
        edited_behavior.strip()
        if edited_behavior and edited_behavior.strip()
        else row["pending_behavior"]
    )

    await execute(
        conn,
        f"""
        UPDATE {TABLE_CUSTOM_AGENTS}
        SET learned_behavior         = :1,
            pending_behavior         = NULL,
            pending_behavior_chat_id = NULL,
            behavior_history         = :2,
            updated_at               = SYSTIMESTAMP
        WHERE agent_id = :3 AND user_id = :4
        """,
        [final_behavior, json.dumps(history), agent_id, user_id],
    )
    logger.info("Behavior confirmed for agent %s", agent_id)
    return True


async def reject_behavior(
    conn: Any,
    agent_id: str,
    user_id: str,
) -> bool:
    """Clear pending_behavior without modifying learned_behavior.

    Returns False if no pending proposal exists.
    """
    row = await fetchone(
        conn,
        f"""
        SELECT 1 AS exists_flag FROM {TABLE_CUSTOM_AGENTS}
        WHERE agent_id = :1
          AND user_id   = :2
          AND is_active = 1
          AND pending_behavior IS NOT NULL
        """,
        [agent_id, user_id],
    )
    if not row:
        return False

    await execute(
        conn,
        f"""
        UPDATE {TABLE_CUSTOM_AGENTS}
        SET pending_behavior         = NULL,
            pending_behavior_chat_id = NULL,
            updated_at               = SYSTIMESTAMP
        WHERE agent_id = :1 AND user_id = :2
        """,
        [agent_id, user_id],
    )
    logger.info("Behavior rejected for agent %s", agent_id)
    return True
