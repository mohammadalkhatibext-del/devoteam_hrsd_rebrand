"""FastAPI route definitions for the My Agents module.

Wire this router into the main app as:

    from my_agents.router import router
    app.include_router(router)

All routes are prefixed with /my-agents and tagged "My Agents".
URL path parameter is named agent_id throughout.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel

from auth.dependencies import get_current_user
import db.pool as _db_pool_module
from db.pool import execute, fetchone, get_db
from my_agents import schemas, service
from my_agents.trainer.worker import run_trainer_for_chat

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
    return raw

router = APIRouter(
    prefix="/my-agents",
    tags=["My Agents"],
)

# Keep strong references to background tasks so the GC cannot cancel them
# before generation completes (asyncio drops tasks with no references).
_bg_tasks: set[asyncio.Task] = set()

# ─── Accepted MIME types for document upload ──────────────────────────────────

_ALLOWED_MIME_TYPES = {
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/msword",
}


# ─── Helper ───────────────────────────────────────────────────────────────────


async def _get_agent_or_404(
    conn,
    agent_id: str,
    user_id: str,
) -> dict:
    """Fetch an agent and raise 404 if it does not exist or belong to the user."""
    agent = await service.get_agent(conn, agent_id=agent_id, user_id=user_id)
    if agent is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent {agent_id!r} not found",
        )
    return agent


# ─── Create Agent ─────────────────────────────────────────────────────────────


@router.post(
    "/",
    response_model=schemas.CreateAgentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create an Agent",
    description=(
        "Create a new custom AI agent. Provide a display name, an optional description, "
        "and the static system prompt that defines the agent's persona and core behavior. "
        "The Trainer may later propose additions to the agent's learned behavior, but the "
        "system_prompt itself is never auto-modified."
    ),
    responses={
        201: {"description": "Agent created successfully"},
        422: {"description": "Request validation error"},
    },
)
async def create_agent(
    body: schemas.CreateAgentRequest,
    current_user: dict = Depends(get_current_user),
    conn = Depends(get_db),
) -> schemas.CreateAgentResponse:
    """Handle POST /my-agents/ — create a new agent for the authenticated user."""
    result = await service.create_agent(
        conn,
        user_id=current_user["user_id"],
        name=body.name,
        description=body.description,
        system_prompt=body.system_prompt,
    )
    return schemas.CreateAgentResponse(**result)


# ─── List Agents ──────────────────────────────────────────────────────────────


@router.get(
    "/",
    response_model=list[schemas.AgentListItem],
    summary="List My Agents",
    description=(
        "Return all active agents owned by the authenticated user. "
        "The has_pending_proposal field signals when the Trainer has staged a "
        "behavior update — the frontend should show the confirmation UI in that case."
    ),
    responses={
        200: {"description": "List of agents"},
    },
)
async def list_agents(
    current_user: dict = Depends(get_current_user),
    conn = Depends(get_db),
) -> list[schemas.AgentListItem]:
    """Handle GET /my-agents/ — list all active agents for the current user."""
    rows = await service.list_agents(conn, user_id=current_user["user_id"])
    return [schemas.AgentListItem(**r) for r in rows]


# ─── Get Single Agent ─────────────────────────────────────────────────────────


@router.get(
    "/{agent_id}",
    response_model=schemas.AgentDetail,
    summary="Get Agent",
    description=(
        "Return the full detail of a single agent. "
        "When pending_behavior is populated the frontend should render the "
        "Trainer confirmation UI, allowing the user to approve or reject the proposal."
    ),
    responses={
        200: {"description": "Agent detail"},
        404: {"description": "Agent not found or does not belong to the current user"},
    },
)
async def get_agent(
    agent_id: str,
    current_user: dict = Depends(get_current_user),
    conn = Depends(get_db),
) -> schemas.AgentDetail:
    """Handle GET /my-agents/{agent_id} — return full agent detail."""
    agent = await _get_agent_or_404(conn, agent_id, current_user["user_id"])
    return schemas.AgentDetail(**agent)


# ─── Delete Agent ─────────────────────────────────────────────────────────────


@router.delete(
    "/{agent_id}",
    response_model=schemas.DeleteAgentResponse,
    summary="Delete an Agent",
    description=(
        "Hard-delete an agent and every artefact tied to it. The agent row is "
        "permanently removed from custom_agents, all chat_history rows for this "
        "agent are deleted, and every document in the agent's knowledge base is "
        "purged from the vector store and OCI Object Storage."
    ),
    responses={
        200: {"description": "Agent deleted"},
        404: {"description": "Agent not found or does not belong to the current user"},
    },
)
async def delete_agent(
    agent_id: str,
    current_user: dict = Depends(get_current_user),
    conn = Depends(get_db),
) -> schemas.DeleteAgentResponse:
    """Handle DELETE /my-agents/{agent_id} — hard-delete the agent and its chats."""
    updated = await service.hard_delete_agent(
        conn, agent_id=agent_id, user_id=current_user["user_id"]
    )
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent {agent_id!r} not found",
        )
    return schemas.DeleteAgentResponse(status="deleted", agent_id=agent_id)


# ─── Update Agent ────────────────────────────────────────────────────────────


@router.patch(
    "/{agent_id}",
    response_model=schemas.AgentDetail,
    summary="Update Agent Metadata",
    description="Update the agent's name, description, and/or system prompt. All fields are optional.",
    responses={
        200: {"description": "Agent updated"},
        404: {"description": "Agent not found"},
    },
)
async def update_agent(
    agent_id: str,
    body: schemas.UpdateAgentRequest,
    current_user: dict = Depends(get_current_user),
    conn = Depends(get_db),
) -> schemas.AgentDetail:
    """Handle PATCH /my-agents/{agent_id} — update agent metadata."""
    updated = await service.update_agent(
        conn,
        agent_id=agent_id,
        user_id=current_user["user_id"],
        name=body.name,
        description=body.description,
        system_prompt=body.system_prompt,
        learned_behavior=body.learned_behavior,
    )
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent {agent_id!r} not found",
        )
    return schemas.AgentDetail(**await _get_agent_or_404(conn, agent_id, current_user["user_id"]))


# ─── Chat (SSE streaming) ─────────────────────────────────────────────────────


@router.post(
    "/{agent_id}/chat",
    summary="Chat with an Agent (streaming)",
    description=(
        "Send a message to an agent and receive the response as a Server-Sent Events (SSE) stream. "
        "\n\n"
        "Each event is a JSON object on a `data:` line:\n"
        "- Token events: `data: {\"token\": \"...\"}`\n"
        "- Done event: `data: {\"done\": true, \"chat_id\": \"...\", \"message_id\": \"...\"}`\n"
        "- Error event: `data: {\"error\": \"...\"}`\n\n"
        "Pass `chat_id: null` (or omit it) to start a new conversation. "
        "The resolved `chat_id` is returned in the final done event.\n\n"
        "**Swagger note:** Try It Out will display the raw SSE stream in the response body — "
        "this is expected behavior for a streaming endpoint."
    ),
    responses={
        200: {"description": "SSE stream"},
        404: {"description": "Agent not found"},
        502: {"description": "Upstream AI service error"},
    },
)
async def chat_with_agent(
    agent_id: str,
    body: schemas.ChatRequest,
    current_user: dict = Depends(get_current_user),
    conn = Depends(get_db),
) -> StreamingResponse:
    """Handle POST /my-agents/{agent_id}/chat — stream a Cohere response as SSE.

    Generation runs in a detached asyncio task with its own DB connection so that
    the assistant message is persisted to Oracle even if the SSE client disconnects
    mid-stream.  The SSE generator reads payloads from a shared queue; when the
    client leaves, the generator stops consuming but the background task continues
    until Cohere finishes and the message is written.
    """
    agent = await _get_agent_or_404(conn, agent_id, current_user["user_id"])

    is_new_chat = body.chat_id is None
    chat_id: str = body.chat_id or str(uuid.uuid4())

    queue: asyncio.Queue = asyncio.Queue()

    async def _generate() -> None:
        """Runs with its own pool connection — completes even if the SSE client disconnects."""
        async with _db_pool_module.db_pool.acquire() as bg_conn:
            bg_conn.autocommit = True
            try:
                async for payload in service.stream_chat_response(
                    bg_conn,
                    agent=agent,
                    chat_id=chat_id,
                    user_id=current_user["user_id"],
                    message=body.message,
                    is_new_chat=is_new_chat,
                ):
                    await queue.put(payload)
            except Exception as exc:
                logger.error("Chat stream error for agent %s: %s", agent_id, exc)
                await queue.put(json.dumps({"error": _friendly_error(exc)}))
            finally:
                await queue.put(None)  # sentinel — signals event_generator to stop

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


# ─── Upload Document ──────────────────────────────────────────────────────────


@router.post(
    "/{agent_id}/documents",
    response_model=schemas.DocumentUploadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a Document to an Agent",
    description=(
        "Upload a PDF or DOCX file to expand the agent's private knowledge base. "
        "The file is extracted, chunked, embedded via Cohere, and indexed into the "
        "agent's vector store. Only PDF and DOCX files are accepted."
    ),
    responses={
        201: {"description": "Document ingested successfully"},
        400: {"description": "Unsupported file type or no extractable text"},
        404: {"description": "Agent not found"},
        502: {"description": "Cohere or vector store error"},
    },
)
async def upload_document(
    agent_id: str,
    file: UploadFile = File(..., description="PDF or DOCX file to ingest"),
    current_user: dict = Depends(get_current_user),
    conn = Depends(get_db),
) -> schemas.DocumentUploadResponse:
    """Handle POST /my-agents/{agent_id}/documents — ingest a document into the agent's KB."""
    await _get_agent_or_404(conn, agent_id, current_user["user_id"])

    mime_type = file.content_type or ""
    if mime_type not in _ALLOWED_MIME_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file type {mime_type!r}. Only PDF and DOCX are accepted.",
        )

    file_bytes = await file.read()
    original_filename = file.filename or "upload"

    try:
        result = await service.ingest_document(
            conn,
            agent_id=agent_id,
            user_id=current_user["user_id"],
            filename=original_filename,
            mime_type=mime_type,
            file_bytes=file_bytes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except RuntimeError as exc:
        logger.error("Document ingestion failed for agent %s: %s", agent_id, exc)
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))

    return schemas.DocumentUploadResponse(**result)


