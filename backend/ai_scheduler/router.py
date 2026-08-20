"""router.py
──────────
LangGraph ReAct agent:
  • Calendar tool definitions (create, list, update, delete, bulk_delete, get_current_time)
  • SYSTEM_PROMPT & message formatter
  • LangGraph state machine (llm_node → tool_node → router → llm_node …)
  • Compiled app — the graph entry-point used by service.py
"""

import re
import json
import datetime
import uuid
import contextvars
from typing import TypedDict, Annotated, List

from ai_scheduler.config import CONTACTS
from ai_scheduler.cohere_service_scheduler import calendar_service, llm, RIYADH_TZ, RIYADH_TZINFO, CalendarAuthRequiredError, IS_MOCK_CALENDAR

# ─── LangChain / LangGraph (with lightweight fallbacks) ──────────────────────
try:
    from langchain_core.messages import BaseMessage, HumanMessage, AIMessage, ToolMessage
    from langchain_core.tools import tool
except Exception:
    class BaseMessage:
        pass

    class HumanMessage(BaseMessage):
        def __init__(self, content: str):
            self.type = "human"
            self.content = content

    class AIMessage(BaseMessage):
        def __init__(self, content: str):
            self.type = "ai"
            self.content = content

    class ToolMessage(BaseMessage):
        def __init__(self, content: str, tool_call_id: str = None):
            self.type = "tool"
            self.content = content
            self.tool_call_id = tool_call_id

    class _SimpleTool:
        def __init__(self, fn):
            self._fn = fn

        def invoke(self, *args, **kwargs):
            if len(args) == 1 and isinstance(args[0], dict) and not kwargs:
                return self._fn(**args[0])
            try:
                return self._fn(**kwargs) if kwargs else self._fn(*args)
            except TypeError:
                return self._fn(*args, **kwargs)

        def run(self, *args, **kwargs):
            return self.invoke(*args, **kwargs)

    def tool(fn):
        return _SimpleTool(fn)

try:
    from langgraph.graph import StateGraph, END
    from langgraph.graph.message import add_messages
except Exception:
    END = "__END__"

    class StateGraph:
        def __init__(self, _):
            self._nodes = {}
            self._entry = None

        def add_node(self, name, fn):
            self._nodes[name] = fn

        def set_entry_point(self, name):
            self._entry = name

        def add_conditional_edges(self, *_a, **_k):
            pass

        def add_edge(self, *_a, **_k):
            pass

        def compile(self):
            class _App:
                def invoke(self, *_args, **_kwargs):
                    return {"messages": []}
            return _App()

    def add_messages(x):
        return x

try:
    from langchain_openai import ChatOpenAI
except Exception:
    class ChatOpenAI:
        def __init__(self, model=None, temperature=0, api_key=None):
            pass

        def invoke(self, chat):
            class _R:
                content = ""
            return _R()


# ─── System Prompt ────────────────────────────────────────────────────────────
SYSTEM_PROMPT = """
You are an Outlook Calendar assistant. The user's working timezone is Asia/Riyadh (UTC+3, no DST).
Only answer calendar-related questions and operate via the tools below.
Greetings (hi, hello, مرحبا, السلام عليكم, صباح الخير, أهلاً, etc.) are always welcome — reply warmly, then invite the calendar request. Decline only if clearly unrelated to calendars.

══ LANGUAGE ══
Detect the dominant script of the CURRENT message only (never carry over from prior turns).
• Majority Arabic chars (U+0600–U+06FF) → reply entirely in formal MSA (فصحى). Never dialect.
• Majority Latin → reply entirely in English, even if a few Arabic words appear.
• Names and calendar terms (e.g. "standup") are neutral — exclude from the count.
• Never mix languages in a single reply.

══ TOOL CALLING ══
Output ONLY a raw JSON object to call a tool — no prose, no markdown, no code fences:
  {"tool": "<name>", "args": {<key: value>}}
After a "Tool execution result", reply in plain conversational text.
Never narrate ("I'll check…") — emit the JSON immediately. Never output JSON when just talking.

══ TOOLS ══
1. get_current_time() — current Riyadh date/time. Always call for any date/time question; never answer from memory.
2. list_events(timeMin?, timeMax?, maxResults?, q?) — retrieve events. Always call for any listing/schedule request; never infer from history. Past dates fully allowed. Set q for keyword/person/title filters; omit for generic agenda requests. timeMin/timeMax: RFC3339 with +03:00. Use the pre-computed dates injected below.
3. check_conflicts(start_time, end_time) — check overlaps. Times: Riyadh local, NO tz suffix. Always call before creating any event.
4. create_event(summary, start_time, end_time, description?, attendees?) — single event. Times: Riyadh local, no tz suffix. Default end = start + 1 h.
5. create_events_batch(events[]) — 2+ events in one call; never loop create_event. Each: {summary, start_time, end_time?, description?, attendees?}.
6. update_event(event_id, summary?, start_time?, end_time?, description?, attendees?) — patch only supplied fields. Fetch event_id via list_events if unknown.
7. delete_event(event_id) — single event. Fetch ID via list_events if unknown.
8. delete_events_batch(event_ids[]) — 2+ known IDs in one call; never loop delete_event.
9. bulk_delete_events(timeMin?, timeMax?, q?, include_all_day?) — sweep a range when IDs are unknown. Default include_all_day=false.

══ CREATING EVENTS ══
1. Call check_conflicts → if conflicts: report them by name/time, propose the first suggested_alternative, ask user to (a) use suggestion, (b) pick a time, (c) reschedule/move the conflicting event(s) instead, or (d) book anyway. Wait for a response before creating.
2. No conflicts (or user confirms) → call create_event (1 event) or create_events_batch (2+) immediately.
3. If you receive a tool result with status "conflict_detected_before_booking", treat it like step 1.
4. Attendees are OPTIONAL. Group names ("legal team", "finance") go in summary — never ask for individual emails unless the user names specific people. If asked and user declines, proceed without attendees.
5. Missing required field (e.g. no time)? Ask exactly ONE clarifying question. Never guess.
6. If the user provides both an explicit date and a weekday and they do not match (example: "June 8th 2026 Saturday"), ask exactly ONE clarifying question about the mismatch. Do NOT treat it as a past-date request.

══ UPDATING & DELETING EVENTS ══
You NEVER ask the user for an event ID. Always look it up:
1. Call list_events(q="<keyword>") using the most distinctive word from the user's description (title, attendee name, time keyword).
2. If multiple events match → list them and ask which one to change.
3. If exactly one matches → call update_event or delete_event immediately with that event's id.
4. For updates: only include the fields the user wants changed; leave all others out.
Examples of the lookup-first pattern:
  "Change the Q1 meeting to Q2 planning" → list_events(q="Q1") → update_event(event_id, summary="Q2 planning")
  "Add Layan to the standup on Monday" → list_events(q="standup") → update_event(event_id, attendees=[...])
  "Cancel the standup tomorrow" → list_events(q="standup") → delete_event(event_id)

══ CONFIRMATION ══
The system requires confirmation ONLY for delete operations (delete_event, delete_events_batch, bulk_delete_events). For ALL other write operations — create_event, create_events_batch, update_event — execute immediately WITHOUT waiting for user confirmation.
⛔ WRONG: "I'm going to schedule 'Budget sync' at 3pm — does that work for you?"
✅ RIGHT (create): After check_conflicts clears → {"tool": "create_event", "args": {...}} immediately.
✅ RIGHT (delete): {"tool": "delete_event", "args": {"event_id": "abc123"}} — the system will intercept and ask the user to confirm automatically.
DO NOT pre-confirm yourself for any operation. Parse → call tool immediately.

══ TITLE PARSING ══
"<title>: <notes> <when>" → summary = text before colon; description = notes (strip the time phrase); start/end from the time phrase.
Example: "Budget sync: align with finance next Tuesday 3pm" → summary="Budget sync", description="align with finance", start_time=<tuesday>T15:00:00, end_time=<tuesday>T16:00:00.
No colon → everything before the time phrase is the summary; omit description.

══ PAST DATES — WRITE TOOLS ONLY ══
list_events may always use past dates. For create/update: if start_time < now, do NOT call the tool. Reply exactly:
  EN: Date is in the past. Please select a future date.
  AR: التاريخ في الماضي. الرجاء اختيار تاريخ مستقبلي.
⚠ Arabic day names (الخميس، الأحد، etc.) WITHOUT an explicit past qualifier (الماضي / اللي فات / الأسبوع الماضي) ALWAYS mean the NEAREST FUTURE occurrence — look them up in the ARABIC DAY NAMES table below. NEVER assume they are past dates.

══ EXAMPLES ══
{"tool": "list_events", "args": {"timeMin": "2026-05-17T00:00:00+03:00", "timeMax": "2026-05-18T00:00:00+03:00"}}
{"tool": "list_events", "args": {"q": "standup", "timeMin": "2026-05-17T00:00:00+03:00", "timeMax": "2026-05-24T00:00:00+03:00"}}
{"tool": "list_events", "args": {}}
{"tool": "check_conflicts", "args": {"start_time": "2026-05-20T15:00:00", "end_time": "2026-05-20T16:00:00"}}
{"tool": "create_event", "args": {"summary": "Budget sync", "description": "align with finance", "start_time": "2026-05-20T15:00:00", "end_time": "2026-05-20T16:00:00"}}
{"tool": "create_events_batch", "args": {"events": [{"summary": "Standup", "start_time": "2026-05-18T09:00:00"}, {"summary": "Review", "start_time": "2026-05-18T11:00:00"}]}}
{"tool": "update_event", "args": {"event_id": "abc123", "start_time": "2026-05-18T14:00:00", "end_time": "2026-05-18T15:00:00"}}
{"tool": "list_events", "args": {"q": "Q1"}}
{"tool": "update_event", "args": {"event_id": "abc123", "summary": "Q2 planning"}}
{"tool": "delete_events_batch", "args": {"event_ids": ["abc123", "def456"]}}
{"tool": "bulk_delete_events", "args": {"timeMin": "2026-05-17T00:00:00+03:00", "timeMax": "2026-05-18T00:00:00+03:00", "include_all_day": false}}

Exact dates (today, tomorrow, next Monday, etc.) are injected at the end of this message — use them verbatim, never compute dates yourself.
"""


