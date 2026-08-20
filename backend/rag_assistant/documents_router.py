"""RAG Assistant — document management router.

Exposes:
  POST /rag-assistant/documents                — Upload a PDF or DOCX policy document to the shared RAG knowledge base.
  GET  /rag-assistant/documents                — list all indexed policy documents
  POST /rag-assistant/upload-event             — record file_card row for cross-device chat hydration
  GET  /rag-assistant/documents/serve          — stream a document file (PDF/DOCX) for inline preview / download
  GET  /rag-assistant/documents/serve/html     — convert DOCX → HTML for sandboxed preview

Auth: JWT Bearer token required.
DB:   Oracle 23ai connection from db.pool (tracks uploads in knowledge_base_vectors).
"""

from __future__ import annotations

import base64
import io
import json
import logging
import uuid
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from pydantic import BaseModel

from auth.dependencies import get_current_user
from auth.scopes import CEO_SCOPE, STORED_CEO_SCOPE, is_ceo, is_ceo_scope, to_stored_scope
from db.pool import execute, fetchone, get_db
from rag_assistant import service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/rag-assistant", tags=["RAG Assistant"])


@router.post(
    "/documents",
    status_code=status.HTTP_201_CREATED,
    summary="Upload a Policy Document",
    description=(
        "Upload a PDF or DOCX policy document to the shared RAG knowledge base. "
        "The file is extracted page-by-page, chunked with Liyan's recursive chunker, "
        "embedded via Cohere embed-v4.0, stored in OCI Object Storage, and indexed "
        "into Oracle 23ai's VECTOR(1536, FLOAT32) column."
        "Each chunk is also recorded in knowledge_base_vectors so the document "
        "appears in the list endpoint."
    ),
    responses={
        201: {"description": "Document ingested successfully"},
        415: {"description": "Only PDF or DOCX files are accepted"},
        422: {"description": "No extractable text found"},
        500: {"description": "Cohere or Oracle error"},
    },
)
async def upload_document(
    file: UploadFile = File(..., description="PDF or DOCX policy document to ingest"),
    scope: str = Form("public"),
    conn = Depends(get_db),
    current_user: dict = Depends(get_current_user),
) -> dict[str, Any]:
    """Handle POST /rag-assistant/documents."""

    ALLOWED_TYPES = {
        "application/pdf",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    }

    if file.content_type not in ALLOWED_TYPES:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Only PDF and DOCX files are supported.",
        )

    # "ceo" is the product name, "minister" the value already stored and already
    # sent by the deployed client. Both are accepted; the stored spelling is what
    # goes to the database, so no migration is needed (BUG-C11 — see auth/scopes).
    ALLOWED_SCOPES = {"public", "private", CEO_SCOPE, STORED_CEO_SCOPE}
    if scope not in ALLOWED_SCOPES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid scope {scope!r}. Must be one of: {sorted(ALLOWED_SCOPES)}.",
        )
    scope = to_stored_scope(scope)

    # Upload is open to any authenticated user — anyone can contribute documents
    # to the minister-scoped knowledge base, but only users with role='minister'
    # can retrieve them (enforced in _build_scope_clause).
    user_role = current_user.get("role", "user")

    file_bytes = await file.read()

    try:
        result = await service.ingest_document(
            conn,
            uploaded_by=str(current_user["user_id"]),
            filename=file.filename or "upload.pdf",
            mime_type=file.content_type,
            file_bytes=file_bytes,
            scope=scope,
            user_role=user_role,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        )
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        )

    return result


@router.get(
    "/documents",
    summary="List Policy Documents",
    description=(
        "Return all policy documents currently indexed in the RAG knowledge base, "
        "along with their chunk counts and ingest status."
    ),
    responses={
        200: {"description": "List of documents"},
    },
)
async def list_documents(
    conn = Depends(get_db),
    current_user: dict = Depends(get_current_user),
) -> list[dict[str, Any]]:
    """Handle GET /rag-assistant/documents — role-aware listing."""
    return await service.list_documents(
        conn,
        user_id=str(current_user["user_id"]) if current_user.get("user_id") else None,
        user_role=current_user.get("role", "user"),
    )


# ── My Documents (CMS) ────────────────────────────────────────────────────────


@router.get(
    "/my-documents",
    summary="List documents bucketed for the My Documents modal",
    description=(
        "Returns the caller's documents grouped into three sections: private, "
        "minister (only those uploaded by the caller), and public. Each entry "
        "carries an `is_owner` flag so the frontend can show a Delete button "
        "only on documents the caller is authorised to remove. Access control "
        "matches the same scope rules as retrieval."
    ),
)
async def list_my_documents(
    conn=Depends(get_db),
    current_user: dict = Depends(get_current_user),
) -> dict[str, Any]:
    """Handle GET /rag-assistant/my-documents."""
    user_id = str(current_user.get("user_id") or "")
    if not user_id:
        raise HTTPException(status_code=401, detail="Authenticated user required.")
    user_role = current_user.get("role", "user")
    return await service.list_my_documents(conn, user_id=user_id, user_role=user_role)