# ─── List Documents ───────────────────────────────────────────────────────────


@router.get(
    "/{agent_id}/documents",
    response_model=list[schemas.DocumentListItem],
    summary="List Agent Documents",
    description="Return all documents uploaded to an agent's knowledge base, with chunk counts.",
    responses={
        200: {"description": "List of documents"},
        404: {"description": "Agent not found"},
    },
)
async def list_documents(
    agent_id: str,
    current_user: dict = Depends(get_current_user),
    conn = Depends(get_db),
) -> list[schemas.DocumentListItem]:
    """Handle GET /my-agents/{agent_id}/documents — list all documents for the agent."""
    await _get_agent_or_404(conn, agent_id, current_user["user_id"])
    rows = await service.list_documents(conn, agent_id=agent_id)
    return [schemas.DocumentListItem(**r) for r in rows]


# ─── Delete Document ──────────────────────────────────────────────────────────


@router.delete(
    "/{agent_id}/documents",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a Document from an Agent",
    responses={
        204: {"description": "Document deleted"},
        404: {"description": "Agent or document not found"},
    },
)
async def delete_document(
    agent_id: str,
    storage_path: str,
    current_user: dict = Depends(get_current_user),
    conn = Depends(get_db),
):
    """Handle DELETE /my-agents/{agent_id}/documents?storage_path=... — remove a document."""
    await _get_agent_or_404(conn, agent_id, current_user["user_id"])
    deleted = await service.delete_document(
        conn,
        agent_id=agent_id,
        user_id=current_user["user_id"],
        storage_path=storage_path,
    )
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")