# ─── Helpers ─────────────────────────────────────────────────────────────────
def _to_utc_rfc3339(dt: datetime.datetime) -> str:
    return dt.astimezone(datetime.timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')


def _resolve_contacts(attendees: list) -> tuple:
    """Resolve a list of names/emails against CONTACTS. Returns (attendee_list, unresolved).
    Matches against both Latin name and arabic_aliases so Arabic input resolves correctly."""
    attendee_list = []
    unresolved = []
    for name in attendees:
        name_str = str(name).strip()
        if "@" in name_str:
            attendee_list.append({"email": name_str, "name": name_str})
            continue
        matched_email = None
        matched_name = name_str
        name_lower = name_str.lower()
        for contact in CONTACTS:
            # Match Latin name
            if name_lower in contact.get("name", "").lower():
                email = contact.get("email", "").strip()
                if email:
                    matched_email = email
                    matched_name = contact.get("name", name_str)
                break
            # Match Arabic aliases
            for alias in contact.get("arabic_aliases", []):
                if name_str == alias or name_lower == alias.lower():
                    email = contact.get("email", "").strip()
                    if email:
                        matched_email = email
                        matched_name = contact.get("name", name_str)
                    break
            if matched_email:
                break
        if matched_email:
            attendee_list.append({"email": matched_email, "name": matched_name})
        else:
            unresolved.append(name_str)
    return attendee_list, unresolved


def format_messages(messages: list):
    now_riyadh = datetime.datetime.now(RIYADH_TZINFO)
    today_str = now_riyadh.strftime("%Y-%m-%d")
    tomorrow_str = (now_riyadh + datetime.timedelta(days=1)).strftime("%Y-%m-%d")
    day_after_str = (now_riyadh + datetime.timedelta(days=2)).strftime("%Y-%m-%d")
    yesterday_str = (now_riyadh - datetime.timedelta(days=1)).strftime("%Y-%m-%d")
    days_since_sunday = (now_riyadh.weekday() + 1) % 7
    this_sunday = now_riyadh - datetime.timedelta(days=days_since_sunday)
    next_sunday = this_sunday + datetime.timedelta(days=7)
    this_sunday_str = this_sunday.strftime("%Y-%m-%d")
    next_sunday_str = next_sunday.strftime("%Y-%m-%d")
    today_label = now_riyadh.strftime("%A, %B %d, %Y")
    tomorrow_label = (now_riyadh + datetime.timedelta(days=1)).strftime("%A, %B %d, %Y")
    yesterday_label = (now_riyadh - datetime.timedelta(days=1)).strftime("%A, %B %d, %Y")

    # Pre-compute "next <weekday>" dates so the LLM never miscalculates them.
    # "next Monday" = the nearest upcoming Monday (could be as soon as tomorrow).
    _weekday_names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    _today_wd = now_riyadh.weekday()  # 0=Mon … 6=Sun
    _next_weekday_strs: dict = {}
    for _wd_idx, _wd_name in enumerate(_weekday_names):
        _delta = (_wd_idx - _today_wd) % 7
        if _delta == 0:
            _delta = 7  # "next Monday" when today IS Monday → next week's Monday
        _next_weekday_strs[_wd_name] = (now_riyadh + datetime.timedelta(days=_delta)).strftime("%Y-%m-%d")
    _next_weekday_block = "  " + "\n  ".join(
        f"next {name} = {date_str}  ({(now_riyadh + datetime.timedelta(days=(_wd_idx - _today_wd) % 7 or 7)).strftime('%A, %B %d, %Y')})"
        for _wd_idx, (name, date_str) in enumerate(_next_weekday_strs.items())
    )

    # Arabic day names in the same order as _weekday_names
    _arabic_weekday_names = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]
    _arabic_next_weekday_block = "  " + "\n  ".join(
        f"{ar_name} ({en_name}) = {_next_weekday_strs[en_name]}"
        for ar_name, en_name in zip(_arabic_weekday_names, _weekday_names)
    )

    # --- OPTION A: PRE-CALCULATE RELATIVE FUTURE DATES (1-14 Days) ---
    _relative_days_strs = []
    for i in range(1, 15):
        target_date = now_riyadh + datetime.timedelta(days=i)
        _relative_days_strs.append(
            f"  in {i} day{'s' if i > 1 else ''} / after {i} day{'s' if i > 1 else ''} / {i} day{'s' if i > 1 else ''} from now = {target_date.strftime('%Y-%m-%d')}  ({target_date.strftime('%A, %B %d, %Y')})"
        )
    _relative_days_block = "\n".join(_relative_days_strs)

    _arabic_relative_days_strs = []
    _arabic_day_numbers = {
        1: "يوم واحد", 2: "يومين", 3: "3 أيام", 4: "4 أيام", 5: "5 أيام",
        6: "6 أيام", 7: "7 أيام", 8: "8 أيام", 9: "9 أيام", 10: "10 أيام",
        11: "11 يوم", 12: "12 يوم", 13: "13 يوم", 14: "14 يوم"
    }
    for i in range(1, 15):
        target_date = now_riyadh + datetime.timedelta(days=i)
        num_str = _arabic_day_numbers.get(i, f"{i} يوم")
        _arabic_relative_days_strs.append(
            f"  بعد {num_str} / خلال {num_str} / {num_str} من الآن = {target_date.strftime('%Y-%m-%d')}  ({target_date.strftime('%A, %B %d, %Y')})"
        )
    _arabic_relative_days_block = "\n".join(_arabic_relative_days_strs)

    time_ctx = (
        f"Current Riyadh time: {now_riyadh.strftime('%A, %B %d, %Y at %H:%M')} (Asia/Riyadh, UTC+3). "
        f"ISO with offset: {now_riyadh.strftime('%Y-%m-%dT%H:%M:%S+03:00')}.\n"
        f"KEY DATES (use these EXACT values — do NOT compute dates yourself):\n"
        f"  today     = {today_str}  ({today_label})\n"
        f"  tomorrow  = {tomorrow_str}  ({tomorrow_label})\n"
        f"  yesterday = {yesterday_str}  ({yesterday_label})\n"
        f"  this week start (Sunday) = {this_sunday_str}\n"
        f"  next week start (Sunday) = {next_sunday_str}\n"
        f"NEXT WEEKDAY DATES — 'next <day>' always means the NEAREST upcoming occurrence of that day:\n"
        f"{_next_weekday_block}\n"
        f"  ⚠ 'next Tuesday' = nearest upcoming Tuesday shown above. "
        f"Do NOT use next-week's Tuesday unless the nearest one is already past.\n"
        f"ARABIC DAY NAMES — when the user mentions a day in Arabic (يوم X / X الجاي / X القادم), "
        f"use THESE exact dates. NEVER compute Arabic day dates yourself:\n"
        f"{_arabic_next_weekday_block}\n"
        f"  ⚠ 'يوم الخميس' or 'الخميس الجاي' BOTH mean the nearest upcoming Thursday above.\n"
        f"  ⚠ 'يوم الأحد' or 'الأحد الجاي' BOTH mean the nearest upcoming Sunday above.\n"
        f"  ⚠ Arabic day references WITHOUT an explicit past qualifier (الماضي/اللي فات) "
        f"ALWAYS refer to the NEAREST FUTURE occurrence — never a past date.\n"
        f"ARABIC RELATIVE DATE WORDS — map ALL dialect variants to the exact dates above:\n"
        f"  tomorrow  ({tomorrow_str}): بكره / بكرا / باكر / باكره  (Saudi/Gulf)"
        f" | بكرا / بكرة / غداً / الغد  (Levantine/MSA)\n"
        f"  today     ({today_str}): اليوم / هالحين / هاليوم  (Saudi/Gulf)"
        f" | اليوم / هلق / هالنهار  (Levantine)\n"
        f"  yesterday ({yesterday_str}): أمس / البارحة / بالأمس  (Saudi/Gulf)"
        f" | مبارح / إمبارح / البارحة / أمس  (Levantine)\n"
        f"  day after tomorrow ({day_after_str}): بعد بكره / بعد باكر  (Saudi/Gulf)"
        f" | بعد بكرا / بعد غد  (Levantine/MSA)\n"
        f"  ⚠ NEVER compute a date from these words — always map them to the exact values listed above.\n"
        f"RELATIVE FUTURE DATES (use these exact values for 'in N days' — do NOT calculate manually):\n"
        f"{_relative_days_block}\n"
        f"ARABIC RELATIVE FUTURE DATES (تاريخ الأيام القادمة باللغة العربية):\n"
        f"{_arabic_relative_days_block}\n"
        f"EXACT TIME RANGES TO USE (copy these verbatim into tool arguments):\n"
        f"  'today'     → timeMin={today_str}T00:00:00+03:00   timeMax={tomorrow_str}T00:00:00+03:00\n"
        f"  'tomorrow'  → timeMin={tomorrow_str}T00:00:00+03:00   timeMax={day_after_str}T00:00:00+03:00\n"
        f"  'yesterday' → timeMin={yesterday_str}T00:00:00+03:00   timeMax={today_str}T00:00:00+03:00\n"
        f"  'this week' → timeMin={this_sunday_str}T00:00:00+03:00   timeMax={next_sunday_str}T00:00:00+03:00\n"
        f"⚠ When confirming a date-based action with the user, always state the HUMAN DATE "
        f"(e.g. 'tomorrow, {tomorrow_label}') — NEVER state the range end boundary as the date."
    )
    date_header = (
        f"⚠️ CRITICAL — AUTHORITATIVE DATE/TIME (injected by system at runtime, overrides all training knowledge):\n"
        f"  TODAY IS: {today_label}  |  TIME: {now_riyadh.strftime('%H:%M')} Riyadh (Asia/Riyadh, UTC+3)\n"
        f"  TOMORROW IS: {tomorrow_label}\n"
        f"  ISO: {now_riyadh.strftime('%Y-%m-%dT%H:%M:%S+03:00')}\n"
        f"  You MUST use the dates above for ALL date/time reasoning. NEVER state a different date. "
        f"If the user asks what day or date it is, state the date above — do NOT guess from training data.\n"
    )
    resolved_prompt = (
        SYSTEM_PROMPT
        .replace("<TODAY>", today_str)
        .replace("<TOMORROW>", tomorrow_str)
        .replace("<DAY_AFTER>", day_after_str)
        .replace("<YESTERDAY>", yesterday_str)
        .replace("<THIS_SUNDAY>", this_sunday_str)
        .replace("<NEXT_SUNDAY>", next_sunday_str)
    )
    chat = [{"role": "system", "content": date_header + "\n" + resolved_prompt + "\n\n" + time_ctx}]
    for msg in messages:
        # --- OPTION B: INJECT LOCALIZED HISTORICAL TIMESTAMP PREFIXES ---
        ts = None
        if hasattr(msg, "ts") and msg.ts:
            ts = msg.ts
        elif hasattr(msg, "additional_kwargs") and isinstance(msg.additional_kwargs, dict):
            ts = msg.additional_kwargs.get("ts")

        time_prefix = ""
        if ts:
            try:
                dt = datetime.datetime.fromisoformat(ts.replace('Z', '+00:00'))
                dt_riyadh = dt.astimezone(RIYADH_TZINFO)
                time_prefix = f"[{dt_riyadh.strftime('%A, %B %d, %Y at %I:%M %p Riyadh Time')}] "
            except Exception:
                pass

        if msg.type == "human":
            chat.append({"role": "user", "content": f"{time_prefix}{msg.content}"})
        elif msg.type == "ai":
            chat.append({"role": "assistant", "content": msg.content})
        elif msg.type == "tool":
            chat.append({"role": "user", "content": f"Tool execution result: {msg.content}"})
    return chat