@router.delete(
    "/documents",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a document the caller uploaded",
    description=(
        "Remove a document from the vector index AND from OCI Object Storage. "
        "Authorisation: the caller must be the uploader. Deleting a minister "
        "document also removes the personal shadow row created during ingest "
        "since both share the same OCI object."
    ),
    responses={
        204: {"description": "Document deleted"},
        403: {"description": "Caller is not the uploader of this document"},
        404: {"description": "Document not found"},
    },
)
async def delete_document(
    document_id: str = Query(..., description="base64url-encoded storage_path"),
    conn=Depends(get_db),
    current_user: dict = Depends(get_current_user),
) -> Response:
    """Handle DELETE /rag-assistant/documents."""
    user_id = str(current_user.get("user_id") or "")
    if not user_id:
        raise HTTPException(status_code=401, detail="Authenticated user required.")
    user_role = current_user.get("role", "user")

    storage_path = _decode_document_id(document_id)

    # Distinguish "doesn't exist at all" from "exists but you can't delete it"
    # so the frontend can show a sensible error. Both refuse the delete.
    # Ministers may delete any minister-scope document, even those uploaded
    # by other users — so we authorise on (uploader == caller) OR
    # (role=minister AND scope=minister).
    exists = await fetchone(
        conn,
        "SELECT uploaded_by, scope FROM knowledge_base_vectors WHERE storage_path = :sp FETCH FIRST 1 ROWS ONLY",
        {"sp": storage_path},
    )
    if not exists:
        raise HTTPException(status_code=404, detail="Document not found.")
    is_owner = exists.get("uploaded_by") == user_id
    minister_override = is_ceo(user_role) and is_ceo_scope(exists.get("scope"))
    if not is_owner and not minister_override:
        raise HTTPException(
            status_code=403,
            detail="You can only delete documents you uploaded.",
        )

    deleted = await service.delete_document(
        conn, user_id=user_id, storage_path=storage_path, user_role=user_role,
    )
    if deleted == 0:
        # Should not happen given the check above, but treat as not-owned.
        raise HTTPException(status_code=403, detail="You can only delete documents you uploaded.")

    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ── Upload-event notification ─────────────────────────────────────────────────

class UploadEventRequest(BaseModel):
    chat_id: str
    filename: str
    document_id: str | None = None


