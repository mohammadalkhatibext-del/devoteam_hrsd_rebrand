"""api.py
--------
REST API for the Scheduling Agent — FastAPI + uvicorn.

Endpoints
─────────
Agent (natural language)
  POST /schedulingagent/api/chat                        – send a message, get a reply
  POST /schedulingagent/api/clear-memory                – wipe active memory

Conversations
  GET  /schedulingagent/api/events                      – fetch Outlook calendar events for a date range
  GET  /schedulingagent/api/conversations               – list all archived conversations
  GET  /schedulingagent/api/conversations/active        – get the active (live) conversation
  POST /schedulingagent/api/conversations/archive       – archive active conv, start fresh
  GET  /schedulingagent/api/conversations/{id}          – get messages of a specific conv
  POST /schedulingagent/api/conversations/{id}/resume   – resume an archived conv as active
  DELETE /schedulingagent/api/conversations/{id}        – delete an archived conv

Direct Calendar (bypass agent, no LLM)
  GET    /schedulingagent/calendar/events               – list events in a time range
  POST   /schedulingagent/calendar/events               – create an event
  PATCH  /schedulingagent/calendar/events/{event_id}    – update an event
  DELETE /schedulingagent/calendar/events/{event_id}    – delete an event

Swagger UI → http://localhost:5001/schedulingagent/apidocs
"""

import json
import os
import datetime
import uuid
from typing import List, Optional

import uvicorn
from fastapi import FastAPI, APIRouter, HTTPException, Query, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, field_validator

from typing import Any as _OracleConn  # asyncpg replaced by oracledb

_AGENT_DIR = os.path.dirname(os.path.abspath(__file__))

from ai_scheduler.service import (  # noqa: E402
    run_agent,
    list_conversations,
    get_conversation_messages,
    get_active_conversation,
    delete_conversation,
)
from ai_scheduler.cohere_service_scheduler import calendar_service, RIYADH_TZ, RIYADH_TZINFO, _auth_state, _auth_state_lock, CalendarAuthRequiredError  # noqa: E402
from ai_scheduler.router import _resolve_contacts, _sanitize_event_title, _require_non_empty_event_title  # noqa: E402
from auth.dependencies import get_current_user  # noqa: E402
from db.pool import get_db  # noqa: E402


# ── App & router ──────────────────────────────────────────────────────────────
app = FastAPI(
    title="Scheduling Agent API",
    description=(
        "Natural-language calendar assistant powered by Cohere + Microsoft Graph.\n\n"
        "Send a message, receive a reply. "
        "Write operations ask for confirmation — send yes or no as the next message."
    ),
    version="1.0.0",
    docs_url="/schedulingagent/apidocs",
    redoc_url="/schedulingagent/redoc",
    openapi_url="/schedulingagent/apispec.json",
)

router = APIRouter(prefix="/schedulingagent")


# ── Request / Response models ─────────────────────────────────────────────────
class ChatRequest(BaseModel):
    message: str
    chat_id: Optional[str] = None   # omit to start a new conversation


class CreateEventRequest(BaseModel):
    summary: str
    start_time: str
    end_time: str
    description: Optional[str] = ""
    attendees: Optional[List[str]] = []
    location: Optional[str] = ""

    @field_validator("summary")
    @classmethod
    def _v_summary(cls, value):
        return _require_non_empty_event_title(value)


class UpdateEventRequest(BaseModel):
    summary: Optional[str] = None
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    description: Optional[str] = None
    attendees: Optional[List[str]] = None
    location: Optional[str] = None

    @field_validator("summary")
    @classmethod
    def _v_summary(cls, value):
        if value is None:
            return None
        return _require_non_empty_event_title(value)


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
        # Try to pull out just the body message
        try:
            import re
            match = re.search(r"'message':\s*'([^']+)'", raw)
            if match:
                return match.group(1)
        except Exception:
            pass
        return "The AI service returned an unexpected error. Please try again."
    return raw