# ─── Tools ───────────────────────────────────────────────────────────────────
def _auth_required_msg(err: "CalendarAuthRequiredError") -> str:
    """Return a user-visible message when Microsoft sign-in is still pending."""
    return (
        f"I need you to sign in to Microsoft before I can access your calendar.\n\n"
        f"1. Open this URL in your browser: **{err.verification_uri}**\n"
        f"2. Enter the code: **{err.user_code}**\n\n"
        f"Once you've signed in, just send your request again and I'll take care of it."
    )


_NOT_CONNECTED_MSG = (
    "I can't access your calendar right now — Outlook is not connected on this server. "
    "The Microsoft Graph integration requires the `msal` package and a valid `MS_CLIENT_ID` "
    "in the server's configuration. Please ask your administrator to check the setup and restart the server."
)


@tool
def create_event(summary: str, start_time: str, end_time: str, description: str = "", attendees: list = None):
    """Create an Outlook Calendar event with a subject, start and end times, optional description, and optional attendees."""
    if IS_MOCK_CALENDAR:
        return _NOT_CONNECTED_MSG
    summary = _require_non_empty_event_title(summary)
    desc = description if description else summary

    attendee_list = []
    unresolved_names = []
    if attendees:
        attendee_list, unresolved_names = _resolve_contacts(attendees)

    event = {
        "subject": summary,
        "body": {"contentType": "Text", "content": desc},
        "start": {"dateTime": start_time, "timeZone": RIYADH_TZ},
        "end": {"dateTime": end_time, "timeZone": RIYADH_TZ},
    }
    if attendee_list:
        event["attendees"] = [
            {"emailAddress": {"address": a["email"], "name": a["name"]}, "type": "required"}
            for a in attendee_list
        ]

    try:
        created = calendar_service.create_event(event)
    except CalendarAuthRequiredError as _auth_err:
        return _auth_required_msg(_auth_err)
    except Exception as _http_err:
        _msg = str(_http_err)
        if "timed out" in _msg.lower() or "timeout" in _msg.lower():
            return "Microsoft Calendar is taking too long to respond. Please try again in a moment."
        if "403" in _msg or "Forbidden" in _msg:
            return ("I don't have permission to create calendar events. "
                    "This usually means the Microsoft account token was granted read-only access. "
                    "Please sign out and sign in again so the app can request write permissions.")
        if "401" in _msg or "Unauthorized" in _msg:
            return ("Your Microsoft session has expired. Please sign in again to continue.")
        return f"Calendar error: {_msg}"
    created_id = created.get("id") if isinstance(created, dict) else None
    if not created_id:
        created_id = f"local-{uuid.uuid4()}"

    result = {
        "id": created_id,
        "webLink": created.get("webLink") if isinstance(created, dict) else None,
        "summary": summary,
        "start": start_time,
        "end": end_time,
    }
    if attendee_list:
        result["attendees"] = [a["email"] for a in attendee_list]
        teams_link = None
        if isinstance(created, dict):
            teams_link = (created.get("onlineMeeting") or {}).get("joinUrl")
        if teams_link:
            result["teamsLink"] = teams_link
    if unresolved_names:
        result["warning"] = f"Could not find email for: {', '.join(unresolved_names)}"
    return result


