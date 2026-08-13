"""api.py
--------
REST API for the Task Manager agent (chat + conversations only).

Direct task CRUD lives in backend/routers/tasks.py at /tasks.

Endpoints (prefix: /tasks-manager)
──────────────────────────────────
Agent (natural language)
  POST /tasks-manager/api/chat                        – send a message, get a reply
  POST /tasks-manager/api/chat/stream                 – streaming variant (SSE)
  POST /tasks-manager/api/clear-memory                – wipe active memory

Conversations
  GET    /tasks-manager/api/conversations             – list archived conversations
  GET    /tasks-manager/api/conversations/active      – get the active conversation
  POST   /tasks-manager/api/conversations/archive     – archive current conv, start fresh
  GET    /tasks-manager/api/conversations/{id}        – get messages of a conv
  POST   /tasks-manager/api/conversations/{id}/resume – resume an archived conv
  DELETE /tasks-manager/api/conversations/{id}        – delete an archived conv
"""

import json
import os
import datetime
import uuid
from typing import List, Optional

import uvicorn
from fastapi import FastAPI, APIRouter, HTTPException, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from typing import Any as _OracleConn  # asyncpg replaced by oracledb

_AGENT_DIR = os.path.dirname(os.path.abspath(__file__))

from tasks_manager.service import (  # noqa: E402
    run_agent,
    list_conversations,
    get_conversation_messages,
    get_active_conversation,
    delete_conversation,
)
from auth.dependencies import get_current_user  # noqa: E402
from db.pool import get_db  # noqa: E402


# ── App & router ──────────────────────────────────────────────────────────────
app = FastAPI(
    title="Task Agent API",
    description=(
        "Natural-language task management assistant powered by Cohere.\n\n"
        "Send a message, receive a reply. "
        "Write operations ask for confirmation — send yes or no as the next message."
    ),
    version="1.0.0",
    docs_url="/taskagent/apidocs",
    redoc_url="/taskagent/redoc",
    openapi_url="/taskagent/apispec.json",
)

router = APIRouter(prefix="/tasks-manager")


# ── Request / Response models ─────────────────────────────────────────────────
class ChatRequest(BaseModel):
    message: str
    chat_id: Optional[str] = None   # omit to start a new conversation


# ── Helpers ───────────────────────────────────────────────────────────────────
def _ok(data):
    return {"status": "success", "data": data}


def _err(msg: str, code: int = 400):
    raise HTTPException(status_code=code, detail=str(msg))


def _friendly_error(exc: Exception) -> str:
    """Convert a raw SDK / HTTP exception into a short, user-facing message."""
    raw = str(exc)
    # Cohere rate-limit (429 Trial key exhausted)
    if '429' in raw or 'Trial key' in raw or 'rate limit' in raw.lower():
        return (
            "The AI service is temporarily unavailable due to a rate limit on the API key. "
            "Please wait a moment and try again."
        )
    # Generic HTTP error — strip noisy headers, keep only the status + message
    if 'status_code' in raw and 'headers' in raw:
        try:
            import re
            match = re.search(r"'message':\s*'([^']+)'", raw)
            if match:
                return match.group(1)
        except Exception:
            pass
        return "The AI service returned an unexpected error. Please try again."
    return raw


# ── /api/chat ─────────────────────────────────────────────────────────────────
@router.post("/api/chat", tags=["Agent Chat"], summary="Chat with the scheduling agent")
async def chat(
    body: ChatRequest,
    current_user: dict = Depends(get_current_user),
    conn = Depends(get_db),
):
    """
    Send any natural-language request. The agent will read/write your Outlook calendar as needed.

    Write operations (create, update, delete) return a confirmation prompt. Send a follow-up
    POST with `{"message": "yes"}` (and the same `chat_id`) to confirm or `{"message": "no"}` to cancel.
    """
    message = body.message.strip()
    if not message:
        _err("message field is required")
    user_id = current_user["user_id"]
    chat_id = body.chat_id or str(uuid.uuid4())
    try:
        reply = await run_agent(conn, user_id, chat_id, message)
        return _ok({"reply": reply, "chat_id": chat_id})
    except Exception as e:
        _err(_friendly_error(e), 500)


# ── /api/chat/stream ─────────────────────────────────────────────────────────
@router.post("/api/chat/stream", tags=["Agent Chat"], summary="Chat with the scheduling agent (streaming)")
async def chat_stream(
    body: ChatRequest,
    current_user: dict = Depends(get_current_user),
    conn = Depends(get_db),
):
    """
    Same as POST /api/chat but streams the reply as Server-Sent Events.
    Events: {status}, {token}, {done, chat_id}, {error}.
    """
    message = body.message.strip()
    if not message:
        _err("message field is required")
    user_id = current_user["user_id"]
    chat_id = body.chat_id or str(uuid.uuid4())

    async def event_generator():
        try:
            yield f"data: {json.dumps({'status': 'Processing request…'})}\n\n"
            reply = await run_agent(conn, user_id, chat_id, message)
            # LangGraph has no token-level stream API — emit the full reply as one token,
            # matching how orchestrator/service.py handles scheduler routing.
            yield f"data: {json.dumps({'token': reply})}\n\n"
            yield f"data: {json.dumps({'done': True, 'chat_id': chat_id})}\n\n"
        except Exception as exc:
            yield f"data: {json.dumps({'error': _friendly_error(exc)})}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