def _riyadh_to_graph_dt(s: str) -> dict:
    """Convert a Riyadh-local ISO datetime string to a Graph API dateTime object."""
    s2 = s[:-1] if s.endswith("Z") else s
    dt = datetime.datetime.fromisoformat(s2)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=RIYADH_TZINFO)
    return {"dateTime": dt.isoformat(), "timeZone": RIYADH_TZ}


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
        reply, mutated = await run_agent(conn, user_id, chat_id, message)
        return _ok({"reply": reply, "chat_id": chat_id, "mutated": mutated})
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
            yield f"data: {json.dumps({'status': 'Checking calendar…'})}\n\n"
            reply, mutated = await run_agent(conn, user_id, chat_id, message)
            # LangGraph has no token-level stream API — emit the full reply as one token,
            # matching how orchestrator/service.py handles scheduler routing.
            yield f"data: {json.dumps({'token': reply})}\n\n"
            yield f"data: {json.dumps({'done': True, 'chat_id': chat_id, 'mutated': mutated})}\n\n"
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


# ── /api/auth/status ──────────────────────────────────────────────────────────
@router.get("/api/auth/status", tags=["Agent Chat"], summary="Microsoft Graph auth status")
async def auth_status(current_user: dict = Depends(get_current_user)):
    """
    Returns the current Microsoft Graph authentication state.
    Poll this after receiving a sign-in prompt to detect when authentication completes.

    States:
    - authenticated: true  → calendar access is ready, no action needed
    - pending: true        → device-code flow is in progress (user_code + verification_uri provided)
    - pending: false, authenticated: false → sign-in is required (next calendar request will trigger it)
    """
    with _auth_state_lock:
        state = dict(_auth_state)
    return _ok(state)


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


# ── /api/events ───────────────────────────────────────────────────────────────
@router.get("/api/events", tags=["Calendar"], summary="Get calendar events")
async def events_list(
    start: Optional[str] = Query(None, description="Start date (YYYY-MM-DD). Defaults to today."),
    end: Optional[str] = Query(None, description="End date inclusive (YYYY-MM-DD). Defaults to start + 31 days."),
    current_user: dict = Depends(get_current_user),
):
    """
    Returns events from the user's Outlook calendar within the given date range,
    normalized to the frontend shape.
    """
    import datetime as _dt

    start_str = start
    end_str   = end

    try:
        if start_str:
            start_date = _dt.date.fromisoformat(start_str)
        else:
            start_date = _dt.date.today()
        if end_str:
            end_date = _dt.date.fromisoformat(end_str)
        else:
            end_date = start_date + _dt.timedelta(days=31)
    except (ValueError, TypeError) as exc:
        _err(f"Invalid date format: {exc}")

    # Graph calendarView requires UTC datetimes. Convert Riyadh midnight boundaries to UTC.
    # Riyadh = UTC+3, so midnight Riyadh = 21:00 previous day UTC.
    _riyadh_tz = _dt.timezone(_dt.timedelta(hours=3))
    time_min = _dt.datetime(start_date.year, start_date.month, start_date.day,
                            0, 0, 0, tzinfo=_riyadh_tz).astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    time_max = _dt.datetime(end_date.year, end_date.month, end_date.day,
                            23, 59, 59, tzinfo=_riyadh_tz).astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    try:
        raw_events = calendar_service.list_events(
            timeMin=time_min,
            timeMax=time_max,
            maxResults=200,
        )
    except CalendarAuthRequiredError as exc:
        _err(f"Microsoft sign-in required. Visit {exc.verification_uri} and enter code {exc.user_code}", 401)
    except Exception as exc:
        _err(str(exc), 500)

    def _parse_dt(dt_str):
        """Return (date_str YYYY-MM-DD, time_str HH:MM) in Riyadh local time from a Graph dateTime string."""
        if not dt_str:
            return "", ""
        # Graph calendarView returns UTC datetimes (no Z suffix, no offset).
        # We must treat them as UTC and convert to Riyadh (UTC+3) before displaying.
        try:
            clean = dt_str[:19]  # "2026-04-07T09:00:00"
            dt = _dt.datetime.fromisoformat(clean).replace(tzinfo=_dt.timezone.utc)
            riyadh_tz = _dt.timezone(_dt.timedelta(hours=3))
            dt_riyadh = dt.astimezone(riyadh_tz)
            return dt_riyadh.strftime("%Y-%m-%d"), dt_riyadh.strftime("%H:%M")
        except ValueError:
            return dt_str[:10], ""

    normalized = []
    for ev in raw_events:
        start_info = ev.get("start", {})
        end_info   = ev.get("end", {})
        is_all_day = ev.get("isAllDay", False)

        if is_all_day:
            date_str  = start_info.get("date", "")[:10]
            time_str  = ""
            end_time  = ""
        else:
            date_str, time_str = _parse_dt(start_info.get("dateTime", ""))
            _,        end_time  = _parse_dt(end_info.get("dateTime", ""))

        attendees = [
            a.get("emailAddress", {}).get("name", "")
            for a in ev.get("attendees", [])
            if a.get("emailAddress", {}).get("name")
        ]

        normalized.append({
            "id":        ev.get("id", ""),
            "title":     ev.get("subject", "(No title)"),
            "date":      date_str,
            "time":      time_str,
            "endTime":   end_time,
            "type":      "meeting",
            "location":  (ev.get("location") or {}).get("displayName", ""),
            "attendees": attendees,
            "details":   (ev.get("body") or {}).get("content", ""),
            "isAllDay":  is_all_day,
        })

    return _ok(normalized)


