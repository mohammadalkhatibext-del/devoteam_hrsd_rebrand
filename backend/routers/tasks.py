"""Tasks CRUD router — stores tasks in Oracle DB.

Endpoints:
  GET    /tasks            — list tasks for date range
  POST   /tasks            — create a task
  PATCH  /tasks/{task_id}  — update a task
  DELETE /tasks/{task_id}  — soft-delete a task
  PATCH  /tasks/{task_id}/status — quick status update (board drag)
"""

import json
import re
import uuid
from datetime import date as _date
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, field_validator

from auth.dependencies import get_current_user
from db.pool import get_db, fetchall, fetchone, execute

router = APIRouter(prefix="/tasks", tags=["Tasks"])


# ── Validators ───────────────────────────────────────────────────────────────
# Tasks store dates / times as ISO strings in Oracle (DATE / VARCHAR2). The
# DB column type alone won't reject garbage like "not-a-date", so reject it
# at the API boundary before it ever reaches a parameterised INSERT.

_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

_VALID_PRIORITIES = {"high", "medium", "low"}
_VALID_STATUSES   = {"todo", "inprogress", "done"}


def _validate_iso_date(value: Optional[str], *, allow_empty: bool) -> Optional[str]:
    """YYYY-MM-DD, must be a real calendar date. None = "field not provided"."""
    if value is None:
        return None
    if value == "":
        if allow_empty:
            return ""
        raise ValueError("task_date must not be empty")
    try:
        _date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"Invalid date '{value}'. Expected YYYY-MM-DD.") from exc
    return value


def _validate_iso_time(value: Optional[str]) -> Optional[str]:
    """HH:MM 24-hour. None = "not provided"; "" = "clear the field" (update only)."""
    if value is None or value == "":
        return value
    if not _TIME_RE.match(value):
        raise ValueError(f"Invalid time '{value}'. Expected HH:MM (24-hour, 00:00–23:59).")
    return value


# ── Request / Response models ────────────────────────────────────────────────

class CreateTaskRequest(BaseModel):
    title: str
    description: Optional[str] = ""
    task_date: str                          # YYYY-MM-DD
    start_time: Optional[str] = None        # HH:MM 24h or null
    end_time: Optional[str] = None          # HH:MM 24h or null
    location: Optional[str] = ""
    priority: Optional[str] = "medium"      # high | medium | low
    status: Optional[str] = "todo"          # todo | inprogress | done

    @field_validator("task_date")
    @classmethod
    def _v_date(cls, v): return _validate_iso_date(v, allow_empty=False)

    @field_validator("start_time", "end_time")
    @classmethod
    def _v_time(cls, v): return _validate_iso_time(v)

    @field_validator("priority")
    @classmethod
    def _v_priority(cls, v):
        if v is None: return "medium"
        if v not in _VALID_PRIORITIES:
            raise ValueError(f"Invalid priority '{v}'. Expected one of {sorted(_VALID_PRIORITIES)}.")
        return v

    @field_validator("status")
    @classmethod
    def _v_status(cls, v):
        if v is None: return "todo"
        if v not in _VALID_STATUSES:
            raise ValueError(f"Invalid status '{v}'. Expected one of {sorted(_VALID_STATUSES)}.")
        return v


