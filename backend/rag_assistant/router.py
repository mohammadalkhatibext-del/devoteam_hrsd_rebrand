"""RAG Assistant — query router.

Exposes POST /rag-assistant/query for asking questions against the
indexed policy documents.

Auth: JWT Bearer token required (same dependency as My Agents).
DB:   Oracle 23ai connection from db.pool — vector retrieval uses
      VECTOR_DISTANCE on knowledge_base_vectors.

Chat history: every turn (user question + assistant answer) is persisted
to the chat_history table with agent_type = 'rag'. The frontend supplies
chat_id on subsequent turns so the thread can be resumed; on the first
turn chat_id may be null and the frontend-generated thread ID is accepted.
"""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from typing import Any, Optional

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

import db.pool as _db_pool_module
from auth.dependencies import get_current_user
from db.pool import execute, fetchone, get_db
from rag_assistant import service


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
    return raw

router = APIRouter(prefix="/rag-assistant", tags=["RAG Assistant"])

_bg_tasks: set[asyncio.Task] = set()

_TITLE_MAX = 80


class QueryRequest(BaseModel):
    question: str
    top_k: int = 20
    chat_id: Optional[str] = None   # omit on the first turn; echo back on subsequent turns
    filenames: Optional[list[str]] = None  # filenames from the thread's UI file cards; restricts retrieval to these docs
    newly_uploaded: Optional[list[str]] = None  # filenames flushed from the pending buffer at send time


class QueryResponse(BaseModel):
    question:  str
    answer:    str
    citations: list[dict[str, Any]]
    chat_id:   str                   # stable thread ID; carry this on every subsequent request


# ── Persistence helpers ───────────────────────────────────────────────────────

async def _next_sequence(conn: Any, chat_id: str) -> int:
    row = await fetchone(
        conn,
        """
        SELECT COALESCE(MAX(sequence_number), 0) + 1 AS next_seq
        FROM chat_history
        WHERE chat_id = :chat_id
        """,
        {"chat_id": chat_id},
    )
    return int(row["next_seq"]) if row else 1


async def _persist_turn(
    conn: Any,
    *,
    user_id: str,
    chat_id: str,
    role: str,
    content: str,
    chat_title: Optional[str],
) -> None:
    seq = await _next_sequence(conn, chat_id)
    await execute(
        conn,
        """
        INSERT INTO chat_history
            (message_id, chat_id, user_id, agent_type, agent_id,
             sequence_number, role, content, action_type, chat_title,
             trainer_processed, is_deleted, created_at)
        VALUES
            (:message_id, :chat_id, :user_id, 'rag', NULL,
             :sequence_number, :role, :content, NULL, :chat_title,
             0, 0, SYSTIMESTAMP)
        """,
        {
            "message_id": str(uuid.uuid4()),
            "chat_id": chat_id,
            "user_id": user_id,
            "sequence_number": seq,
            "role": role,
            "content": content,
            "chat_title": chat_title,
        },
    )


def _citations_json_default(obj: Any) -> Any:
    """JSON encoder fallback for datetime values inside citation rows."""
    if hasattr(obj, "isoformat"):
        return obj.isoformat()
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


async def _persist_citations(
    conn: Any,
    *,
    user_id: str,
    chat_id: str,
    citations: list[dict[str, Any]],
) -> None:
    """Store citations for the most-recently-saved assistant turn as a sibling
    tool row (action_type='citations'), so other browsers loading the thread
    can re-attach the source rows under the answer.

    Same conventions as the file_card rows: role='tool', JSON content payload.
    The frontend's hydrateBackendMessages parses content.type to dispatch.
    """
    if not citations:
        return
    seq = await _next_sequence(conn, chat_id)
    await execute(
        conn,
        """
        INSERT INTO chat_history
            (message_id, chat_id, user_id, agent_type, agent_id,
             sequence_number, role, content, action_type, chat_title,
             trainer_processed, is_deleted, created_at)
        VALUES
            (:message_id, :chat_id, :user_id, 'rag', NULL,
             :sequence_number, 'tool', :content, 'citations', NULL,
             0, 0, SYSTIMESTAMP)
        """,
        {
            "message_id": str(uuid.uuid4()),
            "chat_id": chat_id,
            "user_id": user_id,
            "sequence_number": seq,
            "content": json.dumps(
                {"type": "citations", "citations": citations},
                ensure_ascii=False,
                default=_citations_json_default,
            ),
        },
    )


# ── Endpoint ──────────────────────────────────────────────────────────────────

