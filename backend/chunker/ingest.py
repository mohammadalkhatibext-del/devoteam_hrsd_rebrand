"""Unified document ingest pipelines — RAG and Agent.

Each pipeline: extract → chunk → embed → OCI upload → Oracle vector insert.

Two modes controlled by ASYNC_INGEST env var:
  false (default): ingest_rag_document() / ingest_agent_document() — synchronous,
                   called inline from the API endpoint. Good for development.
  true:            queue_rag_document() / queue_agent_document() — writes to
                   ingest_queue table and returns immediately. The chunker worker
                   container picks up the job and processes it asynchronously.
"""

from __future__ import annotations

import asyncio
import logging
import os
import uuid
from typing import Any

from db.pool import executemany, execute, to_vector
from chunker.embed import get_cohere_client, get_embeddings_batch
from chunker.extract import extract_for_rag, extract_for_agent
from chunker.chunk import chunk_for_rag, chunk_for_agent

logger = logging.getLogger(__name__)

_TABLE_KBV = "knowledge_base_vectors"
_TABLE_QUEUE = "ingest_queue"

# "ceo" is the product name for the scope the database stores as "minister";
# both spellings map onto the stored value so a rolling deploy is safe (BUG-C11).
_SCOPE_MAP = {"public": "public", "private": "personal", "minister": "minister", "ceo": "minister"}


# ─── Shared OCI helpers ───────────────────────────────────────────────────────


async def oci_upload(object_name: str, file_bytes: bytes) -> str:
    """Upload bytes to OCI Object Storage and return the oci:// path."""
    import oci as _oci

    def _upload() -> None:
        config = _oci.config.from_file(os.environ.get("OCI_CONFIG_FILE", "~/.oci/config"))
        client = _oci.object_storage.ObjectStorageClient(config)
        client.put_object(
            os.environ["OCI_NAMESPACE"],
            os.environ["OCI_BUCKET_NAME"],
            object_name,
            file_bytes,
        )

    await asyncio.to_thread(_upload)
    return f"oci://{os.environ['OCI_BUCKET_NAME']}/{object_name}"


async def oci_download(object_name: str) -> bytes:
    """Download bytes from OCI Object Storage."""
    import oci as _oci

    def _download() -> bytes:
        config = _oci.config.from_file(os.environ.get("OCI_CONFIG_FILE", "~/.oci/config"))
        client = _oci.object_storage.ObjectStorageClient(config)
        response = client.get_object(
            os.environ["OCI_NAMESPACE"],
            os.environ["OCI_BUCKET_NAME"],
            object_name,
        )
        return response.data.content

    return await asyncio.to_thread(_download)


# ─── RAG ingest pipeline ──────────────────────────────────────────────────────