# ─── Upload-event notification (file cards for chat history) ─────────────────


class UploadEventRequest(BaseModel):
    chat_id: str
    filename: str
    document_id: str | None = None


@router.post(
    "/{agent_id}/upload-event",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Record a document upload as a chat file card",
    description=(
        "Persists the uploaded filename as a file_card row in the chat thread so "
        "it survives page refresh and cross-device loads. The document_id is the "
        "OCI-backed storage path returned by the upload endpoint."
    ),
)
async def record_upload_event(
    agent_id: str,
    body: UploadEventRequest,
    current_user: dict = Depends(get_current_user),
    conn = Depends(get_db),
) -> None:
    """Handle POST /my-agents/{agent_id}/upload-event."""
    await _get_agent_or_404(conn, agent_id, current_user["user_id"])

    if not body.chat_id or not body.filename:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="chat_id and filename are required.",
        )

    seq_row = await fetchone(
        conn,
        "SELECT COALESCE(MAX(sequence_number), 0) + 1 AS next_seq FROM chat_history WHERE chat_id = :chat_id",
        {"chat_id": body.chat_id},
    )
    next_seq = int(seq_row["next_seq"]) if seq_row else 1

    first_row = await fetchone(
        conn,
        "SELECT 1 AS x FROM chat_history WHERE chat_id = :chat_id AND role != 'system' FETCH FIRST 1 ROWS ONLY",
        {"chat_id": body.chat_id},
    )
    chat_title = None if first_row else body.filename[:80]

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
            (:message_id, :chat_id, :user_id, 'agent', :agent_id,
             :sequence_number, 'tool', :content, 'file_card', :chat_title,
             0, 0, SYSTIMESTAMP)
        """,
        {
            "message_id": str(uuid.uuid4()),
            "chat_id": body.chat_id,
            "user_id": str(current_user["user_id"]),
            "agent_id": agent_id,
            "sequence_number": next_seq,
            "content": json.dumps(payload, ensure_ascii=False),
            "chat_title": chat_title,
        },
    )


# ─── Document Serving (preview/download) ─────────────────────────────────────


def _decode_document_id(token: str) -> str:
    """Decode a document_id token back to storage_path (base64url)."""
    try:
        padded = token + "=" * (-len(token) % 4)
        return base64.urlsafe_b64decode(padded.encode()).decode()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid document_id.")


async def _fetch_file_bytes(storage_path: str) -> bytes:
    """Download a stored document by its full storage_path."""
    from chunker.ingest import oci_download

    if storage_path.startswith("oci://"):
        object_name = storage_path.split("/", 3)[-1]
    else:
        object_name = storage_path

    try:
        return await oci_download(object_name)
    except Exception as exc:
        logger.error("OCI download failed for %r: %s", storage_path, exc)
        raise HTTPException(status_code=502, detail=f"Failed to retrieve document: {exc}")


@router.get(
    "/{agent_id}/documents/serve",
    summary="Stream an agent document for inline preview or download",
    description=(
        "Stream a PDF or DOCX document so the frontend can display it in an iframe. "
        "document_id is the base64url-encoded storage_path returned by the upload endpoint."
    ),
)
async def serve_document(
    agent_id: str,
    document_id: str = Query(..., description="base64url-encoded storage_path"),
    download: int = Query(0, description="Set to 1 to force Content-Disposition: attachment"),
    current_user: dict = Depends(get_current_user),
    conn = Depends(get_db),
) -> Response:
    """Stream a document file for inline preview or download."""
    await _get_agent_or_404(conn, agent_id, current_user["user_id"])

    storage_path = _decode_document_id(document_id)
    user_id = str(current_user["user_id"])

    row = await fetchone(
        conn,
        """
        SELECT original_filename, mime_type, storage_path
        FROM knowledge_base_vectors
        WHERE storage_path = :storage_path
          AND agent_id = :agent_id
          AND scope = 'agent'
          AND uploaded_by = :user_id
        FETCH FIRST 1 ROWS ONLY
        """,
        {"storage_path": storage_path, "agent_id": agent_id, "user_id": user_id},
    )
    if not row:
        raise HTTPException(status_code=404, detail="Document not found or access denied.")

    filename = row["original_filename"]
    mime_type = row["mime_type"] or "application/octet-stream"
    file_bytes = await _fetch_file_bytes(storage_path)

    disposition = "attachment" if download else "inline"
    headers = {
        "Content-Disposition": f'{disposition}; filename="{filename}"',
        "Cache-Control": "private, max-age=3600",
    }
    return Response(content=file_bytes, media_type=mime_type, headers=headers)


@router.get(
    "/{agent_id}/documents/serve/html",
    summary="Convert DOCX to HTML for sandboxed preview",
    description="Server-side DOCX → HTML conversion using mammoth. Returns a complete HTML page.",
)
async def serve_document_html(
    agent_id: str,
    document_id: str = Query(..., description="base64url-encoded storage_path"),
    current_user: dict = Depends(get_current_user),
    conn = Depends(get_db),
) -> Response:
    """Convert a DOCX file to sanitised HTML and return it."""
    await _get_agent_or_404(conn, agent_id, current_user["user_id"])

    storage_path = _decode_document_id(document_id)
    user_id = str(current_user["user_id"])

    row = await fetchone(
        conn,
        """
        SELECT original_filename, mime_type, storage_path
        FROM knowledge_base_vectors
        WHERE storage_path = :storage_path
          AND agent_id = :agent_id
          AND scope = 'agent'
          AND uploaded_by = :user_id
          AND mime_type = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
        FETCH FIRST 1 ROWS ONLY
        """,
        {"storage_path": storage_path, "agent_id": agent_id, "user_id": user_id},
    )
    if not row:
        raise HTTPException(status_code=404, detail="Document not found or access denied.")

    file_bytes = await _fetch_file_bytes(storage_path)
    try:
        import io
        import mammoth

        result = mammoth.convert_to_html(io.BytesIO(file_bytes))
        html_body = result.value
    except ImportError:
        raise HTTPException(status_code=503, detail="mammoth library not installed on server.")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"DOCX conversion failed: {exc}")

    full_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
  /* Devoteam palette. These are literals rather than CSS variables because the
     preview is a standalone document served on its own, with none of the app's
     stylesheets: --color-ink #3c3c3a, --color-teal #d6334a,
     --color-sand-border #e2e1e1. The previous brand's green (#14573A and its
     tints) survived the rebrand here (BUG-C06). */
  body {{ font-family: Arial, sans-serif; max-width: 900px; margin: 40px auto; padding: 0 20px; color: #3c3c3a; line-height: 1.7; }}
  h1,h2,h3 {{ color: #d6334a; }}
  table {{ border-collapse: collapse; width: 100%; margin: 1em 0; }}
  th,td {{ border: 1px solid #e2e1e1; padding: 8px 12px; text-align: left; }}
  th {{ background: #fdf1f3; }}
  [contenteditable], input, textarea, select, button {{
    pointer-events: none !important;
    -webkit-user-modify: read-only !important;
    user-select: text;
  }}
  body {{ caret-color: transparent; }}
</style>
</head>
<body contenteditable="false" spellcheck="false">
{html_body}
</body>
</html>"""

    return Response(
        content=full_html,
        media_type="text/html; charset=utf-8",
        headers={"Cache-Control": "private, max-age=3600"},
    )