# ── Direct Calendar Endpoints (/calendar/) ────────────────────────────────────
# These endpoints bypass the LLM agent entirely and call the Graph API directly.
# Path prefix /calendar/ is intentionally distinct from /api/ agent endpoints.


# ── GET /calendar/events ──────────────────────────────────────────────────────
@router.get("/calendar/events", tags=["Calendar Direct"], summary="List events (direct)")
async def calendar_events_list(
    timeMin: Optional[str] = Query(None, description="Start datetime ISO-8601. Defaults to start of today (Riyadh)."),
    timeMax: Optional[str] = Query(None, description="End datetime ISO-8601. Defaults to start of tomorrow (Riyadh)."),
    q: Optional[str] = Query(None, description="Free-text filter applied to title, description, and attendee names."),
    maxResults: int = Query(100, ge=1, le=999, description="Maximum number of events to return."),
    current_user: dict = Depends(get_current_user),
):
    """Directly queries Microsoft Graph — no LLM involved."""
    time_min = timeMin
    time_max = timeMax
    max_results = maxResults

    if not time_min or not time_max:
        now = datetime.datetime.now(RIYADH_TZINFO)
        today = now.replace(hour=0, minute=0, second=0, microsecond=0)
        tomorrow = today + datetime.timedelta(days=1)
        if not time_min:
            time_min = today.isoformat()
        if not time_max:
            time_max = tomorrow.isoformat()

    try:
        raw = calendar_service.list_events(
            timeMin=time_min,
            timeMax=time_max,
            maxResults=max_results,
            q=q,
        )
    except CalendarAuthRequiredError as exc:
        _err(f"Microsoft sign-in required. Visit {exc.verification_uri} and enter code {exc.user_code}", 401)
    except Exception as exc:
        _err(str(exc), 500)

    def _to_riyadh(val):
        if not val:
            return val
        try:
            dt = datetime.datetime.fromisoformat(val.replace('Z', '+00:00'))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=datetime.timezone.utc)
            return dt.astimezone(RIYADH_TZINFO).strftime("%Y-%m-%d %H:%M")
        except Exception:
            return val

    events = []
    for e in raw:
        start_obj = e.get('start', {})
        end_obj   = e.get('end', {})
        start_val = start_obj.get('dateTime', start_obj.get('date'))
        end_val   = end_obj.get('dateTime', end_obj.get('date'))
        events.append({
            "id":       e.get('id'),
            "summary":  e.get('subject', '(no title)'),
            "start":    _to_riyadh(start_val),
            "end":      _to_riyadh(end_val),
            "location": (e.get('location') or {}).get('displayName', ''),
            "isAllDay": e.get('isAllDay', False),
            "attendees": [
                a.get('emailAddress', {}).get('name', '')
                for a in e.get('attendees', [])
                if a.get('emailAddress', {}).get('name')
            ],
        })
    return _ok(events)