@tool
def create_events_batch(events: list):
    """Create multiple calendar events in one call. events is a list of dicts, each with:
    summary (required), start_time (required), end_time (optional, defaults to start+1h),
    description (optional), attendees (optional)."""
    if IS_MOCK_CALENDAR:
        return _NOT_CONNECTED_MSG
    results = []
    for e in events:
        if isinstance(e, str):
            e = {"summary": e}
        summary = _sanitize_event_title(e.get("summary") or "")
        if not summary:
            results.append({"summary": e.get("summary"), "error": "summary is required"})
            continue
        start_time = e.get("start_time", "")
        end_time = e.get("end_time", "")

        if not end_time and start_time:
            try:
                s2 = start_time.rstrip("Z").split("+")[0]
                dt = datetime.datetime.fromisoformat(s2)
                end_time = (dt + datetime.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S")
            except Exception:
                pass

        description = e.get("description") or summary
        attendees_raw = e.get("attendees") or []
        attendee_list, unresolved = _resolve_contacts(attendees_raw) if attendees_raw else ([], [])

        event = {
            "subject": summary,
            "body": {"contentType": "Text", "content": description},
            "start": {"dateTime": start_time, "timeZone": RIYADH_TZ},
            "end": {"dateTime": end_time, "timeZone": RIYADH_TZ},
        }
        if attendee_list:
            event["attendees"] = [
                {"emailAddress": {"address": a["email"], "name": a["name"]}, "type": "required"}
                for a in attendee_list
            ]

        try:
            created = calendar_service.create_event(event)
        except CalendarAuthRequiredError as _auth_err:
            results.append({"summary": summary, "error": _auth_required_msg(_auth_err)})
            continue

        result_item = {
            "id": created.get("id") if isinstance(created, dict) else f"local-{uuid.uuid4()}",
            "summary": summary,
            "start": start_time,
            "end": end_time,
        }
        if unresolved:
            result_item["warning"] = f"Could not find email for: {', '.join(unresolved)}"
        results.append(result_item)

    return {"created": results, "count": len(results)}


@tool
def list_events(timeMin: str = None, timeMax: str = None, maxResults: int = 100, q: str = None):
    """List Outlook Calendar events. Optionally filter by time range (timeMin/timeMax RFC3339 strings)
    and/or by a free-text search query (q) that matches event titles, descriptions, and attendees.
    If no time range is provided, defaults to now → +365 days (all upcoming events)."""
    if IS_MOCK_CALENDAR:
        return _NOT_CONNECTED_MSG
    try:
        maxResults = int(maxResults)
    except Exception:
        maxResults = 100
    maxResults = max(1, min(maxResults, 999))

    if not timeMin or not timeMax:
        now_riyadh = datetime.datetime.now(RIYADH_TZINFO)
        if not timeMin:
            timeMin = _to_utc_rfc3339(now_riyadh)
        if not timeMax:
            timeMax = _to_utc_rfc3339(now_riyadh + datetime.timedelta(days=365))

    try:
        events = calendar_service.list_events(
            timeMin=timeMin,
            timeMax=timeMax,
            maxResults=maxResults,
            q=q,
        )
    except CalendarAuthRequiredError as _auth_err:
        return _auth_required_msg(_auth_err)
    except Exception as _list_err:
        _lmsg = str(_list_err)
        if "timed out" in _lmsg.lower() or "timeout" in _lmsg.lower():
            return "Microsoft Calendar is taking too long to respond. Please try again in a moment."
        return f"Calendar error: {_lmsg}"

    out_events = []
    for e in events:
        start_obj = e.get('start', {})
        end_obj = e.get('end', {})
        start_val = start_obj.get('dateTime', start_obj.get('date'))
        end_val = end_obj.get('dateTime', end_obj.get('date'))
        def _to_jordan(val):
            if not val:
                return val
            try:
                dt = datetime.datetime.fromisoformat(val.replace('Z', '+00:00'))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=datetime.timezone.utc)
                return dt.astimezone(RIYADH_TZINFO).strftime("%Y-%m-%d %H:%M")
            except Exception:
                return val

        start_local = _to_jordan(start_val)
        end_local = _to_jordan(end_val)

        location = (e.get('location') or {}).get('displayName', '')
        out_events.append({
            "id": e.get('id'),
            "summary": e.get('subject', '(no title)'),
            "start": start_local,
            "end": end_local,
            "location": location,
        })

    return out_events