@router.post(
    "/upload-event",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Record a document upload as a chat file card",
    description=(
        "Called by the frontend immediately after a successful document ingest. "
        "Persists the uploaded filename as a file_card row in the chat thread so "
        "it survives page refresh and cross-device loads. "
        "Document targeting is handled by the frontend sending filenames in each query."
    ),
)
async def record_upload_event(
    body: UploadEventRequest,
    conn=Depends(get_db),
    current_user: dict = Depends(get_current_user),
) -> None:
    """Handle POST /rag-assistant/upload-event."""
    if not body.chat_id or not body.filename:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="chat_id and filename are required.",
        )

    # Persist the file card as a tool row so it survives across devices.
    #    role='tool' is already in the chat_history CHECK constraint — no migration needed.
    seq_row = await fetchone(
        conn,
        "SELECT COALESCE(MAX(sequence_number), 0) + 1 AS next_seq FROM chat_history WHERE chat_id = :chat_id",
        {"chat_id": body.chat_id},
    )
    next_seq = int(seq_row["next_seq"]) if seq_row else 1

    # Set the chat title only when this is the very first non-system row.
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
            (:message_id, :chat_id, :user_id, 'rag', NULL,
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


# ── Document Serving ──────────────────────────────────────────────────────────

def _decode_document_id(token: str) -> str:
    """Decode a document_id token back to storage_path (base64url)."""
    try:
        padded = token + "=" * (-len(token) % 4)
        return base64.urlsafe_b64decode(padded.encode()).decode()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid document_id.")


async def _fetch_file_bytes(storage_path: str) -> bytes:
    """Download a stored document by its full storage_path.

    Supports the canonical ``oci://<bucket>/<object_name>`` form written by the
    chunker ingest pipeline.  For legacy/orphan rows that hold a bare object
    name we attempt the same OCI bucket as a best effort.
    """
    from chunker.ingest import oci_download

    if storage_path.startswith("oci://"):
        # Strip leading 'oci://<bucket>/' prefix; oci_download expects object_name only.
        object_name = storage_path.split("/", 3)[-1]
    else:
        # Legacy bare object_name (pre-fix orphan row) — try OCI directly.
        object_name = storage_path

    try:
        return await oci_download(object_name)
    except Exception as exc:
        logger.error("OCI download failed for %r: %s", storage_path, exc)
        raise HTTPException(status_code=502, detail=f"Failed to retrieve document: {exc}")


@router.get(
    "/documents/serve",
    summary="Stream a document for inline preview or download",
    description=(
        "Stream a PDF or DOCX document so the frontend can display it in an "
        "iframe.  The document_id is the base64url-encoded storage_path returned "
        "in the citation payload.  Access control is enforced via the same scope "
        "rules as retrieval — a user can only fetch documents they could see."
    ),
)
async def serve_document(
    document_id: str = Query(..., description="base64url-encoded storage_path from citation payload"),
    download: int = Query(0, description="Set to 1 to force Content-Disposition: attachment"),
    conn=Depends(get_db),
    current_user: dict = Depends(get_current_user),
) -> Response:
    """Stream a document file for inline preview or download."""
    from rag_assistant.rag.rag_pipeline import _build_scope_clause

    storage_path = _decode_document_id(document_id)

    user_id = str(current_user["user_id"]) if current_user.get("user_id") else None
    user_role = current_user.get("role", "user")
    scope_sql, scope_params = _build_scope_clause(user_id, user_role)

    # An uploader should always be able to preview their own document, even
    # if scope visibility quirks (e.g. async-ingest race, missing user_id
    # column on a legacy row) would otherwise hide it from the scope clause.
    # Without this fallback, a user who uploaded from one device gets a 404
    # when trying to preview from another device.
    where_clause = f"({scope_sql})"
    if user_id:
        where_clause = f"({where_clause} OR kbv.uploaded_by = :owner_user_id)"
        scope_params["owner_user_id"] = user_id

    row = await fetchone(
        conn,
        f"""
        SELECT original_filename, mime_type, storage_path
        FROM knowledge_base_vectors kbv
        WHERE storage_path = :storage_path
          AND {where_clause}
        FETCH FIRST 1 ROWS ONLY
        """,
        {"storage_path": storage_path, **scope_params},
    )
    if not row:
        raise HTTPException(status_code=404, detail="Document not found or access denied.")

    filename = row["original_filename"]
    mime_type = row["mime_type"] or "application/octet-stream"

    file_bytes = await _fetch_file_bytes(storage_path)

    disposition = "attachment" if download else "inline"
    headers = {
        "Content-Disposition": f'{disposition}; filename="{filename}"',
        # no-store: forces the browser to re-request on every open, so a
        # document deleted from My Documents stops being served the moment
        # the backend stops finding the row. Caching here previously let a
        # deleted document keep loading from the browser cache for an hour
        # (and bypassed the backend's 404 entirely).
        "Cache-Control": "no-store, no-cache, must-revalidate",
        "Pragma": "no-cache",
    }
    return Response(content=file_bytes, media_type=mime_type, headers=headers)


@router.get(
    "/documents/serve/html",
    summary="Convert DOCX to HTML for sandboxed preview",
    description="Server-side DOCX → HTML conversion using mammoth. Returns a complete HTML page.",
)
async def serve_document_html(
    document_id: str = Query(..., description="base64url-encoded storage_path"),
    conn=Depends(get_db),
    current_user: dict = Depends(get_current_user),
) -> Response:
    """Convert a DOCX file to sanitised HTML and return it."""
    from rag_assistant.rag.rag_pipeline import _build_scope_clause

    storage_path = _decode_document_id(document_id)
    user_id = str(current_user["user_id"]) if current_user.get("user_id") else None
    user_role = current_user.get("role", "user")
    scope_sql, scope_params = _build_scope_clause(user_id, user_role)

    where_clause = f"({scope_sql})"
    if user_id:
        where_clause = f"({where_clause} OR kbv.uploaded_by = :owner_user_id)"
        scope_params["owner_user_id"] = user_id

    row = await fetchone(
        conn,
        f"""
        SELECT original_filename, mime_type, storage_path
        FROM knowledge_base_vectors kbv
        WHERE storage_path = :storage_path
          AND mime_type = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
          AND {where_clause}
        FETCH FIRST 1 ROWS ONLY
        """,
        {"storage_path": storage_path, **scope_params},
    )
    if not row:
        raise HTTPException(status_code=404, detail="Document not found or access denied.")

    file_bytes = await _fetch_file_bytes(storage_path)

    try:
        import mammoth
        result = mammoth.convert_to_html(io.BytesIO(file_bytes))
        html_body = result.value
    except ImportError:
        raise HTTPException(status_code=503, detail="mammoth library not installed on server.")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"DOCX conversion failed: {exc}")

    # Read-only: the body is rendered inside a fully-sandboxed iframe on the
    # frontend (sandbox="" — no scripts, forms or top-nav). Belt-and-suspenders
    # here: contenteditable=false on the body, and CSS to neutralise any
    # editable surfaces / form fields that mammoth might emit in future.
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
  /* Strict read-only: neutralise any editable / interactive elements. */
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
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate",
            "Pragma": "no-cache",
        },
    )