# ─── Rate a Chat ──────────────────────────────────────────────────────────────


@router.post(
    "/{agent_id}/chats/{chat_id}/rate",
    summary="Rate a Conversation (SSE)",
    description=(
        "Rate the last assistant message in a completed conversation and stream the "
        "trainer's progress as Server-Sent Events. Saves the rating, then runs the "
        "trainer (which may take 5–60s for the Cohere call) and yields a final event "
        "with the resulting pending_behavior (or null when nothing new was learned).\n\n"
        "Event shapes:\n"
        "- `data: {\"status\": \"rated\" | \"training\"}`\n"
        "- `data: {\"done\": true, \"pending_behavior\": \"...\" | null}`\n"
        "- `data: {\"error\": \"...\"}`\n\n"
        "Using SSE instead of polling means the client gets the trainer result the "
        "instant it's ready, and the long-lived connection rides the standard "
        "5-minute SSE proxy timeout."
    ),
    responses={
        200: {"description": "SSE stream"},
        400: {"description": "Invalid rating value"},
        404: {"description": "Chat or agent not found"},
    },
)
async def rate_chat(
    agent_id: str,
    chat_id: str,
    body: schemas.RateRequest,
    current_user: dict = Depends(get_current_user),
    conn = Depends(get_db),
) -> StreamingResponse:
    """Handle POST /my-agents/{agent_id}/chats/{chat_id}/rate — SSE stream of trainer result."""
    if body.rating not in ("positive", "negative"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="rating must be 'positive' or 'negative'",
        )

    updated = await service.rate_chat(
        conn,
        agent_id=agent_id,
        chat_id=chat_id,
        user_id=current_user["user_id"],
        rating=body.rating,
        feedback=body.feedback,
    )
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Chat not found or does not belong to this agent and user",
        )

    user_id = current_user["user_id"]
    queue: asyncio.Queue = asyncio.Queue()

    async def _run_trainer_and_publish() -> None:
        """Runs the trainer on a dedicated pool conn and publishes status events.

        Runs as a detached task so the queue can drain through the SSE generator
        as events are produced — no connection-holding while Cohere generates.
        """
        logger.info("rate_chat: trainer task starting for chat=%s agent=%s", chat_id, agent_id)
        async with _db_pool_module.db_pool.acquire() as bg_conn:
            bg_conn.autocommit = True
            try:
                await queue.put(json.dumps({"status": "training"}))
                logger.info("rate_chat: invoking run_trainer_for_chat (chat=%s)", chat_id)
                await run_trainer_for_chat(bg_conn, chat_id, agent_id)
                logger.info("rate_chat: trainer returned, fetching pending_behavior (chat=%s)", chat_id)
                agent = await service.get_agent(
                    bg_conn, agent_id=agent_id, user_id=user_id
                )
                pending = agent.get("pending_behavior") if agent else None
                logger.info(
                    "rate_chat: emitting done event (chat=%s, has_pending=%s)",
                    chat_id, bool(pending),
                )
                await queue.put(json.dumps({"done": True, "pending_behavior": pending}))
            except Exception as exc:
                logger.error("rate_chat trainer failed for chat %s: %s", chat_id, exc)
                await queue.put(json.dumps({"error": _friendly_error(exc)}))
            finally:
                await queue.put(None)  # sentinel — signals event_generator to stop
                logger.info("rate_chat: trainer task done (chat=%s)", chat_id)

    _task = asyncio.ensure_future(_run_trainer_and_publish())
    _bg_tasks.add(_task)
    _task.add_done_callback(_bg_tasks.discard)

    async def event_generator():
        # Acknowledge the rating immediately so the client knows the rating
        # landed — this also triggers headers being sent so the SSE stream
        # opens before the (possibly slow) trainer finishes.
        yield f"data: {json.dumps({'status': 'rated', 'chat_id': chat_id, 'rating': body.rating})}\n\n"
        while True:
            payload = await queue.get()
            if payload is None:
                break
            yield f"data: {payload}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ─── Confirm Behavior Update ──────────────────────────────────────────────────