# ── /api/clear-memory ─────────────────────────────────────────────────────────
@router.post("/api/clear-memory", tags=["Agent Chat"], summary="Clear conversation memory")
async def clear_memory(
    chat_id: str,
    current_user: dict = Depends(get_current_user),
    conn = Depends(get_db),
):
    """Soft-deletes all messages in the given chat so the next message starts fresh."""
    user_id = current_user["user_id"]
    deleted = await delete_conversation(conn, user_id, chat_id)
    return _ok({"message": "Conversation cleared.", "deleted": deleted})


# ── /api/conversations ────────────────────────────────────────────────────────
@router.get("/api/conversations", tags=["Conversations"], summary="List archived conversations")
async def conversations_list(
    current_user: dict = Depends(get_current_user),
    conn = Depends(get_db),
):
    """
    Returns lightweight metadata (id, title, timestamps, messageCount) for every
    scheduler conversation for the authenticated user, sorted newest-first.
    """
    return _ok(await list_conversations(conn, current_user["user_id"]))


# ── /api/conversations/active ─────────────────────────────────────────────────
@router.get("/api/conversations/active", tags=["Conversations"], summary="Get active conversation")
async def conversations_active(
    chat_id: str,
    current_user: dict = Depends(get_current_user),
    conn = Depends(get_db),
):
    """
    Returns the normalized message list for the given chat_id.
    Tool messages are filtered; only user and assistant turns returned.
    """
    return _ok(await get_active_conversation(conn, current_user["user_id"], chat_id))


# ── /api/conversations/archive ────────────────────────────────────────────────
@router.post("/api/conversations/archive", tags=["Conversations"], summary="Archive current conversation")
async def conversations_archive():
    """
    Conversations are persisted to DB automatically — no explicit archive step needed.
    This endpoint is a no-op kept for API compatibility.
    """
    return _ok({"archived": None, "message": "Conversations are stored automatically in the database."})


# ── /api/conversations/{conv_id} ──────────────────────────────────────────────
@router.get("/api/conversations/{conv_id}", tags=["Conversations"], summary="Get conversation messages")
async def conversations_get(
    conv_id: str,
    current_user: dict = Depends(get_current_user),
    conn = Depends(get_db),
):
    """Get messages (user + assistant only) of a specific conversation."""
    msgs = await get_conversation_messages(conn, current_user["user_id"], conv_id)
    if msgs is None:
        _err(f"Conversation '{conv_id}' not found.", 404)
    return _ok({"messages": msgs})


# ── /api/conversations/{conv_id}/resume ───────────────────────────────────────
@router.post("/api/conversations/{conv_id}/resume", tags=["Conversations"], summary="Resume a past conversation")
async def conversations_resume(
    conv_id: str,
    current_user: dict = Depends(get_current_user),
    conn = Depends(get_db),
):
    """
    Returns the messages for the requested conversation so the frontend can
    display them and continue chatting using the same chat_id.
    """
    msgs = await get_conversation_messages(conn, current_user["user_id"], conv_id)
    if msgs is None:
        _err(f"Conversation '{conv_id}' not found.", 404)
    return _ok({"messages": msgs, "chat_id": conv_id})


# ── DELETE /api/conversations/{conv_id} ───────────────────────────────────────
@router.delete("/api/conversations/{conv_id}", tags=["Conversations"], summary="Delete a conversation")
async def conversations_delete(
    conv_id: str,
    current_user: dict = Depends(get_current_user),
    conn = Depends(get_db),
):
    """Soft-deletes all messages in a conversation (is_deleted = true)."""
    deleted = await delete_conversation(conn, current_user["user_id"], conv_id)
    return _ok({"deleted": deleted, "id": conv_id})


# NOTE: The legacy /tasks-manager/api/tasks GET and the /tasks-manager/tasks
# direct CRUD endpoints were removed during the merge into develop_v6. The
# frontend uses /tasks (backend/routers/tasks.py) for direct CRUD and only
# hits /tasks-manager/api/{chat,chat/stream,conversations} here for the agent.
# The LLM agent itself still calls calendar_service.{list,create,update,delete}_task
# in tasks_manager/cohere_service_scheduler.py — those go directly against
# the same `tasks` table without going through HTTP.


# ── Register router & entry point ─────────────────────────────────────────────
app.include_router(router)

if __name__ == "__main__":
    print("\n" + "=" * 60)
    print("  Task Agent API")
    print("  Swagger UI  →  http://0.0.0.0:5001/taskagent/apidocs")
    print("=" * 60 + "\n")
    uvicorn.run("api:app", host="0.0.0.0", port=5001, reload=True)
