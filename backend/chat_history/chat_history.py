"""Per-user chat history endpoints.

The chat_history table is already populated by my_agents and — once
orchestrator writes land — by the AI Assistant. Every query here is
scoped by :user_id from the JWT so one user cannot see another's
threads even if they guess a chat_id.

Exposes:
  GET /chat-history/threads
      Summary list of threads (one row per chat_id) for the caller.
  GET /chat-history/threads/{chat_id}
      Ordered messages for one thread, or 404 if chat_id does not
      belong to the caller.
  PATCH /chat-history/threads/{chat_id}
      Rename a thread. Renames used to live only in the browser's
      localStorage, so they were lost on any other device.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from auth.dependencies import get_current_user
from db.pool import execute, fetchall, fetchone, get_db

router = APIRouter(prefix="/chat-history", tags=["Chat History"])


# ── Response models ───────────────────────────────────────────────────────────

class ThreadSummary(BaseModel):
    chat_id: str
    agent_type: str            # 'general' | 'rag' | 'scheduler' | 'agent'
    agent_id: str | None
    title: str | None
    last_message_at: str
    message_count: int


class ThreadMessage(BaseModel):
    message_id: str
    role: str                  # 'user' | 'assistant' | 'system' | 'tool'
    content: str
    created_at: str
    sequence_number: int
    # Free-form per-message tag set by the writing agent.
    # Orchestrator uses this to mark redirects as 'redirect:rag' or
    # 'redirect:scheduler' so the frontend can re-render the CTA button
    # when an old thread is reopened.
    action_type: str | None = None


class RenameThreadRequest(BaseModel):
    title: str


class ThreadDetail(BaseModel):
    chat_id: str
    agent_type: str
    agent_id: str | None
    title: str | None
    messages: list[ThreadMessage]


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get(
    "/threads",
    response_model=list[ThreadSummary],
    summary="List the caller's chat threads",
)
async def list_threads(
    current_user: dict = Depends(get_current_user),
    conn: Any = Depends(get_db),
) -> list[ThreadSummary]:
    user_id = str(current_user["user_id"])

    rows = await fetchall(
        conn,
        """
        SELECT
            chat_id,
            MIN(agent_type)      AS agent_type,
            MIN(agent_id)       AS agent_id,
            MAX(chat_title)      AS title,
            MAX(created_at)      AS last_message_at,
            COUNT(*)             AS message_count
        FROM chat_history
        WHERE user_id    = :user_id
          AND is_deleted = 0
        GROUP BY chat_id
        ORDER BY MAX(created_at) DESC
        """,
        {"user_id": user_id},
    )

    return [
        ThreadSummary(
            chat_id=str(row["chat_id"]),
            agent_type=str(row["agent_type"] or "general"),
            agent_id=str(row["agent_id"]) if row.get("agent_id") else None,
            title=row.get("title"),
            last_message_at=row["last_message_at"].isoformat() if row.get("last_message_at") else "",
            message_count=int(row.get("message_count") or 0),
        )
        for row in rows
    ]


@router.get(
    "/threads/{chat_id}",
    response_model=ThreadDetail,
    summary="Get the messages of one thread",
)
async def get_thread(
    chat_id: str,
    current_user: dict = Depends(get_current_user),
    conn: Any = Depends(get_db),
) -> ThreadDetail:
    user_id = str(current_user["user_id"])

    # Verify the thread exists and belongs to this user before returning rows.
    header = await fetchone(
        conn,
        """
        SELECT
            chat_id,
            MIN(agent_type) AS agent_type,
            MIN(agent_id)  AS agent_id,
            MAX(chat_title) AS title
        FROM chat_history
        WHERE chat_id    = :chat_id
          AND user_id    = :user_id
          AND is_deleted = 0
        GROUP BY chat_id
        """,
        {"chat_id": chat_id, "user_id": user_id},
    )
    if not header:
        raise HTTPException(status_code=404, detail="Thread not found")

    # Tool rows carry the RAG file_card (uploaded document chips below the
    # user prompt) and the citation payload that the FE attaches as sources
    # to the assistant message. Stripping them here was making cross-device
    # chats lose both — the chip and the citations would disappear when
    # hydrating from the backend (e.g. in an incognito window or on a
    # second device with no localStorage cache). Keep tool rows; the FE's
    # hydrateBackendMessages already knows which JSON shapes it handles
    # (file_card / citations) and ignores the rest.
    rows = await fetchall(
        conn,
        """
        SELECT message_id, role, content, created_at, sequence_number, action_type
        FROM chat_history
        WHERE chat_id    = :chat_id
          AND user_id    = :user_id
          AND is_deleted = 0
          AND role != 'system'
        ORDER BY sequence_number ASC
        """,
        {"chat_id": chat_id, "user_id": user_id},
    )

    return ThreadDetail(
        chat_id=str(header["chat_id"]),
        agent_type=str(header["agent_type"] or "general"),
        agent_id=str(header["agent_id"]) if header.get("agent_id") else None,
        title=header.get("title"),
        messages=[
            ThreadMessage(
                message_id=str(row["message_id"]),
                role=str(row["role"]),
                content=str(row["content"] or ""),
                created_at=row["created_at"].isoformat() if row.get("created_at") else "",
                sequence_number=int(row["sequence_number"] or 0),
                action_type=(str(row["action_type"]) if row.get("action_type") else None),
            )
            for row in rows
        ],
    )


@router.delete(
    "/threads/{chat_id}",
    status_code=204,
    summary="Hard-delete a chat thread",
)
async def delete_thread(
    chat_id: str,
    current_user: dict = Depends(get_current_user),
    conn: Any = Depends(get_db),
) -> None:
    """Permanently remove every chat_history row for this thread.

    Filtered by user_id so a caller cannot delete another user's thread by
    guessing a chat_id. Returns 404 if the thread doesn't exist for them.
    """
    user_id = str(current_user["user_id"])

    affected = await execute(
        conn,
        """
        DELETE FROM chat_history
        WHERE chat_id = :chat_id
          AND user_id = :user_id
        """,
        {"chat_id": chat_id, "user_id": user_id},
    )
    if not affected:
        raise HTTPException(status_code=404, detail="Thread not found")
    return None


# Matches MAX(chat_title) in list_threads and the chat_title column width.
_TITLE_MAX = 500


@router.patch(
    "/threads/{chat_id}",
    response_model=ThreadSummary,
    summary="Rename a chat thread",
)
async def rename_thread(
    chat_id: str,
    body: RenameThreadRequest,
    current_user: dict = Depends(get_current_user),
    conn: Any = Depends(get_db),
) -> ThreadSummary:
    """Persist a new title for every row of this thread.

    list_threads reads the title as MAX(chat_title) across the thread's rows, so
    the update has to cover all of them — setting only one row would leave the
    old title winning whenever it sorted higher.

    Filtered by user_id so a caller cannot rename another user's thread by
    guessing a chat_id.
    """
    user_id = str(current_user["user_id"])

    title = (body.title or "").strip()
    if not title:
        raise HTTPException(status_code=422, detail="Title cannot be empty")
    title = title[:_TITLE_MAX]

    affected = await execute(
        conn,
        """
        UPDATE chat_history
        SET chat_title = :title
        WHERE chat_id = :chat_id
          AND user_id = :user_id
          AND is_deleted = 0
        """,
        {"title": title, "chat_id": chat_id, "user_id": user_id},
    )
    if not affected:
        raise HTTPException(status_code=404, detail="Thread not found")

    row = await fetchone(
        conn,
        """
        SELECT
            chat_id,
            MIN(agent_type)  AS agent_type,
            MIN(agent_id)    AS agent_id,
            MAX(chat_title)  AS title,
            MAX(created_at)  AS last_message_at,
            COUNT(*)         AS message_count
        FROM chat_history
        WHERE chat_id    = :chat_id
          AND user_id    = :user_id
          AND is_deleted = 0
        GROUP BY chat_id
        """,
        {"chat_id": chat_id, "user_id": user_id},
    )
    if not row:
        raise HTTPException(status_code=404, detail="Thread not found")

    return ThreadSummary(
        chat_id=str(row["chat_id"]),
        agent_type=str(row["agent_type"] or "general"),
        agent_id=str(row["agent_id"]) if row.get("agent_id") else None,
        title=row.get("title"),
        last_message_at=row["last_message_at"].isoformat() if row.get("last_message_at") else "",
        message_count=int(row.get("message_count") or 0),
    )