@router.post(
    "/{agent_id}/behavior/confirm",
    response_model=schemas.BehaviorResponse,
    summary="Confirm Trainer Behavior Proposal",
    description=(
        "Accept the Trainer's pending behavior proposal. "
        "The pending_behavior is promoted to learned_behavior, "
        "and the previous learned_behavior is archived to behavior_history."
    ),
    responses={
        200: {"description": "Behavior update confirmed"},
        400: {"description": "No pending proposal exists for this agent"},
        404: {"description": "Agent not found"},
    },
)
async def confirm_behavior(
    agent_id: str,
    body: schemas.ConfirmBehaviorRequest = schemas.ConfirmBehaviorRequest(),
    current_user: dict = Depends(get_current_user),
    conn = Depends(get_db),
) -> schemas.BehaviorResponse:
    """Handle POST /my-agents/{agent_id}/behavior/confirm — apply the chat_observer's proposal."""
    await _get_agent_or_404(conn, agent_id, current_user["user_id"])

    confirmed = await service.confirm_behavior(
        conn, agent_id=agent_id, user_id=current_user["user_id"],
        edited_behavior=body.behavior,
    )
    if not confirmed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No pending behavior proposal exists for this agent",
        )
    return schemas.BehaviorResponse(status="confirmed", agent_id=agent_id)


# ─── Reject Behavior Update ───────────────────────────────────────────────────


@router.post(
    "/{agent_id}/behavior/reject",
    response_model=schemas.BehaviorResponse,
    summary="Reject Trainer Behavior Proposal",
    description=(
        "Reject the Trainer's pending behavior proposal. "
        "The pending_behavior is discarded and learned_behavior remains unchanged."
    ),
    responses={
        200: {"description": "Behavior proposal rejected"},
        400: {"description": "No pending proposal exists for this agent"},
        404: {"description": "Agent not found"},
    },
)
async def reject_behavior(
    agent_id: str,
    current_user: dict = Depends(get_current_user),
    conn = Depends(get_db),
) -> schemas.BehaviorResponse:
    """Handle POST /my-agents/{agent_id}/behavior/reject — discard the Trainer's proposal."""
    await _get_agent_or_404(conn, agent_id, current_user["user_id"])

    rejected = await service.reject_behavior(
        conn, agent_id=agent_id, user_id=current_user["user_id"]
    )
    if not rejected:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No pending behavior proposal exists for this agent",
        )
    return schemas.BehaviorResponse(status="rejected", agent_id=agent_id)