class UpdateTaskRequest(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    task_date: Optional[str] = None
    start_time: Optional[str] = None        # send "" to clear time
    end_time: Optional[str] = None
    location: Optional[str] = None
    priority: Optional[str] = None
    status: Optional[str] = None

    @field_validator("task_date")
    @classmethod
    def _v_date(cls, v): return _validate_iso_date(v, allow_empty=False)

    @field_validator("start_time", "end_time")
    @classmethod
    def _v_time(cls, v): return _validate_iso_time(v)

    @field_validator("priority")
    @classmethod
    def _v_priority(cls, v):
        if v is None: return None
        if v not in _VALID_PRIORITIES:
            raise ValueError(f"Invalid priority '{v}'. Expected one of {sorted(_VALID_PRIORITIES)}.")
        return v

    @field_validator("status")
    @classmethod
    def _v_status(cls, v):
        if v is None: return None
        if v not in _VALID_STATUSES:
            raise ValueError(f"Invalid status '{v}'. Expected one of {sorted(_VALID_STATUSES)}.")
        return v


class StatusUpdateRequest(BaseModel):
    status: str  # todo | inprogress | done

    @field_validator("status")
    @classmethod
    def _v_status(cls, v):
        if v not in _VALID_STATUSES:
            raise ValueError(f"Invalid status '{v}'. Expected one of {sorted(_VALID_STATUSES)}.")
        return v


# ── Helpers ──────────────────────────────────────────────────────────────────

def _ok(data):
    return {"status": "success", "data": data}


def _serialize_task(row: dict) -> dict:
    """Convert a DB row to the frontend task shape."""
    return {
        "id":          row["task_id"],
        "title":       row["title"],
        "description": row.get("description") or "",
        "date":        row["task_date"],
        "time":        row.get("start_time") or "",
        "endTime":     row.get("end_time") or "",
        "location":    row.get("location") or "",
        "priority":    row.get("priority") or "medium",
        "status":      row.get("status") or "todo",
        "details":     row.get("description") or "",
        "type":        "meeting",
    }


# ── GET /tasks ───────────────────────────────────────────────────────────────

@router.get("", summary="List tasks for a date range")
async def list_tasks(
    start: Optional[str] = None,
    end: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
    conn=Depends(get_db),
):
    user_id = current_user["user_id"]
    if start and end:
        rows = await fetchall(conn, """
            SELECT * FROM tasks
            WHERE user_id = :p_uid AND is_deleted = 0
              AND task_date >= :p_start AND task_date <= :p_end
            ORDER BY task_date, start_time NULLS LAST
        """, {"p_uid": user_id, "p_start": start, "p_end": end})
    else:
        rows = await fetchall(conn, """
            SELECT * FROM tasks
            WHERE user_id = :p_uid AND is_deleted = 0
            ORDER BY task_date, start_time NULLS LAST
        """, {"p_uid": user_id})

    return _ok([_serialize_task(r) for r in rows])


# ── POST /tasks ──────────────────────────────────────────────────────────────

@router.post("", summary="Create a task")
async def create_task(
    body: CreateTaskRequest,
    current_user: dict = Depends(get_current_user),
    conn=Depends(get_db),
):
    if not body.title.strip():
        raise HTTPException(status_code=400, detail="title is required")

    task_id = str(uuid.uuid4())
    user_id = current_user["user_id"]

    p_start = body.start_time if body.start_time else None
    p_end = body.end_time if body.end_time else None

    await execute(conn, """
        INSERT INTO tasks
            (task_id, user_id, title, description, task_date,
             start_time, end_time, location, priority, status)
        VALUES
            (:p_id, :p_uid, :p_title, :p_desc, :p_date,
             :p_start, :p_end, :p_loc, :p_pri, :p_status)
    """, {
        "p_id":     task_id,
        "p_uid":    user_id,
        "p_title":  body.title.strip(),
        "p_desc":   (body.description or "").strip(),
        "p_date":   body.task_date,
        "p_start":  p_start,
        "p_end":    p_end,
        "p_loc":    (body.location or "").strip(),
        "p_pri":    body.priority or "medium",
        "p_status": body.status or "todo",
    })

    return _ok({
        "id": task_id,
        "title": body.title.strip(),
        "date": body.task_date,
    })


# ── PATCH /tasks/{task_id} ───────────────────────────────────────────────────

@router.patch("/{task_id}", summary="Update a task")
async def update_task(
    task_id: str,
    body: UpdateTaskRequest,
    current_user: dict = Depends(get_current_user),
    conn=Depends(get_db),
):
    user_id = current_user["user_id"]

    # Build SET clause dynamically
    sets = []
    params = {"p_tid": task_id, "p_uid": user_id}

    if body.title is not None:
        sets.append("title = :p_title")
        params["p_title"] = body.title.strip()
    if body.description is not None:
        sets.append("description = :p_desc")
        params["p_desc"] = body.description.strip()
    if body.task_date is not None:
        sets.append("task_date = :p_date")
        params["p_date"] = body.task_date
    if body.start_time is not None:
        sets.append("start_time = :p_start")
        params["p_start"] = body.start_time if body.start_time else None
    if body.end_time is not None:
        sets.append("end_time = :p_end")
        params["p_end"] = body.end_time if body.end_time else None
    if body.location is not None:
        sets.append("location = :p_loc")
        params["p_loc"] = body.location.strip()
    if body.priority is not None:
        sets.append("priority = :p_pri")
        params["p_pri"] = body.priority
    if body.status is not None:
        sets.append("status = :p_status")
        params["p_status"] = body.status

    if not sets:
        raise HTTPException(status_code=400, detail="No fields to update")

    sets.append("updated_at = SYSTIMESTAMP")
    set_clause = ", ".join(sets)

    affected = await execute(conn, f"""
        UPDATE tasks SET {set_clause}
        WHERE task_id = :p_tid AND user_id = :p_uid AND is_deleted = 0
    """, params)

    if affected == 0:
        raise HTTPException(status_code=404, detail="Task not found")

    return _ok({"id": task_id, "updated": True})


# ── PATCH /tasks/{task_id}/status ────────────────────────────────────────────

@router.patch("/{task_id}/status", summary="Update task status (board drag)")
async def update_task_status(
    task_id: str,
    body: StatusUpdateRequest,
    current_user: dict = Depends(get_current_user),
    conn=Depends(get_db),
):
    if body.status not in ("todo", "inprogress", "done"):
        raise HTTPException(status_code=400, detail="Invalid status")

    user_id = current_user["user_id"]
    affected = await execute(conn, """
        UPDATE tasks SET status = :p_status, updated_at = SYSTIMESTAMP
        WHERE task_id = :p_tid AND user_id = :p_uid AND is_deleted = 0
    """, {"p_status": body.status, "p_tid": task_id, "p_uid": user_id})

    if affected == 0:
        raise HTTPException(status_code=404, detail="Task not found")

    return _ok({"id": task_id, "status": body.status})


# ── DELETE /tasks/{task_id} ──────────────────────────────────────────────────

@router.delete("/{task_id}", summary="Soft-delete a task")
async def delete_task(
    task_id: str,
    current_user: dict = Depends(get_current_user),
    conn=Depends(get_db),
):
    user_id = current_user["user_id"]
    affected = await execute(conn, """
        UPDATE tasks SET is_deleted = 1, updated_at = SYSTIMESTAMP
        WHERE task_id = :p_tid AND user_id = :p_uid AND is_deleted = 0
    """, {"p_tid": task_id, "p_uid": user_id})

    if affected == 0:
        raise HTTPException(status_code=404, detail="Task not found")

    return _ok({"deleted": True, "id": task_id})