async def ingest_rag_document(
    conn: Any,
    *,
    uploaded_by: str,
    filename: str,
    mime_type: str,
    file_bytes: bytes,
    scope: str = "public",
) -> dict[str, Any]:
    """Full synchronous RAG ingest: extract → chunk → embed → OCI upload → Oracle insert."""
    db_scope = _SCOPE_MAP.get(scope, "public")
    owner_user_id: str | None = uploaded_by if db_scope in ("personal", "minister") else None

    pages = extract_for_rag(file_bytes, mime_type, filename)
    if not pages:
        raise ValueError("No extractable text found in the document.")

    chunk_size = int(os.environ.get("RAG_CHUNK_SIZE", 1500))
    chunk_overlap = int(os.environ.get("RAG_CHUNK_OVERLAP", 320))
    chunks = chunk_for_rag(pages, chunk_size=chunk_size, overlap=chunk_overlap)
    if not chunks:
        raise ValueError("Document produced zero chunks after splitting.")

    co = get_cohere_client()
    texts = [c["paragraph_text"] for c in chunks]
    embeddings = await get_embeddings_batch(co, texts, input_type="search_document")
    if not embeddings:
        raise RuntimeError("Cohere embedding failed — check COHERE_API_KEY and service status.")

    upload_uuid = str(uuid.uuid4())
    object_name = f"rag/{db_scope}/{uploaded_by}/{upload_uuid}/{filename}"
    # If OCI upload fails we MUST NOT proceed: previously we swallowed the exception
    # and stored a bare object_name, leaving knowledge_base_vectors rows pointing
    # at files that were never actually uploaded — every later citation 404'd.
    # Let the error propagate so the upload endpoint returns a real 5xx.
    try:
        storage_path = await oci_upload(object_name, file_bytes)
    except Exception as exc:
        logger.error("OCI upload failed for %r: %s", filename, exc)
        raise RuntimeError(f"Failed to store document in object storage: {exc}") from exc

    db_rows = _build_rag_rows(chunks, embeddings, filename, storage_path, mime_type,
                               file_bytes, db_scope, uploaded_by, owner_user_id)

    if db_scope == "minister":
        # Upload a second independent copy to a personal OCI path so that the
        # two sections (minister / private) have entirely separate storage_path
        # values.  This means deleting from the Private section only deletes the
        # personal copy and its OCI object, leaving the minister copy untouched
        # (and vice versa).  The delete logic keys only on storage_path, so no
        # changes are required there.
        personal_uuid = str(uuid.uuid4())
        personal_object_name = f"rag/personal/{uploaded_by}/{personal_uuid}/{filename}"
        try:
            personal_storage_path = await oci_upload(personal_object_name, file_bytes)
        except Exception as exc:
            logger.error("OCI personal copy upload failed for %r: %s", filename, exc)
            raise RuntimeError(
                f"Failed to store personal document copy in object storage: {exc}"
            ) from exc
        db_rows += _build_rag_rows(chunks, embeddings, filename, personal_storage_path, mime_type,
                                    file_bytes, "personal", uploaded_by, uploaded_by)

    await _insert_kbv_rag(conn, db_rows, filename)

    extra = " + independent personal copy" if db_scope == "minister" else ""
    logger.info("Ingested %d chunks from %r (scope=%s%s)", len(chunks), filename, db_scope, extra)
    return {
        "filename": filename,
        "chunks_created": len(chunks),
        "collection": "rag_consultation",
        "document_id": storage_path,
    }


