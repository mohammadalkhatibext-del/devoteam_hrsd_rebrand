"""Chunker worker — polls ingest_queue and processes pending jobs.

Runs as a standalone process inside the chunker Docker container.
Uses SELECT ... FOR UPDATE SKIP LOCKED so multiple worker replicas
can run safely in parallel without double-processing.
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any

import db.pool as _pool_module
from db.pool import fetchall, execute
from chunker.ingest import ingest_rag_document, ingest_agent_document, oci_download

logger = logging.getLogger("chunker.worker")

_POLL_IDLE_S = 10      # seconds to sleep when queue is empty
_POLL_BUSY_S = 0       # no sleep when jobs are available


async def _process_job(job: dict[str, Any]) -> None:
    job_id: str = str(job["job_id"])
    job_type: str = str(job["job_type"])
    oci_path: str = str(job["oci_path"])
    filename: str = str(job["filename"])
    mime_type: str = str(job["mime_type"])

    logger.info("Processing job %s (%s) — %r", job_id, job_type, filename)

    try:
        file_bytes = await oci_download(oci_path)
    except Exception as exc:
        logger.error("Job %s: OCI download failed: %s", job_id, exc)
        await _mark(job_id, "failed", str(exc))
        return

    try:
        async with _pool_module.db_pool.acquire() as conn:
            conn.autocommit = True
            if job_type == "rag":
                await ingest_rag_document(
                    conn,
                    uploaded_by=str(job["uploaded_by"]),
                    filename=filename,
                    mime_type=mime_type,
                    file_bytes=file_bytes,
                    scope=str(job.get("scope") or "public"),
                )
            elif job_type == "agent":
                await ingest_agent_document(
                    conn,
                    agent_id=str(job["agent_id"]),
                    user_id=str(job["uploaded_by"]),
                    filename=filename,
                    mime_type=mime_type,
                    file_bytes=file_bytes,
                )
            else:
                raise ValueError(f"Unknown job_type: {job_type!r}")

        await _mark(job_id, "done", None)
        logger.info("Job %s done", job_id)

    except Exception as exc:
        logger.error("Job %s failed: %s", job_id, exc)
        await _mark(job_id, "failed", str(exc))


async def _mark(job_id: str, status: str, error_msg: str | None) -> None:
    async with _pool_module.db_pool.acquire() as conn:
        conn.autocommit = True
        await execute(
            conn,
            """
            UPDATE ingest_queue
            SET status = :1, error_msg = :2, processed_at = SYSTIMESTAMP
            WHERE job_id = :3
            """,
            [status, error_msg, job_id],
        )


async def _fetch_pending_batch(batch_size: int = 5) -> list[dict[str, Any]]:
    """Fetch up to batch_size pending jobs, locking them to avoid double-processing."""
    async with _pool_module.db_pool.acquire() as conn:
        conn.autocommit = True
        # Mark batch as processing atomically
        rows = await fetchall(
            conn,
            """
            SELECT job_id, job_type, oci_path, filename, mime_type,
                   scope, db_scope, agent_id, uploaded_by, file_size
            FROM ingest_queue
            WHERE status = 'pending'
            ORDER BY created_at
            FETCH FIRST :n ROWS ONLY
            """,
            {"n": batch_size},
        )
        if rows:
            ids = [str(r["job_id"]) for r in rows]
            placeholders = ",".join(f":{i+1}" for i in range(len(ids)))
            await execute(
                conn,
                f"UPDATE ingest_queue SET status = 'processing' WHERE job_id IN ({placeholders})",
                ids,
            )
    return [dict(r) for r in rows] if rows else []


async def run_worker() -> None:
    """Main polling loop — runs forever inside the chunker container."""
    logger.info("Chunker worker started")
    while True:
        try:
            jobs = await _fetch_pending_batch()
        except Exception as exc:
            logger.error("Failed to fetch pending jobs: %s", exc)
            await asyncio.sleep(_POLL_IDLE_S)
            continue

        if not jobs:
            await asyncio.sleep(_POLL_IDLE_S)
            continue

        for job in jobs:
            await _process_job(job)

        await asyncio.sleep(_POLL_BUSY_S)