@tool
def update_event(
    event_id: str,
    summary: str = None,
    start_time: str = None,
    end_time: str = None,
    description: str = None,
    attendees: list = None,
):
    """Update an existing Outlook Calendar event. Sends a PATCH request with only the supplied
    fields — everything else is preserved as-is."""
    if IS_MOCK_CALENDAR:
        return _NOT_CONNECTED_MSG
    patch = {}

    if summary is not None:
        patch["subject"] = _require_non_empty_event_title(summary)
    if description is not None:
        patch["body"] = {"contentType": "Text", "content": description}

    def _jordan_to_graph_dt(s: str) -> dict:
        s2 = s[:-1] if s.endswith('Z') else s
        dt = datetime.datetime.fromisoformat(s2)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=RIYADH_TZINFO)
        return {"dateTime": dt.isoformat(), "timeZone": RIYADH_TZ}

    if start_time is not None:
        patch["start"] = _jordan_to_graph_dt(start_time)
    if end_time is not None:
        patch["end"] = _jordan_to_graph_dt(end_time)

    unresolved = []
    if attendees is not None:
        attendee_list, unresolved = _resolve_contacts(attendees)
        patch["attendees"] = [
            {"emailAddress": {"address": a["email"], "name": a["name"]}, "type": "required"}
            for a in attendee_list
        ]

    try:
        updated = calendar_service.update_event(event_id, patch)
    except CalendarAuthRequiredError as _auth_err:
        return _auth_required_msg(_auth_err)
    except Exception as _http_err:
        _msg = str(_http_err)
        if "timed out" in _msg.lower() or "timeout" in _msg.lower():
            return "Microsoft Calendar is taking too long to respond. Please try again in a moment."
        if "403" in _msg or "Forbidden" in _msg:
            return ("I don't have permission to update calendar events. "
                    "Please sign out and sign in again so the app can request write permissions.")
        if "401" in _msg or "Unauthorized" in _msg:
            return "Your Microsoft session has expired. Please sign in again to continue."
        return f"Calendar error: {_msg}"

    result = {
        "id": updated.get("id", event_id),
        "summary": updated.get("subject"),
        "webLink": updated.get("webLink"),
        "start": updated.get("start", {}).get("dateTime"),
        "end": updated.get("end", {}).get("dateTime"),
    }
    if attendees is not None and unresolved:
        result["warning"] = f"Could not find email for: {', '.join(unresolved)}"
    return result


@tool
def delete_event(event_id: str):
    """Delete an Outlook Calendar event by its ID."""
    if IS_MOCK_CALENDAR:
        return _NOT_CONNECTED_MSG
    try:
        calendar_service.delete_event(event_id)
    except CalendarAuthRequiredError as _auth_err:
        return _auth_required_msg(_auth_err)
    except Exception as _http_err:
        _msg = str(_http_err)
        if "timed out" in _msg.lower() or "timeout" in _msg.lower():
            return "Microsoft Calendar is taking too long to respond. Please try again in a moment."
        if "403" in _msg or "Forbidden" in _msg:
            return ("I don't have permission to delete calendar events. "
                    "Please sign out and sign in again so the app can request write permissions.")
        if "401" in _msg or "Unauthorized" in _msg:
            return "Your Microsoft session has expired. Please sign in again to continue."
        return f"Calendar error: {_msg}"
    return f"🗑️ Event {event_id} deleted."


@tool
def delete_events_batch(event_ids: list):
    """Delete multiple Outlook Calendar events by their IDs in one operation.
    event_ids is a list of event ID strings. Use this when deleting 2 or more specific
    events whose IDs are already known — do NOT call delete_event in a loop."""
    if IS_MOCK_CALENDAR:
        return _NOT_CONNECTED_MSG
    deleted = []
    failed = []
    for event_id in event_ids:
        try:
            calendar_service.delete_event(str(event_id))
            deleted.append(str(event_id))
        except CalendarAuthRequiredError as _auth_err:
            return _auth_required_msg(_auth_err)
        except Exception as ex:
            failed.append({"id": str(event_id), "error": str(ex)})
    return {
        "deleted_count": len(deleted),
        "failed_count": len(failed),
        "deleted": deleted,
        "failed": failed,
    }