# ── POST /calendar/events ─────────────────────────────────────────────────────
@router.post("/calendar/events", tags=["Calendar Direct"], summary="Create event (direct)")
async def calendar_events_create(
    body: CreateEventRequest,
    current_user: dict = Depends(get_current_user),
):
    """Creates an Outlook Calendar event directly — no LLM or confirmation step."""
    if not body.summary.strip():
        _err("summary is required")
    if not body.start_time.strip():
        _err("start_time is required")
    if not body.end_time.strip():
        _err("end_time is required")

    attendee_list, unresolved = _resolve_contacts(body.attendees) if body.attendees else ([], [])

    event_body = {
        "subject": body.summary,
        "body": {"contentType": "Text", "content": body.description or body.summary},
        "start": {"dateTime": body.start_time, "timeZone": RIYADH_TZ},
        "end":   {"dateTime": body.end_time,   "timeZone": RIYADH_TZ},
    }
    if body.location:
        event_body["location"] = {"displayName": body.location}
    if attendee_list:
        event_body["attendees"] = [
            {"emailAddress": {"address": a["email"], "name": a["name"]}, "type": "required"}
            for a in attendee_list
        ]

    try:
        created = calendar_service.create_event(event_body)
    except Exception as exc:
        _err(str(exc), 500)

    result = {
        "id":      created.get("id"),
        "summary": body.summary,
        "webLink": created.get("webLink"),
        "start":   body.start_time,
        "end":     body.end_time,
    }
    if attendee_list:
        result["attendees"] = [a["email"] for a in attendee_list]
    if unresolved:
        result["warning"] = f"Could not resolve email for: {', '.join(unresolved)}"
    return _ok(result)


# ── PATCH /calendar/events/{event_id} ────────────────────────────────────────
@router.patch("/calendar/events/{event_id:path}", tags=["Calendar Direct"], summary="Update event (direct)")
async def calendar_events_update(
    event_id: str,
    body: UpdateEventRequest,
    current_user: dict = Depends(get_current_user),
):
    """Sends a PATCH to Microsoft Graph with only the supplied fields. All omitted fields are preserved."""
    patch = {}
    if body.summary is not None:
        patch["subject"] = _sanitize_event_title(body.summary)
    if body.description is not None:
        patch["body"] = {"contentType": "Text", "content": body.description}
    if body.start_time is not None:
        patch["start"] = _riyadh_to_graph_dt(body.start_time)
    if body.end_time is not None:
        patch["end"] = _riyadh_to_graph_dt(body.end_time)

    unresolved = []
    if body.attendees is not None:
        attendee_list, unresolved = _resolve_contacts(body.attendees)
        patch["attendees"] = [
            {"emailAddress": {"address": a["email"], "name": a["name"]}, "type": "required"}
            for a in attendee_list
        ]
    if body.location is not None:
        patch["location"] = {"displayName": body.location}

    if not patch:
        _err("No fields provided to update")

    try:
        updated = calendar_service.update_event(event_id, patch)
    except Exception as exc:
        _err(str(exc), 500)

    result = {
        "id":      updated.get("id", event_id),
        "summary": updated.get("subject"),
        "webLink": updated.get("webLink"),
        "start":   (updated.get("start") or {}).get("dateTime"),
        "end":     (updated.get("end") or {}).get("dateTime"),
    }
    if unresolved:
        result["warning"] = f"Could not resolve email for: {', '.join(unresolved)}"
    return _ok(result)


# ── DELETE /calendar/events/{event_id} ───────────────────────────────────────
@router.delete("/calendar/events/{event_id:path}", tags=["Calendar Direct"], summary="Delete event (direct)")
async def calendar_events_delete(
    event_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Permanently removes the event from Outlook Calendar — no LLM or confirmation step."""
    try:
        calendar_service.delete_event(event_id)
    except Exception as exc:
        _err(str(exc), 500)
    return _ok({"deleted": True, "id": event_id})


# ── Register router & entry point ─────────────────────────────────────────────
app.include_router(router)

if __name__ == "__main__":
    print("\n" + "=" * 60)
    print("  Scheduling Agent API")
    print("  Swagger UI  →  http://0.0.0.0:5001/schedulingagent/apidocs")
    print("=" * 60 + "\n")
    uvicorn.run("api:app", host="0.0.0.0", port=5001, reload=True)