def _build_rag_rows(
    chunks: list[dict],
    embeddings: list[list[float]],
    filename: str,
    storage_path: str,
    mime_type: str,
    file_bytes: bytes,
    db_scope: str,
    uploaded_by: str,
    owner_user_id: str | None,
) -> list[tuple]:
    rows: list[tuple] = []
    for chunk, embedding in zip(chunks, embeddings):
        token_count = max(1, len(chunk["paragraph_text"]) // 4)
        rows.append((
            str(uuid.uuid4()),        # chunk_id          :1
            filename,                 # original_filename :2
            storage_path,             # storage_path      :3
            mime_type,                # mime_type         :4
            len(file_bytes),          # file_size_bytes   :5
            db_scope,                 # scope             :6
            uploaded_by,              # uploaded_by       :7
            owner_user_id,            # user_id           :8
            None,                     # agent_id          :9
            chunk["chunk_index"],     # chunk_index       :10
            chunk["page_number"],     # page_number       :11
            chunk["paragraph_text"],  # content           :12
            token_count,              # token_count       :13
            to_vector(embedding),     # embedding         :14
            "ready",                  # status            :15
            None,                     # error_message     :16
        ))
    return rows


async def _insert_kbv_rag(conn: Any, db_rows: list[tuple], filename: str) -> None:
    try:
        await executemany(
            conn,
            f"""
            INSERT INTO {_TABLE_KBV}
              (chunk_id, original_filename, storage_path, mime_type, file_size_bytes,
               scope, uploaded_by, user_id, agent_id,
               chunk_index, page_number, content, token_count,
               embedding, status, error_message, created_at)
            VALUES (:1,:2,:3,:4,:5,:6,:7,:8,:9,:10,:11,:12,:13,:14,:15,:16,SYSTIMESTAMP)
            """,
            db_rows,
        )
    except Exception as exc:
        logger.error("Oracle insert failed for %r: %s", filename, exc)
        raise RuntimeError(f"Database insert failed: {exc}") from exc


# ─── Agent ingest pipeline ────────────────────────────────────────────────────


async def ingest_agent_document(
    conn: Any,
    *,
    agent_id: str,
    user_id: str,
    filename: str,
    mime_type: str,
    file_bytes: bytes,
) -> dict[str, Any]:
    """Full synchronous agent ingest: extract → chunk → embed → OCI upload → Oracle insert."""
    chunk_size = int(os.environ.get("CHUNK_SIZE", 400))
    chunk_overlap = int(os.environ.get("CHUNK_OVERLAP", 50))

    pages = extract_for_agent(file_bytes, mime_type)
    if not pages:
        raise ValueError("No extractable text found in the document")

    chunks = chunk_for_agent(pages, chunk_size=chunk_size, overlap=chunk_overlap)
    if not chunks:
        raise ValueError("Document produced zero chunks after splitting")

    co = get_cohere_client()
    texts = [c["content"] for c in chunks]
    embeddings = await get_embeddings_batch(co, texts, input_type="search_document")
    if not embeddings:
        raise RuntimeError(f"Cohere embed failed for agent {agent_id}")

    upload_uuid = str(uuid.uuid4())
    # New uploads land at `agents/...`. Pre-rename uploads remain at `interns/...`
    # in OCI — knowledge_base_vectors.storage_path stores the full path per row,
    # so old documents still resolve without backfill.
    object_name = f"agents/{user_id}/{agent_id}/{upload_uuid}/{filename}"
    # If OCI upload fails we MUST NOT proceed: previously we swallowed the exception
    # and stored a bare object_name, leaving knowledge_base_vectors rows pointing
    # at files that were never actually uploaded — every later citation 404'd.
    # Let the error propagate so the upload endpoint returns a real 5xx.
    try:
        storage_path = await oci_upload(object_name, file_bytes)
    except Exception as exc:
        logger.error("OCI upload failed for %r: %s", filename, exc)
        raise RuntimeError(f"Failed to store document in object storage: {exc}") from exc

    db_rows: list[tuple] = []
    for chunk, embedding in zip(chunks, embeddings):
        db_rows.append((
            str(uuid.uuid4()),        # chunk_id          :1
            filename,                 # original_filename :2
            storage_path,             # storage_path      :3
            mime_type,                # mime_type         :4
            len(file_bytes),          # file_size_bytes   :5
            "agent",                  # scope             :6
            user_id,                  # uploaded_by       :7
            None,                     # user_id           :8
            agent_id,                 # agent_id          :9
            "public",                 # visibility        :10
            chunk["chunk_index"],     # chunk_index       :11
            chunk.get("page_number"), # page_number       :12
            chunk["content"],         # content           :13
            chunk["token_count"],     # token_count       :14
            to_vector(embedding),     # embedding         :15
            "ready",                  # status            :16
            None,                     # error_message     :17
        ))

    try:
        await executemany(
            conn,
            f"""
            INSERT INTO {_TABLE_KBV}
              (chunk_id, original_filename, storage_path, mime_type, file_size_bytes,
               scope, uploaded_by, user_id, agent_id, visibility,
               chunk_index, page_number, content, token_count,
               embedding, status, error_message, created_at)
            VALUES (:1,:2,:3,:4,:5,:6,:7,:8,:9,:10,:11,:12,:13,:14,:15,:16,:17,SYSTIMESTAMP)
            """,
            db_rows,
        )
    except Exception as exc:
        logger.error("Oracle insert failed for %s: %s", filename, exc)
        raise RuntimeError(f"Database insert failed: {exc}") from exc

    logger.info("Ingested %d chunks from %r into Oracle (agent %s)", len(chunks), filename, agent_id)
    return {
        "filename": filename,
        "chunks_created": len(chunks),
        "collection": f"agent_{agent_id}",
        "document_id": storage_path,
    }


# ─── Async queue helpers (used when ASYNC_INGEST=true) ───────────────────────


async def queue_rag_document(
    conn: Any,
    *,
    uploaded_by: str,
    filename: str,
    mime_type: str,
    file_bytes: bytes,
    scope: str = "public",
) -> dict[str, Any]:
    """Upload to OCI and enqueue for async processing. Returns job metadata."""
    db_scope = _SCOPE_MAP.get(scope, "public")
    upload_uuid = str(uuid.uuid4())
    object_name = f"rag/{db_scope}/{uploaded_by}/{upload_uuid}/{filename}"
    # If OCI upload fails we MUST NOT proceed: previously we swallowed the exception
    # and stored a bare object_name, leaving knowledge_base_vectors rows pointing
    # at files that were never actually uploaded — every later citation 404'd.
    # Let the error propagate so the upload endpoint returns a real 5xx.
    try:
        storage_path = await oci_upload(object_name, file_bytes)
    except Exception as exc:
        logger.error("OCI upload failed for %r: %s", filename, exc)
        raise RuntimeError(f"Failed to store document in object storage: {exc}") from exc

    job_id = str(uuid.uuid4())
    await execute(
        conn,
        f"""
        INSERT INTO {_TABLE_QUEUE}
          (job_id, job_type, oci_path, filename, mime_type,
           scope, db_scope, agent_id, uploaded_by, file_size, status, created_at)
        VALUES (:1,:2,:3,:4,:5,:6,:7,:8,:9,:10,'pending',SYSTIMESTAMP)
        """,
        [job_id, "rag", object_name, filename, mime_type,
         scope, db_scope, None, uploaded_by, len(file_bytes)],
    )
    logger.info("Queued RAG ingest job %s for %r", job_id, filename)
    return {
        "job_id": job_id,
        "filename": filename,
        "status": "processing",
        "document_id": storage_path,
    }


async def queue_agent_document(
    conn: Any,
    *,
    agent_id: str,
    user_id: str,
    filename: str,
    mime_type: str,
    file_bytes: bytes,
) -> dict[str, Any]:
    """Upload to OCI and enqueue agent document for async processing."""
    upload_uuid = str(uuid.uuid4())
    # New uploads land at `agents/...`. See ingest_agent_document() for why old
    # paths at `interns/...` are not migrated.
    object_name = f"agents/{user_id}/{agent_id}/{upload_uuid}/{filename}"
    # If OCI upload fails we MUST NOT proceed: previously we swallowed the exception
    # and stored a bare object_name, leaving knowledge_base_vectors rows pointing
    # at files that were never actually uploaded — every later citation 404'd.
    # Let the error propagate so the upload endpoint returns a real 5xx.
    try:
        storage_path = await oci_upload(object_name, file_bytes)
    except Exception as exc:
        logger.error("OCI upload failed for %r: %s", filename, exc)
        raise RuntimeError(f"Failed to store document in object storage: {exc}") from exc

    job_id = str(uuid.uuid4())
    await execute(
        conn,
        f"""
        INSERT INTO {_TABLE_QUEUE}
          (job_id, job_type, oci_path, filename, mime_type,
           scope, db_scope, agent_id, uploaded_by, file_size, status, created_at)
        VALUES (:1,:2,:3,:4,:5,:6,:7,:8,:9,:10,'pending',SYSTIMESTAMP)
        """,
        [job_id, "agent", object_name, filename, mime_type,
         "agent", "agent", agent_id, user_id, len(file_bytes)],
    )
    logger.info("Queued agent ingest job %s for %r (agent %s)", job_id, filename, agent_id)
    return {
        "job_id": job_id,
        "filename": filename,
        "status": "processing",
        "document_id": storage_path,
    }
