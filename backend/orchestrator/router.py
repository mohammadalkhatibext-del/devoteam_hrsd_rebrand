"""Orchestrator — single chat endpoint for the Home page.

POST /orchestrator/chat
  Classifies the user's message and either answers from the LLM directly or
  returns a redirect payload pointing the frontend at the dedicated agent
  (RAG or Scheduler). See orchestrator.service for the full routing model.

POST /orchestrator/chat/stream  (SSE)
  Same routing logic, streamed.

POST /orchestrator/extract
  Extract text from an uploaded PDF/DOCX so the frontend can attach it to the
  chat session. The orchestrator does NOT store the file — it just returns
  the extracted text, which the frontend echoes back on every chat turn.

Auth: JWT Bearer token required.
"""

from __future__ import annotations

import asyncio
import json
import re
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

import db.pool as _db_pool_module
from auth.dependencies import get_current_user
from db.pool import execute, fetchone, get_db
from orchestrator import service
from orchestrator.schemas import ChatRequest, ChatResponse, ExtractResponse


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


router = APIRouter(prefix="/orchestrator", tags=["Orchestrator"])

_bg_tasks: set[asyncio.Task] = set()

# Hard cap on raw upload size for in-chat attachments.
_MAX_UPLOAD_BYTES = 15 * 1024 * 1024  # 15 MB
_ALLOWED_MIME = {
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


class UploadEventRequest(BaseModel):
    chat_id: str
    filename: str
    document_id: str | None = None


@router.post(
    "/chat",
    response_model=ChatResponse,
    summary="Unified chat — answers in-chat or returns a redirect for RAG/Scheduler",
)
async def chat(
    body: ChatRequest,
    current_user: dict = Depends(get_current_user),
    conn = Depends(get_db),
) -> ChatResponse:
    chat_id = body.chat_id or str(uuid.uuid4())
    user_id = str(current_user["user_id"])
    user_role = str(current_user.get("role") or "user")

    result = await service.orchestrate(
        conn,
        user_id=user_id,
        user_role=user_role,
        chat_id=chat_id,
        message=body.message,
        history=body.history,
        attachments=body.attachments,
    )
    return ChatResponse(**result)


@router.post(
    "/chat/stream",
    summary="Unified chat (SSE) — token stream + redirect_to in the done event",
)
async def chat_stream(
    body: ChatRequest,
    current_user: dict = Depends(get_current_user),
):
    chat_id = body.chat_id or str(uuid.uuid4())
    user_id = str(current_user["user_id"])
    user_role = str(current_user.get("role") or "user")

    queue: asyncio.Queue = asyncio.Queue()

    async def _generate() -> None:
        async with _db_pool_module.db_pool.acquire() as bg_conn:
            bg_conn.autocommit = True
            try:
                async for payload in service.orchestrate_stream(
                    bg_conn,
                    user_id=user_id,
                    user_role=user_role,
                    chat_id=chat_id,
                    message=body.message,
                    history=body.history,
                    attachments=body.attachments,
                ):
                    await queue.put(payload)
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


@router.post(
    "/upload-event",
    status_code=204,
    summary="Record a document upload as a chat file card",
    description=(
        "Persists the uploaded filename as a file_card row in the chat thread so "
        "it survives page refresh and cross-device loads. The document_id is the "
        "OCI-backed storage path returned by the upload endpoint."
    ),
)
async def record_upload_event(
    body: UploadEventRequest,
    current_user: dict = Depends(get_current_user),
    conn = Depends(get_db),
) -> None:
    if not body.chat_id or not body.filename:
        raise HTTPException(status_code=422, detail="chat_id and filename are required.")

    seq_row = await fetchone(
        conn,
        "SELECT COALESCE(MAX(sequence_number), 0) + 1 AS next_seq FROM chat_history WHERE chat_id = :chat_id",
        {"chat_id": body.chat_id},
    )
    next_seq = int(seq_row["next_seq"]) if seq_row else 1

    # File-card rows must NEVER seed chat_title. The frontend fires the upload
    # event BEFORE the user's prompt is streamed, so seeding the title here
    # locked every chat with an attachment to the filename — the subsequent
    # user-message insert sees an existing row and skips its own title write,
    # and the async title-generation pass treats the filename as a "curated"
    # title and refuses to replace it.
    chat_title = None

    payload = {"type": "file_card", "filename": body.filename}
    if body.document_id:
        payload["document_id"] = body.document_id

    await execute(
        conn,
        """
        INSERT INTO chat_history
            (message_id, chat_id, user_id, agent_type, agent_id,
             sequence_number, role, content, action_type, chat_title,
             trainer_processed, is_deleted, created_at)
        VALUES
            (:message_id, :chat_id, :user_id, 'general', NULL,
             :sequence_number, 'tool', :content, 'file_card', :chat_title,
             0, 0, SYSTIMESTAMP)
        """,
        {
            "message_id": str(uuid.uuid4()),
            "chat_id": body.chat_id,
            "user_id": str(current_user["user_id"]),
            "sequence_number": next_seq,
            "content": json.dumps(payload, ensure_ascii=False),
            "chat_title": chat_title,
        },
    )


@router.post(
    "/extract",
    response_model=ExtractResponse,
    summary="Extract text from a PDF/DOCX so it can be attached to the current chat",
    description=(
        "Uploads a single PDF or DOCX and returns the extracted plain text. "
        "Nothing is persisted server-side — the frontend stores the returned "
        "text and sends it back as an `attachments` entry on every chat turn."
    ),
)
async def extract_attachment(
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),  # noqa: ARG001 — auth only
) -> ExtractResponse:
    # Lazy import to avoid pulling fitz/pypdf into the cold-start path.
    from chunker.extract import extract_for_agent

    if file.content_type not in _ALLOWED_MIME:
        raise HTTPException(
            status_code=415,
            detail=f"Unsupported file type: {file.content_type}. Use PDF or DOCX.",
        )

    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Empty file.")
    if len(raw) > _MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"File too large. Max {_MAX_UPLOAD_BYTES // (1024 * 1024)} MB.",
        )

    try:
        pages = extract_for_agent(raw, file.content_type)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    text = "\n\n".join(p["text"] for p in pages if p.get("text"))
    text = text.strip()
    if not text:
        raise HTTPException(
            status_code=422,
            detail="Could not extract any text from this file (it may be scanned/image-only).",
        )

    return ExtractResponse(
        filename=file.filename or "document",
        text=text,
        char_count=len(text),
    )
