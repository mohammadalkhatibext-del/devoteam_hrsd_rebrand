"""Tests for the My Documents CMS feature.

These cover the rules that are easy to get wrong:
  - visibility: a user must NEVER see another user's personal/minister rows.
  - delete: must remove every chunk row + the OCI object, including the
            personal shadow row written alongside a minister upload.

The tests use lightweight fakes for the Oracle pool (just exercise the SQL
through fetchall/fetchone) and for OCI to avoid hitting real services.

Run with:
    venv\\Scripts\\python -m pytest backend/rag_assistant/tests/test_my_documents.py -v
"""

from __future__ import annotations

import asyncio
import datetime as dt
import sys
import types
from pathlib import Path

import pytest

# Make the `backend` package importable when running pytest from the repo root.
_BACKEND = Path(__file__).resolve().parents[2]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))


# ── Fakes ─────────────────────────────────────────────────────────────────────


class FakeConn:
    """Stand-in for an oracledb connection. The service layer calls db.pool
    helpers (fetchall/fetchone/execute) which dispatch on this object's
    cursor. We don't try to emulate Oracle SQL — we just record the queries
    and let each test reach in via `.rows` for assertions."""

    def __init__(self, rows: list[dict]) -> None:
        self.rows = rows
        self.deleted: list[dict] = []


def _matches_filter(row, scope, user_id, role):
    """Mirror _build_scope_clause logic for the filtering check in tests."""
    if row["scope"] == "public":
        return True
    if row["scope"] == "personal" and row.get("user_id") == user_id:
        return True
    if row["scope"] == "minister" and role == "minister":
        return True
    return False


async def fake_fetchall_my_docs(conn: FakeConn, sql, params):
    """Apply the visibility rule from list_my_documents to the in-memory rows."""
    user_id = params["user_id"]
    visible: list[dict] = []
    for row in conn.rows:
        if row["scope"] == "public":
            visible.append(row)
        elif row["scope"] == "personal" and row.get("user_id") == user_id:
            visible.append(row)
        elif row["scope"] == "minister" and row.get("uploaded_by") == user_id:
            visible.append(row)
    # Dedupe per (storage_path, scope) keeping first; mimic ROW_NUMBER rn=1.
    seen = set()
    out = []
    for r in visible:
        key = (r["storage_path"], r["scope"])
        if key in seen:
            continue
        seen.add(key)
        # Inject chunk_count like the SQL window function would
        cc = sum(
            1 for x in conn.rows
            if x["storage_path"] == r["storage_path"] and x["scope"] == r["scope"]
        )
        out.append({**r, "chunk_count": cc})
    out.sort(key=lambda r: r["created_at"], reverse=True)
    return out


async def fake_fetchone_owner(conn: FakeConn, sql, params):
    sp = params.get("storage_path") or params.get("sp")
    uid = params.get("user_id")
    if "uploaded_by" in sql and "FETCH FIRST 1 ROWS ONLY" in sql:
        # exists-check used by the router
        for row in conn.rows:
            if row["storage_path"] == sp:
                return {"uploaded_by": row["uploaded_by"]}
        return None
    if "COUNT(*)" in sql:
        n = sum(
            1 for r in conn.rows
            if r["storage_path"] == sp and r["uploaded_by"] == uid
        )
        return {"n": n}
    return None


async def fake_execute_delete(conn: FakeConn, sql, params):
    sp = params["storage_path"]
    uid = params["user_id"]
    before = len(conn.rows)
    keep = []
    for r in conn.rows:
        if r["storage_path"] == sp and r["uploaded_by"] == uid:
            conn.deleted.append(r)
            continue
        keep.append(r)
    conn.rows = keep
    return before - len(keep)


# ── Fixtures ──────────────────────────────────────────────────────────────────