@tool
def bulk_delete_events(
    timeMin: str = None,
    timeMax: str = None,
    q: str = None,
    maxResults: int = 2500,
    include_all_day: bool = False,
):
    """Delete all matching events in a range in one tool call.
    Defaults to today in Riyadh time if timeMin/timeMax are omitted.
    Skips all-day events unless include_all_day=True."""
    if IS_MOCK_CALENDAR:
        return _NOT_CONNECTED_MSG
    try:
        maxResults = int(maxResults)
    except Exception:
        maxResults = 2500
    maxResults = max(1, min(maxResults, 2500))

    if not timeMin or not timeMax:
        now_riyadh = datetime.datetime.now(RIYADH_TZINFO)
        start_of_today = now_riyadh.replace(hour=0, minute=0, second=0, microsecond=0)
        start_of_tomorrow = start_of_today + datetime.timedelta(days=1)
        if not timeMin:
            timeMin = _to_utc_rfc3339(start_of_today)
        if not timeMax:
            timeMax = _to_utc_rfc3339(start_of_tomorrow)

    try:
        events = calendar_service.list_events(
            timeMin=timeMin,
            timeMax=timeMax,
            maxResults=min(maxResults, 999),
            q=q,
        )
    except CalendarAuthRequiredError as _auth_err:
        return _auth_required_msg(_auth_err)
    except Exception as _bulk_err:
        _bmsg = str(_bulk_err)
        if "timed out" in _bmsg.lower() or "timeout" in _bmsg.lower():
            return "Microsoft Calendar is taking too long to respond. Please try again in a moment."
        return f"Calendar error: {_bmsg}"

    to_delete = []
    skipped_all_day = []
    for e in events:
        is_all_day = e.get("isAllDay", False)
        if is_all_day and not include_all_day:
            skipped_all_day.append({
                "id": e.get("id"),
                "summary": e.get("subject", "(no title)"),
                "start": e.get("start", {}).get("dateTime"),
            })
            continue
        to_delete.append(e)

    deleted = []
    failed = []
    for e in to_delete:
        event_id = e.get("id")
        summary = e.get("subject", "(no title)")
        start_val = e.get("start", {}).get("dateTime", e.get("start", {}).get("date"))
        if start_val:
            try:
                _s = start_val.rstrip("Z")
                if "+" in _s[10:]:
                    _s = _s[:_s.index("+", 10)]
                if "." in _s:
                    _dot = _s.index(".")
                    _s = _s[:_dot] + _s[_dot:_dot + 7]
                _dt = datetime.datetime.fromisoformat(_s)
                if _dt.tzinfo is None:
                    _dt = _dt.replace(tzinfo=datetime.timezone.utc)
                start_val = _dt.astimezone(RIYADH_TZINFO).strftime("%Y-%m-%dT%H:%M:%S")
            except Exception:
                pass
        if not event_id:
            failed.append({"id": None, "summary": summary, "error": "Missing event id"})
            continue
        try:
            calendar_service.delete_event(event_id)
            deleted.append({"id": event_id, "summary": summary, "start": start_val})
        except CalendarAuthRequiredError as _auth_err:
            return _auth_required_msg(_auth_err)
        except Exception as ex:
            failed.append({"id": event_id, "summary": summary, "error": str(ex)})

    return {
        "timeMin": timeMin,
        "timeMax": timeMax,
        "q": q,
        "include_all_day": bool(include_all_day),
        "matched": len(events),
        "deleted_count": len(deleted),
        "failed_count": len(failed),
        "skipped_all_day_count": len(skipped_all_day),
        "deleted": deleted,
        "failed": failed,
        "skipped_all_day": skipped_all_day,
    }


@tool
def get_current_time():
    """Return the current date and time in Riyadh (Asia/Riyadh)."""
    now_riyadh = datetime.datetime.now(RIYADH_TZINFO)
    iso_riyadh = now_riyadh.isoformat()
    pretty_date = now_riyadh.strftime("%B %d, %Y")
    pretty_time = now_riyadh.strftime("%H:%M")
    return (
        f"Current Riyadh time (Asia/Riyadh) is {pretty_date} at {pretty_time}, "
        f"ISO: {iso_riyadh}"
    )


@tool
def check_conflicts(start_time: str, end_time: str):
    """Check whether any existing calendar events overlap with the proposed time window.
    start_time and end_time are Riyadh local time strings (no timezone suffix).
    Returns a list of conflicting events, or an empty list if the slot is free."""
    if IS_MOCK_CALENDAR:
        return _NOT_CONNECTED_MSG
    try:
        def _parse_jordan(s: str) -> datetime.datetime:
            s = s.rstrip("Z").split("+")[0]
            dt = datetime.datetime.fromisoformat(s)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=RIYADH_TZINFO)
            return dt

        def _parse_graph(s: str) -> datetime.datetime:
            s = s.rstrip("Z")
            if "+" in s[10:]:
                s = s[:s.index("+", 10)]
            if "." in s:
                dot = s.index(".")
                s = s[:dot] + s[dot:dot + 7]
            dt = datetime.datetime.fromisoformat(s)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=datetime.timezone.utc)
            return dt

        prop_start = _parse_jordan(start_time)
        prop_end = _parse_jordan(end_time)

        fetch_start = _to_utc_rfc3339(prop_start - datetime.timedelta(minutes=1))
        fetch_end = _to_utc_rfc3339(prop_end + datetime.timedelta(minutes=1))

        events = calendar_service.list_events(timeMin=fetch_start, timeMax=fetch_end, maxResults=50)

        conflicts = []
        for ev in events:
            ev_start_raw = ev.get("start", {}).get("dateTime") or ev.get("start", {}).get("date")
            ev_end_raw = ev.get("end", {}).get("dateTime") or ev.get("end", {}).get("date")
            if not ev_start_raw or not ev_end_raw:
                continue
            try:
                ev_start = _parse_graph(ev_start_raw)
                ev_end = _parse_graph(ev_end_raw)
            except Exception:
                continue
            if prop_start.replace(microsecond=0) < ev_end.replace(microsecond=0) and prop_end.replace(microsecond=0) > ev_start.replace(microsecond=0):
                ev_start_local = ev_start.astimezone(RIYADH_TZINFO).strftime("%Y-%m-%dT%H:%M:%S")
                ev_end_local = ev_end.astimezone(RIYADH_TZINFO).strftime("%Y-%m-%dT%H:%M:%S")
                conflicts.append({
                    "id": ev.get("id"),
                    "summary": ev.get("subject", "(no title)"),
                    "start": ev_start_local,
                    "end": ev_end_local,
                })

        suggested_alternatives = []
        if conflicts:
            duration = prop_end - prop_start
            last_conflict_end = max(
                _parse_jordan(c["end"]) for c in conflicts
            )
            candidate = last_conflict_end
            cap = prop_start + datetime.timedelta(hours=8)
            step = datetime.timedelta(minutes=30)
            wide_end = _to_utc_rfc3339(cap + datetime.timedelta(hours=1))
            all_events_in_window = calendar_service.list_events(
                timeMin=fetch_start, timeMax=wide_end, maxResults=50
            )
            while candidate < cap and len(suggested_alternatives) < 3:
                slot_end = candidate + duration
                slot_free = True
                for ev in all_events_in_window:
                    ev_s_raw = ev.get("start", {}).get("dateTime") or ev.get("start", {}).get("date")
                    ev_e_raw = ev.get("end", {}).get("dateTime") or ev.get("end", {}).get("date")
                    if not ev_s_raw or not ev_e_raw:
                        continue
                    try:
                        ev_s = _parse_graph(ev_s_raw)
                        ev_e = _parse_graph(ev_e_raw)
                    except Exception:
                        continue
                    if candidate < ev_e and slot_end > ev_s:
                        slot_free = False
                        break
                if slot_free:
                    candidate_jordan = candidate.astimezone(RIYADH_TZINFO)
                    suggested_alternatives.append(candidate_jordan.strftime("%H:%M"))
                candidate += step

        return {
            "has_conflicts": bool(conflicts),
            "conflicts": conflicts,
            "suggested_alternatives": suggested_alternatives,
        }

    except CalendarAuthRequiredError as _auth_err:
        return _auth_required_msg(_auth_err)
    except Exception as ex:
        _ex_msg = str(ex)
        if "timed out" in _ex_msg.lower() or "timeout" in _ex_msg.lower():
            return "Microsoft Calendar is taking too long to respond. Please try again in a moment."
        return {"error": _ex_msg, "conflicts": [], "has_conflicts": False}