@router.post(
    "/query",
    response_model=QueryResponse,
    summary="Query the RAG Consultation Agent",
    description=(
        "Ask a question against the indexed policy documents. "
        "The agent retrieves the most relevant chunks, builds a prompt, "
        "and returns an answer with inline citations. "
        "Responds in the same language as the question (Arabic or English). "
        "Pass the returned chat_id on subsequent requests to continue the thread."
    ),
    responses={
        200: {"description": "Answer with citations"},
        401: {"description": "Invalid or missing JWT"},
        500: {"description": "Cohere or Oracle vector search error"},
    },
)
async def query_rag(
    body: QueryRequest,
    current_user: dict = Depends(get_current_user),
    conn = Depends(get_db),
) -> QueryResponse:
    """Handle POST /rag-assistant/query."""
    user_id = str(current_user["user_id"])

    # Accept a frontend-generated thread ID or mint a fresh one.
    chat_id = body.chat_id or str(uuid.uuid4())

    # Set chat_title only on the first turn so MAX(chat_title) in the sidebar
    # query keeps the original question as the thread title.
    existing = await fetchone(
        conn,
        "SELECT 1 AS x FROM chat_history WHERE chat_id = :chat_id FETCH FIRST 1 ROWS ONLY",
        {"chat_id": chat_id},
    )
    title = None if existing else body.question[:_TITLE_MAX]

    await _persist_turn(
        conn,
        user_id=user_id,
        chat_id=chat_id,
        role="user",
        content=body.question,
        chat_title=title,
    )

    result = await service.query(
        conn=conn,
        user_query=body.question,
        top_k=body.top_k,
        user_id=user_id,
        user_role=current_user.get("role", "user"),
        chat_id=chat_id,
        filenames=body.filenames or None,
        newly_uploaded=body.newly_uploaded or None,
    )

    await _persist_turn(
        conn,
        user_id=user_id,
        chat_id=chat_id,
        role="assistant",
        content=result["answer"],
        chat_title=None,
    )

    await _persist_citations(
        conn,
        user_id=user_id,
        chat_id=chat_id,
        citations=result.get("citations") or [],
    )

    return QueryResponse(
        question=body.question,
        answer=result["answer"],
        citations=result["citations"],
        chat_id=chat_id,
    )


@router.post(
    "/query/stream",
    summary="Query the RAG Consultation Agent (streaming)",
    description=(
        "Same as POST /query but streams the reply as Server-Sent Events. "
        "Events: {status}, {token}, {done, chat_id, sources}, {error}."
    ),
    responses={
        200: {"description": "text/event-stream — SSE token stream"},
        401: {"description": "Invalid or missing JWT"},
    },
)
async def query_rag_stream(
    body: QueryRequest,
    current_user: dict = Depends(get_current_user),
):
    """Handle POST /rag-assistant/query/stream — stream the RAG answer via real Cohere token streaming.

    All DB access (persist user turn, stream, persist assistant turn) runs inside a
    detached asyncio task with its own pool connection so the assistant message is
    saved to Oracle even if the SSE client disconnects mid-stream.
    """
    user_id = str(current_user["user_id"])
    chat_id = body.chat_id or str(uuid.uuid4())

    queue: asyncio.Queue = asyncio.Queue()

    async def _generate() -> None:
        async with _db_pool_module.db_pool.acquire() as bg_conn:
            bg_conn.autocommit = True
            try:
                await queue.put(json.dumps({"status": "Searching documents…"}))

                # Persist user turn
                existing = await fetchone(
                    bg_conn,
                    "SELECT 1 AS x FROM chat_history WHERE chat_id = :chat_id FETCH FIRST 1 ROWS ONLY",
                    {"chat_id": chat_id},
                )
                title = None if existing else body.question[:_TITLE_MAX]
                await _persist_turn(
                    bg_conn,
                    user_id=user_id,
                    chat_id=chat_id,
                    role="user",
                    content=body.question,
                    chat_title=title,
                )

                # Stream tokens from the service generator
                full_answer = ""
                final_citations: list = []
                async for payload in service.query_stream(
                    conn=bg_conn,
                    user_query=body.question,
                    top_k=body.top_k,
                    user_id=user_id,
                    user_role=current_user.get("role", "user"),
                    chat_id=chat_id,
                    filenames=body.filenames or None,
                    newly_uploaded=body.newly_uploaded or None,
                ):
                    event = json.loads(payload)
                    if "token" in event:
                        full_answer += event["token"]
                        await queue.put(payload)
                    elif "error" in event:
                        await queue.put(payload)
                        return
                    elif event.get("done"):
                        final_citations = event.get("citations", [])

                # Persist assembled answer after stream ends
                await _persist_turn(
                    bg_conn,
                    user_id=user_id,
                    chat_id=chat_id,
                    role="assistant",
                    content=full_answer,
                    chat_title=None,
                )

                # Persist citations as a sibling tool row so cross-device
                # thread loads can re-display source bubbles under the answer.
                await _persist_citations(
                    bg_conn,
                    user_id=user_id,
                    chat_id=chat_id,
                    citations=final_citations,
                )

                await queue.put(json.dumps({"done": True, "chat_id": chat_id, "sources": final_citations}))

            except Exception as exc:
                await queue.put(json.dumps({"error": _friendly_error(exc)}))
            finally:
                await queue.put(None)

    _task = asyncio.ensure_future(_generate())
    _bg_tasks.add(_task)
    _task.add_done_callback(_bg_tasks.discard)

    async def event_generator():
        while True:
            payload = await queue.get()
            if payload is None:
                break
            yield f"data: {payload}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