@pytest.fixture
def patched_pool(monkeypatch):
    """Wire the in-memory fakes into db.pool for the duration of a test."""
    import db.pool as pool_module

    monkeypatch.setattr(pool_module, "fetchall", fake_fetchall_my_docs, raising=True)
    monkeypatch.setattr(pool_module, "fetchone", fake_fetchone_owner, raising=True)
    monkeypatch.setattr(pool_module, "execute", fake_execute_delete, raising=True)

    # Re-import the service module symbols so they pick up the patched helpers.
    from rag_assistant import service as svc
    monkeypatch.setattr(svc, "fetchall", fake_fetchall_my_docs, raising=True)
    monkeypatch.setattr(svc, "fetchone", fake_fetchone_owner, raising=True)
    monkeypatch.setattr(svc, "execute", fake_execute_delete, raising=True)
    return svc


@pytest.fixture
def patched_oci(monkeypatch):
    """Replace _oci_delete with a recorder so tests don't hit OCI."""
    deleted: list[str] = []

    async def _recorder(object_name: str) -> None:
        deleted.append(object_name)

    # The service does `from my_agents.service import _oci_delete` lazily.
    # Patch the module so future imports get our stub.
    fake_module = types.ModuleType("my_agents.service")
    fake_module._oci_delete = _recorder
    sys.modules.setdefault("my_agents", types.ModuleType("my_agents"))
    monkeypatch.setitem(sys.modules, "my_agents.service", fake_module)
    return deleted


def make_chunk(storage_path, scope, user_id=None, uploaded_by=None,
               filename="doc.pdf", created_at=None, chunk_index=0):
    return {
        "storage_path": storage_path,
        "original_filename": filename,
        "scope": scope,
        "user_id": user_id,
        "uploaded_by": uploaded_by,
        "created_at": created_at or dt.datetime(2026, 5, 1, 12, 0, 0),
        "chunk_index": chunk_index,
    }


# ── Visibility tests ──────────────────────────────────────────────────────────


def test_user_only_sees_own_personal_docs(patched_pool):
    """Personal docs from other users must never appear in the listing."""
    svc = patched_pool
    conn = FakeConn([
        make_chunk("oci://b/a-personal", "personal", user_id="userA", uploaded_by="userA",
                   filename="alpha.pdf"),
        make_chunk("oci://b/b-personal", "personal", user_id="userB", uploaded_by="userB",
                   filename="beta.pdf"),
        make_chunk("oci://b/pub", "public", uploaded_by="userB", filename="public.pdf"),
    ])
    out = asyncio.run(svc.list_my_documents(conn, user_id="userA"))

    private_names = [d["filename"] for d in out["private"]]
    assert private_names == ["alpha.pdf"], "userA must only see their own personal doc"
    assert all(d["filename"] != "beta.pdf" for d in out["private"])

    # Public is visible to everyone but is_owner is False here
    assert len(out["public"]) == 1
    assert out["public"][0]["is_owner"] is False


def test_minister_section_hides_other_uploaders(patched_pool):
    """Minister section must show ONLY the caller's own minister uploads."""
    svc = patched_pool
    conn = FakeConn([
        make_chunk("oci://b/m1", "minister", uploaded_by="userA", filename="own.pdf"),
        make_chunk("oci://b/m2", "minister", uploaded_by="userB", filename="other.pdf"),
    ])
    out = asyncio.run(svc.list_my_documents(conn, user_id="userA"))
    names = [d["filename"] for d in out["minister"]]
    assert names == ["own.pdf"], "minister bucket must filter to caller's uploads"


def test_public_section_marks_ownership(patched_pool):
    """Public docs uploaded by the caller are flagged is_owner=True."""
    svc = patched_pool
    conn = FakeConn([
        make_chunk("oci://b/p1", "public", uploaded_by="userA", filename="mine.pdf"),
        make_chunk("oci://b/p2", "public", uploaded_by="userB", filename="theirs.pdf"),
    ])
    out = asyncio.run(svc.list_my_documents(conn, user_id="userA"))
    by_name = {d["filename"]: d for d in out["public"]}
    assert by_name["mine.pdf"]["is_owner"] is True
    assert by_name["theirs.pdf"]["is_owner"] is False


# ── Delete tests ──────────────────────────────────────────────────────────────