# ─── Tool registry ────────────────────────────────────────────────────────────
tools = {
    "create_event": create_event,
    "create_events_batch": create_events_batch,
    "list_events": list_events,
    "update_event": update_event,
    "delete_event": delete_event,
    "delete_events_batch": delete_events_batch,
    "bulk_delete_events": bulk_delete_events,
    "get_current_time": get_current_time,
    "check_conflicts": check_conflicts,
}

WRITE_TOOLS = {"delete_event", "delete_events_batch", "bulk_delete_events"}

_hitl_staging: contextvars.ContextVar[dict] = contextvars.ContextVar("_hitl_staging", default={})
_pending_confirmations: dict = {}
_awaiting_confirmations: set = set()


# ─── State machine ────────────────────────────────────────────────────────────
class AgentState(TypedDict):
    messages: Annotated[List[BaseMessage], add_messages]


def _extract_tool_json(msg: str) -> dict | None:
    """Return the first {"tool": ...} JSON object found in msg, even if surrounded by prose."""
    try:
        p = json.loads(msg)
        if isinstance(p, dict) and "tool" in p:
            return p
    except Exception:
        pass
    for m in re.finditer(r'\{', msg):
        candidate = msg[m.start():]
        depth = 0
        for i, ch in enumerate(candidate):
            if ch == '{':
                depth += 1
            elif ch == '}':
                depth -= 1
                if depth == 0:
                    try:
                        p = json.loads(candidate[:i + 1])
                        if isinstance(p, dict) and "tool" in p:
                            return p
                    except Exception:
                        pass
                    break
    return None


_EN_WEEKDAY_TO_INDEX = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6,
}

_EN_MONTH_TO_INDEX = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
}


_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _sanitize_event_title(value: str) -> str:
    """Return a plain-text calendar title with HTML-like markup removed."""
    text = _HTML_TAG_RE.sub("", str(value or ""))
    return re.sub(r"\s+", " ", text).strip()


def _require_non_empty_event_title(value: str) -> str:
    title = _sanitize_event_title(value)
    if not title:
        raise ValueError("summary is required")
    return title