def test_delete_removes_oci_and_all_chunks(patched_pool, patched_oci):
    """Deletion removes both vector chunks AND the OCI object."""
    svc = patched_pool
    conn = FakeConn([
        make_chunk("oci://hrsd-ai-documents/rag/public/userA/x/foo.pdf", "public",
                   uploaded_by="userA", filename="foo.pdf", chunk_index=0),
        make_chunk("oci://hrsd-ai-documents/rag/public/userA/x/foo.pdf", "public",
                   uploaded_by="userA", filename="foo.pdf", chunk_index=1),
    ])

    deleted_count = asyncio.run(svc.delete_document(
        conn,
        user_id="userA",
        storage_path="oci://hrsd-ai-documents/rag/public/userA/x/foo.pdf",
    ))

    assert deleted_count == 2, "all chunk rows must be removed"
    assert len(conn.rows) == 0
    assert patched_oci == ["rag/public/userA/x/foo.pdf"], "OCI object must be deleted exactly once"


def test_delete_minister_does_not_touch_personal_copy(patched_pool, patched_oci):
    """With true duplication, minister and personal copies have independent
    storage_paths.  Deleting the minister copy must not touch the personal
    rows (different storage_path) and must only delete its own OCI object."""
    svc = patched_pool
    minister_sp = "oci://hrsd-ai-documents/rag/minister/userA/y/policy.pdf"
    personal_sp = "oci://hrsd-ai-documents/rag/personal/userA/z/policy.pdf"
    conn = FakeConn([
        make_chunk(minister_sp, "minister", uploaded_by="userA", filename="policy.pdf", chunk_index=0),
        make_chunk(personal_sp, "personal", user_id="userA", uploaded_by="userA",
                   filename="policy.pdf", chunk_index=0),
    ])

    asyncio.run(svc.delete_document(conn, user_id="userA", storage_path=minister_sp))

    remaining = [r for r in conn.rows if r["storage_path"] == personal_sp]
    assert len(remaining) == 1, "personal copy must remain intact"
    assert patched_oci == ["rag/minister/userA/y/policy.pdf"], "only minister OCI object must be deleted"


def test_delete_personal_copy_does_not_touch_minister_copy(patched_pool, patched_oci):
    """Deleting the personal copy must not touch the minister rows and must
    only delete the personal OCI object."""
    svc = patched_pool
    minister_sp = "oci://hrsd-ai-documents/rag/minister/userA/y/policy.pdf"
    personal_sp = "oci://hrsd-ai-documents/rag/personal/userA/z/policy.pdf"
    conn = FakeConn([
        make_chunk(minister_sp, "minister", uploaded_by="userA", filename="policy.pdf", chunk_index=0),
        make_chunk(personal_sp, "personal", user_id="userA", uploaded_by="userA",
                   filename="policy.pdf", chunk_index=0),
    ])

    asyncio.run(svc.delete_document(conn, user_id="userA", storage_path=personal_sp))

    remaining = [r for r in conn.rows if r["storage_path"] == minister_sp]
    assert len(remaining) == 1, "minister copy must remain intact"
    assert patched_oci == ["rag/personal/userA/z/policy.pdf"], "only personal OCI object must be deleted"


def test_delete_refuses_when_not_uploader(patched_pool, patched_oci):
    """A user who did not upload the doc gets back 0 (no rows touched)."""
    svc = patched_pool
    sp = "oci://hrsd-ai-documents/rag/public/userB/z/other.pdf"
    conn = FakeConn([
        make_chunk(sp, "public", uploaded_by="userB", filename="other.pdf"),
    ])

    deleted_count = asyncio.run(svc.delete_document(conn, user_id="userA", storage_path=sp))

    assert deleted_count == 0
    assert len(conn.rows) == 1, "non-owner must not be able to remove rows"
    assert patched_oci == [], "OCI must not be touched when caller is not the uploader"


# ── Start-chat URL contract test ──────────────────────────────────────────────


def test_document_id_round_trip():
    """The base64url document_id encoder/decoder must be symmetric so the
    Start Chat → consultation page link survives round-tripping."""
    from rag_assistant.documents_router import _decode_document_id

    storage_path = "oci://hrsd-ai-documents/rag/public/userA/abc/Report — Q1.pdf"
    import base64
    encoded = base64.urlsafe_b64encode(storage_path.encode()).decode().rstrip("=")
    decoded = _decode_document_id(encoded)
    assert decoded == storage_path