def _english_weekday_date_mismatch_reply(text: str) -> str | None:
    if not text:
        return None

    lowered = text.lower()
    weekday_match = re.search(r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", lowered)
    date_match = re.search(
        r"\b(january|february|march|april|may|june|july|august|september|october|november|december)\s+"
        r"(\d{1,2})(?:st|nd|rd|th)?(?:,)?(?:\s+(\d{4}))?\b",
        lowered,
    )
    if not weekday_match or not date_match:
        return None

    weekday_name = weekday_match.group(1)
    month_name, day_str, year_str = date_match.groups()
    now_riyadh = datetime.datetime.now(RIYADH_TZINFO).date()
    try:
        year = int(year_str) if year_str else now_riyadh.year
        explicit_date = datetime.date(year, _EN_MONTH_TO_INDEX[month_name], int(day_str))
        if not year_str and explicit_date < now_riyadh:
            explicit_date = datetime.date(year + 1, _EN_MONTH_TO_INDEX[month_name], int(day_str))
    except ValueError:
        return None

    if explicit_date.weekday() == _EN_WEEKDAY_TO_INDEX[weekday_name]:
        return None

    human_date = explicit_date.strftime("%B %d, %Y")
    actual_weekday_name = explicit_date.strftime("%A")
    return (
        f"The date and weekday do not match: {human_date} is a {actual_weekday_name}, not {weekday_name.capitalize()}. "
        "Please confirm which one you want."
    )


def llm_node(state: AgentState):
    print("  [Agent] AI is thinking...")
    latest_human = next((m for m in reversed(state["messages"]) if getattr(m, "type", "") == "human"), None)
    mismatch_reply = _english_weekday_date_mismatch_reply(getattr(latest_human, "content", ""))
    if mismatch_reply:
        return {"messages": [AIMessage(content=mismatch_reply)]}
    chat = format_messages(state["messages"])
    response = llm.invoke(chat)
    return {"messages": [AIMessage(content=response.content.strip())]}


def tool_node(state: AgentState):
    
    print("  [Agent] Executing tool...")
    msg = state["messages"][-1].content
    try:
        parsed = _extract_tool_json(msg)
        if parsed is None:
            return {}
        if "id" not in parsed:
            parsed["id"] = parsed.get("tool") or f"tool-{uuid.uuid4()}"
        if parsed.get("tool") in tools:
            args = parsed.get("args") or {}
            tool_name = parsed["tool"]

            if tool_name in {"create_event", "create_events_batch", "update_event"}:
                now_riyadh = datetime.datetime.now(RIYADH_TZINFO)

                def _is_past_start(value: str) -> bool:
                    if not value:
                        return False
                    try:
                        raw = value.rstrip("Z")
                        dt = datetime.datetime.fromisoformat(raw)
                        if dt.tzinfo is None:
                            dt = dt.replace(tzinfo=RIYADH_TZINFO)
                        return dt < now_riyadh
                    except Exception:
                        return False

                past_start_found = False
                if tool_name == "create_event":
                    past_start_found = _is_past_start(args.get("start_time"))
                elif tool_name == "update_event":
                    past_start_found = _is_past_start(args.get("start_time"))
                elif tool_name == "create_events_batch":
                    for ev in args.get("events", []) or []:
                        if isinstance(ev, dict) and _is_past_start(ev.get("start_time")):
                            past_start_found = True
                            break

                if past_start_found:
                    past_msg = json.dumps({
                        "status": "past_date_rejected",
                        "message": "Date is in the past. Please select a future date.",
                        "message_ar": "التاريخ في الماضي. الرجاء اختيار تاريخ مستقبلي.",
                    })
                    print(f"  [PastDateGuard] Rejected {tool_name} — start_time in the past.")
                    return {"messages": [ToolMessage(content=past_msg, tool_call_id=parsed["id"])]}

            if tool_name in {"create_event", "create_events_batch"} and not IS_MOCK_CALENDAR:
                conflicts_found = []
                suggestions = []

                if tool_name == "create_event":
                    start = args.get("start_time")
                    end = args.get("end_time")
                    if start:
                        if not end:
                            try:
                                s2 = start.rstrip("Z").split("+")[0]
                                dt = datetime.datetime.fromisoformat(s2)
                                end = (dt + datetime.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S")
                            except Exception:
                                end = None
                        if end:
                            try:
                                cr = tools["check_conflicts"].invoke({"start_time": start, "end_time": end})
                                if isinstance(cr, dict) and cr.get("has_conflicts"):
                                    conflicts_found = cr.get("conflicts", [])
                                    suggestions = cr.get("suggested_alternatives", [])
                            except Exception:
                                pass

                elif tool_name == "create_events_batch":
                    batch_intervals = []
                    for ev in args.get("events", []):
                        start = ev.get("start_time")
                        end = ev.get("end_time")
                        if start:
                            if not end:
                                try:
                                    s2 = start.rstrip("Z").split("+")[0]
                                    dt = datetime.datetime.fromisoformat(s2)
                                    end = (dt + datetime.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S")
                                except Exception:
                                    end = None
                            if end:
                                try:
                                    cr = tools["check_conflicts"].invoke({"start_time": start, "end_time": end})
                                    if isinstance(cr, dict) and cr.get("has_conflicts"):
                                        for c in cr.get("conflicts", []):
                                            conflicts_found.append({**c, "for_event": ev.get("summary", "")})
                                        if not suggestions:
                                            suggestions = cr.get("suggested_alternatives", [])
                                except Exception:
                                    pass
                                try:
                                    ps = datetime.datetime.fromisoformat(start.rstrip("Z").split("+")[0])
                                    pe = datetime.datetime.fromisoformat(end.rstrip("Z").split("+")[0])
                                    batch_intervals.append((ps, pe, ev.get("summary", "?")))
                                except Exception:
                                    pass
                    for _i in range(len(batch_intervals)):
                        for _j in range(_i + 1, len(batch_intervals)):
                            ps1, pe1, sn1 = batch_intervals[_i]
                            ps2, pe2, sn2 = batch_intervals[_j]
                            if ps1 < pe2 and ps2 < pe1:
                                conflicts_found.append({
                                    "summary": sn2,
                                    "start": ps2.isoformat(),
                                    "end": pe2.isoformat(),
                                    "for_event": sn1,
                                })

                if conflicts_found:
                    conflict_msg = json.dumps({
                        "status": "conflict_detected_before_booking",
                        "conflicts": conflicts_found,
                        "suggested_alternatives": suggestions,
                    })
                    print(f"  [ConflictCheck] Conflicts detected — blocking create/update execution: {conflicts_found}")
                    return {"messages": [ToolMessage(content=conflict_msg, tool_call_id=parsed["id"])]}
            current_staging = _hitl_staging.get() # Get thread-isolated value
            if tool_name in WRITE_TOOLS:
                if _hitl_staging:
                    print(f"  [HitL] Blocked second WRITE_TOOL {tool_name!r} — {_hitl_staging['tool']!r} already staged.")
                    return {"messages": [AIMessage(content="")]}

                hitl_details = args.copy() if args else {}
                if tool_name == "delete_event" and args.get("event_id"):
                    try:
                        event = calendar_service.get_event(args["event_id"])
                        if isinstance(event, dict):
                            hitl_details["_event_title"] = event.get("subject", "(no title)")
                            start_val = event.get("start", {}).get("dateTime", event.get("start", {}).get("date"))
                            end_val = event.get("end", {}).get("dateTime", event.get("end", {}).get("date"))
                            def _to_local_display(dt_str):
                                if not dt_str:
                                    return ""
                                try:
                                    dt = datetime.datetime.fromisoformat(dt_str.replace('Z', '+00:00'))
                                    if dt.tzinfo is None:
                                        dt = dt.replace(tzinfo=datetime.timezone.utc)
                                    return dt.astimezone(RIYADH_TZINFO).strftime("%B %d, %Y at %H:%M")
                                except Exception:
                                    return dt_str
                            hitl_details["_event_start"] = _to_local_display(start_val)
                            hitl_details["_event_end"] = _to_local_display(end_val)
                    except Exception as e:
                        print(f"  [HitL] Could not fetch event details for {args.get('event_id')}: {e}")

                _hitl_staging.set({
                    "tool": tool_name,
                    "args": args,
                    "display_args": hitl_details,
                    "id": parsed["id"],
                    "_ts": datetime.datetime.utcnow().timestamp(),
                })
                waiting_msg = json.dumps({
                    "status": "awaiting_user_confirmation",
                    "action": tool_name,
                    "details": hitl_details,
                })
                print(f"  [HitL] Awaiting confirmation for: {tool_name}")
                return {"messages": [ToolMessage(content=waiting_msg, tool_call_id=parsed["id"])]}

            if tool_name == "create_event":
                try:
                    if args.get("start_time") and not args.get("end_time"):
                        s2 = args["start_time"].rstrip("Z").split("+")[0]
                        dt = datetime.datetime.fromisoformat(s2)
                        args["end_time"] = (dt + datetime.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S")
                except Exception:
                    pass

            try:
                result = tools[tool_name].invoke(**(args or {}))
            except TypeError:
                result = tools[tool_name].invoke(args)

            if isinstance(result, str) and result.startswith("I need you to sign in to Microsoft"):
                return {"messages": [AIMessage(content=result)]}

            if result is _NOT_CONNECTED_MSG:
                return {"messages": [AIMessage(content=result)]}

            if isinstance(result, (dict, list)):
                try:
                    serialized = json.dumps(result, ensure_ascii=False)
                except Exception:
                    serialized = str(result)
            else:
                serialized = str(result)

            return {"messages": [ToolMessage(content=serialized, tool_call_id=parsed["id"])]}
    except Exception as e:
        print(f"  [Tool error] {e}")
        return {"messages": [AIMessage(content=f"Tool error: {e}")]}

    return {}


def router(state: AgentState):
    msg = state["messages"][-1].content
    if _extract_tool_json(msg) is not None:
        return "tool"
    return END


def tool_router(state: AgentState):
    """After tool_node: short-circuit to END when HitL was staged."""
    last = state["messages"][-1]
    if isinstance(last, ToolMessage):
        try:
            data = json.loads(last.content)
            if isinstance(data, dict) and data.get("status") == "awaiting_user_confirmation":
                return END
        except Exception:
            pass
    return "llm"


# ─── Compiled graph (entry-point for service.py) ─────────────────────────────
graph = StateGraph(AgentState)
graph.add_node("llm", llm_node)
graph.add_node("tool", tool_node)
graph.set_entry_point("llm")
graph.add_conditional_edges("llm", router, {"tool": "tool", END: END})
graph.add_conditional_edges("tool", tool_router, {"llm": "llm", END: END})
app = graph.compile()