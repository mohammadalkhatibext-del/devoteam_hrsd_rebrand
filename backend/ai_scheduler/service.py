"""service.py
────────────
Primary entry point for the scheduling agent.

All public functions are async and accept an Oracle connection + user_id so
that conversation history is persisted in the chat_history table
(agent_type = 'scheduler') instead of flat JSON files on disk.

Usage (from an async context):
  reply = await run_agent(conn, user_id, chat_id, "What's on my calendar today?")
"""

from __future__ import annotations


import asyncio
import json
import re
import datetime
import uuid
from typing import Any, List, Optional
import contextvars
import ai_scheduler.router as _router
from ai_scheduler.router import (
    app,
    tools,
    WRITE_TOOLS,
    SYSTEM_PROMPT,
    _english_weekday_date_mismatch_reply,
    AIMessage,
    HumanMessage,
    ToolMessage,
    BaseMessage,
)
from ai_scheduler.cohere_service_scheduler import llm, RIYADH_TZINFO
from db.pool import execute, fetchall, fetchone

_WRITE_TOOL_NAMES = {
    "create_event",
    "create_events_batch",
    "update_event",
    "delete_event",
    "delete_events_batch",
    "bulk_delete_events",
}

# ─── Language helpers ─────────────────────────────────────────────────────────

def _is_arabic(text: str) -> bool:
    """Return True if >30% of non-whitespace characters in text are Arabic script (U+0600–U+06FF)."""
    stripped = text.replace(" ", "")
    if not stripped:
        return False
    arabic_chars = sum(1 for ch in stripped if '\u0600' <= ch <= '\u06ff')
    return (arabic_chars / len(stripped)) > 0.30


def _is_raw_json(text: str) -> bool:
    """Return True if text is a bare JSON object or array (tool result leaked into AI reply)."""
    s = text.strip()
    if re.match(r'^Tool execution result\s*:', s, re.IGNORECASE):
        return True
    if not (s.startswith("{") or s.startswith("[")):
        return False
    if re.match(r'^\{\s*"tool"\s*:', s):
        return True
    try:
        json.loads(s)
        return True
    except Exception:
        return False

def _has_extreme_repetition(text: str) -> bool:
    """Detects infinite token loops like repeating time intervals or system phrases."""
    t = (text or "").lower()
    if len(t) < 150:
        return False
    # Catch dense repeating non-spaced sequences (e.g., 00:00:00:00:)
    if re.search(r'(.{2,25}?)\1{6,}', t):
        return True
    # Catch structural phrase loops
    if len(re.findall(r'\b(format_messages|tool call json|claimed to have completed)\b', t)) >= 4:
        return True
    return False

def _is_internal_payload(text: str) -> bool:
    s = (text or "").strip()
    if not s:
        return False

    if _has_extreme_repetition(s):
        return True

    # Catch situations where the model erroneously echoes back your guard prompts
    if "You just claimed to have completed an action" in text or "proceed immediately" in text:
        return True

    if _is_raw_json(s) or _is_bracket_placeholder(s):
        return True
    if re.match(r'^tool execution result\s*:', s, re.IGNORECASE):
        return True
    if re.search(r'```(?:json)?\s*[\[{]', s, re.IGNORECASE):
        return True
    if _looks_like_malformed_tool_artifact(s):
        return True
    try:
        if _router._extract_tool_json(s) is not None:
            return True
    except Exception:
        pass
    return False


def _is_bracket_placeholder(text: str) -> bool:
    """Return True if the entire response is a bare Markdown reference placeholder."""
    return bool(re.fullmatch(r'\s*\[[^\]\n]{1,120}\]\s*', text))


_PRE_CONFIRM_PHRASES = (
    "does that work", "does that sound right", "is that correct", "shall i proceed",
    "shall i go ahead", "should i go ahead", "sound good", "sound right", "does this work",
    "would you like me to", "would that work", "confirm that", "want me to", "is that ok",
    "is that okay", "هل يناسبك", "هل هذا صحيح", "هل تريد", "هل تودّ",
)


def _is_pre_confirmation_question(text: str) -> bool:
    """Return True if the AI message is a pre-confirmation question asked without calling any tool."""
    if not text:
        return False
    stripped = text.strip()
    if not (stripped.endswith("?") or stripped.endswith("؟")):
        return False
    lower = stripped.lower()
    return any(phrase in lower for phrase in _PRE_CONFIRM_PHRASES)


_PRE_EXECUTION_PATTERNS = (
    re.compile(r"\b(i(\s+(will|am\s+going\s+to|need\s+to|have\s+to)|'ll)|i'm\s+going\s+to)\s+.*?\b(check|look\s*up|find|delete|cancel|remove|create|book|schedule|update|change|reschedule)\b", re.IGNORECASE),
    re.compile(r"\bi\s+(will|need\s+to|have\s+to)\s+(set|adjust|modify)\b", re.IGNORECASE),
    re.compile(r"\b(سأقوم\s+ب|سوف\s+أ|سأ)\s*(التحقق|البحث|الحذف|الإلغاء|الإزالة|الإنشاء|الحجز|الجدولة|التحديث|التعديل|إعادة\s*الجدولة)\b", re.UNICODE),
)


def _is_pre_execution_statement(text: str) -> bool:
    """Return True when the assistant announces an action instead of executing it."""
    if not text or not text.strip():
        return False
    t = text.strip()
    if t.endswith("?") or t.endswith("؟"):
        return False
    return any(p.search(t) for p in _PRE_EXECUTION_PATTERNS)


def _sanitize_tool_args(args: Any) -> dict:
    """Return tool-call args with internal metadata keys removed."""
    if not isinstance(args, dict):
        return {}
    return {k: v for k, v in args.items() if not str(k).startswith("_")}


def _finalize_confirmed_delete_reply(tool_name: str, result: Any, user_input: str, event_title: str = "") -> str:
    """Build a deterministic final reply after a confirmed destructive action."""
    is_ar = _is_arabic(user_input)

    if tool_name == "delete_event":
        if is_ar:
            return f"تم حذف \"{event_title}\" نهائياً." if event_title else "تم حذف الحدث نهائياً."
        return f'"{event_title}" has been deleted.' if event_title else "The event has been deleted."

    if tool_name == "delete_events_batch" and isinstance(result, dict):
        count = int(result.get("deleted_count") or 0)
        failed = int(result.get("failed_count") or 0)
        if is_ar:
            if count == 0:
                return "لم يتم حذف أي حدث."
            msg = f"تم حذف {count} حدث نهائياً."
            if failed > 0:
                msg += f" وتعذر حذف {failed} حدث."
            return msg
        if count == 0:
            return "No events were deleted."
        msg = f"Deleted {count} event(s)."
        if failed > 0:
            msg += f" Failed to delete {failed} event(s)."
        return msg

    if tool_name == "bulk_delete_events" and isinstance(result, dict):
        count = int(result.get("deleted_count") or 0)
        failed = int(result.get("failed_count") or 0)
        if is_ar:
            if count == 0:
                return "لم يتم العثور على أحداث مطابقة للحذف."
            msg = f"تم حذف {count} حدث مطابقة نهائياً."
            if failed > 0:
                msg += f" وتعذر حذف {failed} حدث."
            return msg
        if count == 0:
            return "No matching events were found to delete."
        msg = f"Deleted {count} matching event(s)."
        if failed > 0:
            msg += f" Failed to delete {failed} event(s)."
        return msg

    return "Action completed." if not is_ar else "تم تنفيذ الإجراء بنجاح."


_HALLUCINATED_SUCCESS_PATTERNS = (
    re.compile(r'تم[ت]?\s+(تسجيل|إضافة|إنشاء|حجز|جدولة|حذف|تحديث|إلغاء|نقل|تعديل)', re.UNICODE),
    re.compile(r'تمت\s+(الإضافة|الجدولة|العملية|الحذف|التحديث)', re.UNICODE),
    re.compile(
        r"\bi(?:'ve| have)\s+(created|booked|scheduled|added|deleted|cancelled|registered|set up|arranged)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bhas been\s+(created|booked|scheduled|added|deleted|cancelled|registered)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bsuccessfully\s+(created|booked|scheduled|added|deleted|cancelled|registered)",
        re.IGNORECASE,
    ),
    re.compile(r'\bdone[.,!]\s*(the\s+)?(meeting|event|appointment|call|standup)', re.IGNORECASE),
)


def _is_hallucinated_success(text: str) -> bool:
    """Return True if the AI claims to have completed a write operation without calling any tool."""
    if not text:
        return False
    for pattern in _HALLUCINATED_SUCCESS_PATTERNS:
        if pattern.search(text):
            return True
    return False


# ─── Conversation Memory (async, DB-backed) ───────────────────────────────────

class ConversationMemory:
    """
    In-process cache of the current conversation turn.
    """

    def __init__(self) -> None:
        self._messages: List[dict] = []

    # ── DB persistence ────────────────────────────────────────────────────────

    async def load(
        self,
        conn: Any,
        user_id: str,
        chat_id: str,
    ) -> None:
        """Load all messages for (user_id, chat_id) ordered by sequence_number."""
        rows = await fetchall(
            conn,
            """
            SELECT role, content, tool_calls, created_at
            FROM chat_history
            WHERE user_id    = :user_id
              AND chat_id    = :chat_id
              AND agent_type = 'scheduler'
              AND is_deleted = 0
            ORDER BY sequence_number ASC
            """,
            {"user_id": user_id, "chat_id": chat_id},
        )
        self._messages = []
        for row in rows:
            entry: dict = {
                "type": row["role"],
                "content": row["content"] or "",
                "ts": row["created_at"].isoformat() if row.get("created_at") else None,
            }
            if row["role"] == "tool" and row.get("tool_calls"):
                try:
                    raw = row["tool_calls"]
                    tc = json.loads(raw) if isinstance(raw, str) else raw
                    if isinstance(tc, dict) and "id" in tc:
                        entry["id"] = tc["id"]
                except Exception:
                    pass
            if entry["type"] == "user":
                entry["type"] = "human"
            elif entry["type"] == "assistant":
                entry["type"] = "ai"
            self._messages.append(entry)

    async def _insert(
        self,
        conn: Any,
        user_id: str,
        chat_id: str,
        role: str,
        content: str,
        tool_calls: Optional[dict] = None,
        chat_title: Optional[str] = None,
    ) -> None:
        """Insert one message row into chat_history."""
        row = await fetchone(
            conn,
            """
            SELECT COALESCE(MAX(sequence_number), 0) + 1 AS next_seq
            FROM chat_history
            WHERE chat_id    = :chat_id
              AND agent_type = 'scheduler'
            """,
            {"chat_id": chat_id},
        )
        seq = int(row["next_seq"]) if row and row.get("next_seq") is not None else 1

        await execute(
            conn,
            """
            INSERT INTO chat_history (
                message_id, chat_id, user_id, agent_type,
                sequence_number, role, content, token_count,
                tool_calls, chat_title, is_deleted, trainer_processed, created_at
            ) VALUES (
                :message_id, :chat_id, :user_id, 'scheduler',
                :sequence_number, :role, :content, :token_count,
                :tool_calls, :chat_title, 0, 0, SYSTIMESTAMP
            )
            """,
            {
                "message_id": str(uuid.uuid4()),
                "chat_id": chat_id,
                "user_id": user_id,
                "sequence_number": seq,
                "role": role,
                "content": content,
                "token_count": len(content.split()),
                "tool_calls": json.dumps(tool_calls) if tool_calls else None,
                "chat_title": chat_title,
            },
        )

    async def add_user(
        self,
        conn: Any,
        user_id: str,
        chat_id: str,
        content: str,
        chat_title: Optional[str] = None,
    ) -> None:
        ts = datetime.datetime.now(datetime.timezone.utc).isoformat()
        await self._insert(conn, user_id, chat_id, "user", content, chat_title=chat_title)
        self._messages.append({"type": "human", "content": content, "ts": ts})

    async def add_ai(
        self,
        conn: Any,
        user_id: str,
        chat_id: str,
        content: str,
    ) -> None:
        ts = datetime.datetime.now(datetime.timezone.utc).isoformat()
        await self._insert(conn, user_id, chat_id, "assistant", content)
        self._messages.append({"type": "ai", "content": content, "ts": ts})

    async def add_tool(
        self,
        conn: Any,
        user_id: str,
        chat_id: str,
        content: str,
        tool_call_id: Optional[str] = None,
    ) -> None:
        ts = datetime.datetime.now(datetime.timezone.utc).isoformat()
        tool_calls = {"id": tool_call_id} if tool_call_id else None
        await self._insert(conn, user_id, chat_id, "tool", content, tool_calls=tool_calls)
        entry = {"type": "tool", "content": content, "ts": ts}
        if tool_call_id:
            entry["id"] = tool_call_id
        self._messages.append(entry)

    def trim(self, max_chars: int, reserve_chars: int = 0) -> None:
        """Trim oldest messages from the in-memory cache to stay within context budget."""
        if not self._messages:
            return
        total = sum(len(m.get("content", "")) for m in self._messages) + reserve_chars
        try:
            sp_len = len(SYSTEM_PROMPT)
        except Exception:
            sp_len = 0
        total += sp_len
        while self._messages and total > max_chars:
            removed = self._messages.pop(0)
            total -= len(removed.get("content", ""))

    # --- OPTION B: PRESERVE TIMESTAMP IN THE LANGCHAIN MESSAGE OBJECT ---
    def get_messages(self) -> List[BaseMessage]:
        out: List[BaseMessage] = []
        for i, m in enumerate(self._messages):
            t = m.get("type")
            c = m.get("content", "")
            ts = m.get("ts")
            if t == "human":
                msg = HumanMessage(content=c)
                msg.additional_kwargs = {"ts": ts}
                msg.ts = ts
                out.append(msg)
            elif t == "ai":
                msg = AIMessage(content=c)
                msg.additional_kwargs = {"ts": ts}
                msg.ts = ts
                out.append(msg)
            elif t == "tool":
                tool_call_id = m.get("id") or m.get("tool") or f"memory-{i}-{uuid.uuid4()}"
                msg = ToolMessage(content=c, tool_call_id=tool_call_id)
                msg.additional_kwargs = {"ts": ts}
                msg.ts = ts
                out.append(msg)
        return out


# ─── Conversation management helpers ─────────────────────────────────────────


def _title_from_messages(messages: list) -> str:
    """Return the first human message, truncated to 60 chars, as the title."""
    for m in messages:
        if m.get("type") in ("human", "user"):
            content = m.get("content", "").strip()
            return (content[:57] + "…") if len(content) > 57 else content
    return "New Conversation"


def _conv_metadata(conv_id: str, messages: list) -> dict:
    """Build a lightweight metadata dict (no message bodies) for sidebar display."""
    all_ts = [m.get("ts") for m in messages if m.get("ts")]
    return {
        "id":           str(conv_id),
        "title":        _title_from_messages(messages),
        "createdAt":    all_ts[0]  if all_ts else None,
        "updatedAt":    all_ts[-1] if all_ts else None,
        "messageCount": sum(1 for m in messages if m.get("type") in ("human", "user")),
    }


def _normalize_for_frontend(messages: list) -> list:
    """Convert backend message dicts to frontend display format. Tool messages are skipped."""
    result = []
    for i, m in enumerate(messages):
        t = m.get("type")
        ts = m.get("ts", "")
        if t in ("human", "user"):
            result.append({
                "id":        f"{ts}-user-{i}",
                "role":      "user",
                "content":   m.get("content", ""),
                "timestamp": ts,
            })
        elif t in ("ai", "assistant"):
            result.append({
                "id":        f"{ts}-assistant-{i}",
                "role":      "assistant",
                "content":   m.get("content", ""),
                "timestamp": ts,
            })
    return result


# ─── DB-backed conversation management ───────────────────────────────────────

async def list_conversations(
    conn: Any,
    user_id: str,
) -> list:
    rows = await fetchall(
        conn,
        """
        SELECT
            chat_id,
            MIN(created_at)                                 AS created_at,
            MAX(created_at)                                 AS updated_at,
            SUM(CASE WHEN role = 'user' THEN 1 ELSE 0 END)  AS message_count,
            MAX(chat_title)                                 AS chat_title
        FROM chat_history
        WHERE user_id    = :user_id
          AND agent_type = 'scheduler'
          AND is_deleted = 0
        GROUP BY chat_id
        -- Alias, not MAX(created_at): ORA-00935 on TIMESTAMP WITH TIME ZONE.
        -- See the note in tasks_manager/service.py:list_conversations.
        ORDER BY updated_at DESC
        """,
        {"user_id": user_id},
    )
    result = []
    for row in rows:
        title_raw = (row.get("chat_title") or "").strip()
        title = title_raw or "New Conversation"
        result.append({
            "id":           str(row["chat_id"]),
            "title":        title,
            "createdAt":    row["created_at"].isoformat() if row.get("created_at") else None,
            "updatedAt":    row["updated_at"].isoformat() if row.get("updated_at") else None,
            "messageCount": int(row.get("message_count") or 0),
        })
    return result


async def get_conversation_messages(
    conn: Any,
    user_id: str,
    chat_id: str,
) -> Optional[list]:
    rows = await fetchall(
        conn,
        """
        SELECT role, content, created_at
        FROM chat_history
        WHERE user_id    = :user_id
          AND chat_id    = :chat_id
          AND agent_type = 'scheduler'
          AND is_deleted = 0
        ORDER BY sequence_number ASC
        """,
        {"user_id": user_id, "chat_id": chat_id},
    )
    if not rows:
        return None
    messages = [
        {
            "type": "human" if r["role"] == "user" else r["role"],
            "content": r["content"] or "",
            "ts": r["created_at"].isoformat() if r.get("created_at") else "",
        }
        for r in rows
    ]
    return _normalize_for_frontend(messages)


async def get_active_conversation(
    conn: Any,
    user_id: str,
    chat_id: str,
) -> dict:
    msgs_raw = await fetchall(
        conn,
        """
        SELECT role, content, created_at
        FROM chat_history
        WHERE user_id    = :user_id
          AND chat_id    = :chat_id
          AND agent_type = 'scheduler'
          AND is_deleted = 0
        ORDER BY sequence_number ASC
        """,
        {"user_id": user_id, "chat_id": chat_id},
    )
    messages = [
        {
            "type": "human" if r["role"] == "user" else r["role"],
            "content": r["content"] or "",
            "ts": r["created_at"].isoformat() if r.get("created_at") else "",
        }
        for r in msgs_raw
    ]
    normalized = _normalize_for_frontend(messages)
    meta = _conv_metadata(chat_id, messages) if messages else None
    return {"messages": normalized, "meta": meta}


async def delete_conversation(
    conn: Any,
    user_id: str,
    chat_id: str,
) -> bool:
    affected = await execute(
        conn,
        """
        UPDATE chat_history
        SET is_deleted = 1
        WHERE user_id    = :user_id
          AND chat_id    = :chat_id
          AND agent_type = 'scheduler'
        """,
        {"user_id": user_id, "chat_id": chat_id},
    )
    return (affected or 0) > 0


# ─── HitL confirmation text generator ───────────────────────────────────────

def _describe_bulk_filter(args: dict) -> str:
    parts = []
    if args.get("q"):
        parts.append(f"matching \"{args['q']}\"")
    if args.get("timeMin"):
        parts.append(f"after {args['timeMin']}")
    if args.get("timeMax"):
        parts.append(f"before {args['timeMax']}")
    return " ".join(parts) if parts else "matching the criteria"


def _static_confirmation_text(tool_name: str, args: dict, lang: str = "en") -> str:
    """Fallback deterministic confirmation prompt used when the LLM call fails."""
    if lang == "ar":
        if tool_name == "create_event":
            summary = args.get("summary", "؟")
            start = args.get("start_time", "")
            end = args.get("end_time", "")
            msg = f"سأنشئ حدثاً بعنوان \u201c{summary}\u201d"
            if start:
                msg += f" من {start}"
            if end:
                msg += f" حتى {end}"
            return msg + ". هل تريد المتابعة؟"
        if tool_name == "create_events_batch":
            count = len(args.get("events", []))
            return f"سأنشئ {count} أحداثاً. هل تريد المتابعة؟"
        if tool_name == "delete_event":
            return "سأحذف هذا الحدث نهائياً. هل أنت متأكد؟"
        if tool_name == "delete_events_batch":
            count = len(args.get("event_ids", []))
            return f"سأحذف {count} أحداث نهائياً. هل أنت متأكد؟"
        if tool_name == "bulk_delete_events":
            return "سأحذف جميع الأحداث المطابقة. هل أنت متأكد؟"
        if tool_name == "update_event":
            start = args.get("start_time", "")
            end = args.get("end_time", "")
            if start or end:
                return f"سأعيد جدولة هذا الحدثلي{' الساعة ' + start if start else ''}. هل تريد المتابعة؟"
        return f"سأنفذ الإجراء: {tool_name}. هل تريد المتابعة؟"

    if tool_name == "create_event":
        summary = args.get("summary", "?")
        start = args.get("start_time", "")
        end = args.get("end_time", "")
        msg = f"I'm about to create an event titled \"{summary}\""
        if start:
            msg += f" from {start}"
        if end:
            msg += f" to {end}"
        return msg + ". Shall I proceed?"

    if tool_name == "create_events_batch":
        events = args.get("events", [])
        count = len(events)
        summaries = [e.get("summary", "?") for e in events[:3]]
        summary_list = ", ".join(f'"{s}"' for s in summaries)
        if count > 3:
            summary_list += f" and {count - 3} more"
        return f"I'm about to create {count} event(s): {summary_list}. Shall I proceed?"

    if tool_name == "delete_event":
        return "I'm about to permanently delete this event. Are you sure?"

    if tool_name == "delete_events_batch":
        ids = args.get("event_ids", [])
        count = len(ids)
        return f"I'm about to permanently delete {count} event(s). Are you sure?"

    if tool_name == "bulk_delete_events":
        desc = _describe_bulk_filter(args)
        return f"I'm about to permanently delete all events {desc}. Are you sure?"

    if tool_name == "update_event":
        start = args.get("start_time", "")
        end = args.get("end_time", "")
        if start or end:
            return f"I'm about to reschedule this event{f' to {start}' if start else ''}. Shall I proceed?"
        return f"I'm about to update this event. Shall I proceed?"

    return f"I'm about to perform: {tool_name}. Shall I proceed?"


def _generate_confirmation_text(tool_name: str, args: dict, user_input: str = "") -> str:
    """
    Generate a natural, context-aware confirmation prompt via a focused LLM call.
    """
    lang = "ar" if _is_arabic(user_input) else "en"
    action_summary = _static_confirmation_text(tool_name, args, lang=lang)

    if tool_name == "delete_event" and args.get("_event_title") and args.get("_event_start"):
        event_title = args.get("_event_title", "(no title)")
        event_start = args.get("_event_start", "")
        if lang == "ar":
            return f"أنا على وشك حذف الحدث \"{event_title}\" نهائياً والمجدول في {event_start}. هل تريد المتابعة؟"
        return (
            f"I'm about to permanently delete \"{event_title}\" scheduled for {event_start}. "
            f"Are you sure you want me to proceed?"
        )

    event_context = ""
    if tool_name == "delete_event" and args.get("_event_title"):
        event_title = args.get("_event_title", "")
        event_start = args.get("_event_start", "")
        event_context = f"\n\nEvent details:\n  Title: {event_title}\n  Start: {event_start}"

    lang_instruction = (
        "أجب باللغة العربية الفصحى فقط. لا تستخدم الإنجليزية."
        if lang == "ar" else
        "Reply in English only."
    )
    _now = datetime.datetime.now(RIYADH_TZINFO)
    _date_ctx = (
        f"TODAY is {_now.strftime('%A, %B %d, %Y')} (Riyadh time). "
        f"TOMORROW is {(_now + datetime.timedelta(days=1)).strftime('%A, %B %d, %Y')}. "
        f"Use these dates when describing the action to the user — do NOT infer dates from timeMin/timeMax values."
    )
    prompt = (
        f"You are a calendar assistant. {_date_ctx}\n"
        f"The user just said: \"{user_input}\"\n"
        f"You are about to perform the following action: {action_summary}{event_context}\n\n"
        f"Write a single short, natural, conversational message asking the user to confirm "
        f"this action before you proceed. Be friendly and vary your phrasing — avoid always "
        f"ending with the same phrase like 'Is this correct?' or 'Shall I proceed?'. "
        f"Match the language and tone of the user's message. {lang_instruction} "
        f"Do NOT execute the action. Do NOT use bullet points or markdown. 1-2 sentences only.\n\n"
        f"CRITICAL RULES FOR THE CONFIRMATION MESSAGE:\n"
        f"1. ALWAYS include BOTH the start time AND end time when creating or updating an event "
        f"(e.g. 'from 1:00 PM to 2:00 PM'). Convert ISO timestamps to 12-hour human-readable format. "
        f"NEVER omit the end time if it was provided in the action summary.\n"
        f"2. Use FUTURE tense ONLY — phrases like 'I'm about to...', 'Shall I...', 'I'll schedule...'. "
        f"NEVER use past tense ('is now scheduled', 'has been created', 'I've added') — "
        f"this message is asking for permission, NOT confirming completion.\n"
        f"3. For delete confirmations with the event details provided above, always refer to the ACTUAL event details (title and start date), "
        f"not inferred dates. Say exactly what event you're about to delete."
    )

    try:
        result = llm.invoke([{"role": "user", "content": prompt}])
        reply = result.content.strip()
        if reply:
            return reply
    except Exception as e:
        print(f"  [HitL] LLM confirmation generation failed ({e}), using static fallback.")

    return action_summary


# ─── HitL state helpers ───────────────────────────────────────────────────────

async def restore_hitl_state(
    conn: Any,
    user_id: str,
    chat_id: str,
) -> None:
    """
    On the first message of a resumed session, check the last 3 DB rows for an
    unresolved HitL round and restore _router._pending_confirmations[chat_id] if found.
    """
    rows = await fetchall(
        conn,
        """
        SELECT role, content, tool_calls
        FROM chat_history
        WHERE user_id    = :user_id
          AND chat_id    = :chat_id
          AND agent_type = 'scheduler'
          AND is_deleted = 0
        ORDER BY sequence_number DESC
        FETCH FIRST 3 ROWS ONLY
        """,
        {"user_id": user_id, "chat_id": chat_id},
    )
    if len(rows) < 3:
        return
    last, second_last, third_last = rows[0], rows[1], rows[2]

    if last["role"] != "assistant":
        return
    if second_last["role"] != "tool":
        return
    if third_last["role"] != "assistant":
        return

    try:
        tool_content = json.loads(second_last["content"])
    except Exception:
        return

    if not isinstance(tool_content, dict):
        return
    if tool_content.get("status") != "awaiting_user_confirmation":
        return

    tool_name = tool_content.get("action")
    details = tool_content.get("details", {})
    args = _sanitize_tool_args(details)
    tool_calls = second_last.get("tool_calls")
    tool_id = tool_name
    if tool_calls:
        try:
            tc = json.loads(tool_calls) if isinstance(tool_calls, str) else tool_calls
            tool_id = tc.get("id", tool_name)
        except Exception:
            pass

    is_write = tool_name and tool_name in WRITE_TOOLS
    if is_write:
        _router._pending_confirmations[chat_id] = {
            "tool": tool_name,
            "args": args,
            "display_args": details if isinstance(details, dict) else {},
            "id": tool_id,
            "_ts": datetime.datetime.utcnow().timestamp(),
        }
        _router._awaiting_confirmations.add(chat_id)
        print(f"  [HitL] Restored pending confirmation from DB: {tool_name} {args}")


# ─── Human-in-the-loop intent classifier ─────────────────────────────────────

_CONFIRM_KEYWORDS = {
    "yes", "yeah", "yep", "yess", "yesss", "sure", "ok", "okay", "confirm", "proceed", "do it",
    "go ahead", "go", "absolutely", "definitely", "right", "correct", "affirmative",
    "اه", "آه", "نعم", "أكيد", "موافق", "تفضل", "صح", "ايوه",
    "يلا", "اوكي", "أوكي", "اوك", "تمام", "ماشي", "عملها", "عمله",
    "حسناً", "حسنا", "بالطبع", "طيب", "احجزها", "نفذ", "أكمل", "واصل", "كمل", "اوكيه",
}
_DENY_KEYWORDS = {
    "no", "nope", "nah", "cancel", "don't", "dont", "stop", "abort", "never", "negative",
    "لا", "الغ", "إلغاء", "لأ", "ما أبي", "لا تحجز", "وقف", "تراجع", "ألغِ",
}


def _classify_confirmation_intent(user_input: str, pending: dict) -> str:
    """
    Classify the user's reply to a confirmation request.
    """
    normalized = re.sub(r"[^\w\u0600-\u06FF\s]", " ", user_input.strip().lower())
    tokens = {t for t in normalized.split() if t}

    if "no" in tokens or "nope" in tokens or "nah" in tokens or "لا" in tokens:
        print("  [HitL] Intent: deny (explicit no)")
        return "deny"

    has_confirm = bool(tokens & _CONFIRM_KEYWORDS)
    has_deny = bool(tokens & _DENY_KEYWORDS)

    if has_confirm and not has_deny:
        print("  [HitL] Intent: confirm (keyword match)")
        return "confirm"
    if has_deny and not has_confirm:
        print("  [HitL] Intent: deny (keyword match)")
        return "deny"
    if has_confirm and has_deny:
        print("  [HitL] Intent: confirm (mixed keywords, preference)")
        return "confirm"

    tool_name = pending.get("tool", "action")
    args = pending.get("display_args", pending.get("args", {}))
    classification_prompt = (
        f"A calendar assistant just asked the user to confirm this pending action:\n"
        f"  Action: {tool_name}\n"
        f"  Details: {json.dumps(args, ensure_ascii=False)}\n\n"
        f"The user replied: \"{user_input}\"\n\n"
        f"Classify the user's reply as exactly one of:\n"
        f"  confirm — the user agrees to go ahead\n"
        f"  deny    — the user wants to cancel\n"
        f"  other   — the user is asking something new or changing their request entirely\n\n"
        f"Reply with one word only: confirm, deny, or other."
    )
    try:
        result = llm.invoke([{"role": "user", "content": classification_prompt}])
        response = result.content.strip().lower()
        if "confirm" in response:
            return "confirm"
        elif "deny" in response:
            return "deny"
        else:
            return "other"
    except Exception as e:
        print(f"  [HitL] LLM classification failed ({e}), defaulting to confirm.")
        return "confirm"


# ─── run_agent ────────────────────────────────────────────────────────────────

async def run_agent(
    conn: Any,
    user_id: str,
    chat_id: str,
    user_input: str,
) -> tuple:
    """
    Process one user turn and return (reply: str, mutated: bool).
    """
    memory = ConversationMemory()

    await restore_hitl_state(conn, user_id, chat_id)

    title = (user_input[:57] + "…") if len(user_input) > 57 else user_input
    existing = await fetchone(
        conn,
        """
        SELECT 1 AS x
        FROM chat_history
        WHERE chat_id    = :chat_id
          AND agent_type = 'scheduler'
        FETCH FIRST 1 ROWS ONLY
        """,
        {"chat_id": chat_id},
    )
    is_new_chat = existing is None
    await memory.add_user(conn, user_id, chat_id, user_input, chat_title=title if is_new_chat else None)

    mismatch_reply = _english_weekday_date_mismatch_reply(user_input)
    if mismatch_reply:
        _router._pending_confirmations.pop(chat_id, None)
        _router._awaiting_confirmations.discard(chat_id)
        return mismatch_reply, False

    await memory.load(conn, user_id, chat_id)

    MAX_CONTEXT_CHARS = 300_000
    memory.trim(MAX_CONTEXT_CHARS, reserve_chars=len(user_input))

    pending_for_chat = _router._pending_confirmations.get(chat_id, {})
    if pending_for_chat:
        pending_ts = pending_for_chat.get("_ts")
        if pending_ts and (datetime.datetime.utcnow().timestamp() - pending_ts) > 180:
            print("  [HitL] Pending confirmation expired — clearing.")
            _router._pending_confirmations.pop(chat_id, None)
            _router._awaiting_confirmations.discard(chat_id)
            pending_for_chat = {}

    if pending_for_chat and chat_id in _router._awaiting_confirmations:
        intent = _classify_confirmation_intent(user_input, pending_for_chat)
        print(f"  [HitL] Classified user intent as: {intent}")

        if intent == "confirm":
            pending = pending_for_chat.copy()
            _router._pending_confirmations.pop(chat_id, None)
            _router._awaiting_confirmations.discard(chat_id)

            tool_name = pending["tool"]
            args = _sanitize_tool_args(pending.get("args", {}))
            tool_id = pending.get("id", tool_name)

            if tool_name == "create_event":
                try:
                    if args.get("start_time") and not args.get("end_time"):
                        s2 = args["start_time"].rstrip("Z").split("+")[0]
                        dt = datetime.datetime.fromisoformat(s2)
                        args["end_time"] = (dt + datetime.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S")
                except Exception:
                    pass

            print(f"  [HitL] Confirmed — executing: {tool_name}")
            try:
                result = tools[tool_name].invoke(**(args or {}))
            except TypeError:
                result = tools[tool_name].invoke(args)

            if isinstance(result, str) and result.startswith("I need you to sign in to Microsoft"):
                return result, False

            if result is _router._NOT_CONNECTED_MSG or (
                isinstance(result, str)
                and not result.strip().startswith(("{" , "["))
                and ("not connected" in result.lower() or "can't access" in result.lower() or "outlook is not" in result.lower())
            ):
                return result, False

            serialized = json.dumps(result, ensure_ascii=False) if isinstance(result, (dict, list)) else str(result)
            await memory.add_tool(conn, user_id, chat_id, serialized, tool_call_id=tool_id)

            if tool_name in WRITE_TOOLS:
                event_title = pending.get("display_args", {}).get("_event_title", "")
                final_reply = _finalize_confirmed_delete_reply(tool_name, result, user_input, event_title=event_title)
                await memory.add_ai(conn, user_id, chat_id, final_reply)
                return final_reply, True

            state_messages = memory.get_messages()
            n_existing = len(state_messages)
            try:
                graph_result = await asyncio.wait_for(
                    asyncio.to_thread(app.invoke, {"messages": state_messages}),
                    timeout=300.0,
                )
            except asyncio.TimeoutError:
                raise TimeoutError("The assistant took too long to respond. Please try again.")
            new_msgs = graph_result["messages"][n_existing:]
            latest_ai = None
            hitl_triggered_after_confirm = False

            staging_data = _router._hitl_staging.get()
            if staging_data:
                _router._pending_confirmations[chat_id] = staging_data.copy()
                _router._hitl_staging.set({}) # Clear the context variable safely

            for m in new_msgs:
                if isinstance(m, ToolMessage):
                    try:
                        tc = json.loads(m.content)
                        if isinstance(tc, dict) and tc.get("status") == "awaiting_user_confirmation":
                            hitl_triggered_after_confirm = True
                    except Exception:
                        pass
                    await memory.add_tool(conn, user_id, chat_id, m.content, tool_call_id=getattr(m, "tool_call_id", None))
                elif isinstance(m, AIMessage):
                    if not hitl_triggered_after_confirm:
                        if _router._extract_tool_json(m.content) is None and not _is_raw_json(m.content) and not _is_bracket_placeholder(m.content):
                            await memory.add_ai(conn, user_id, chat_id, m.content)
                            latest_ai = m
            if hitl_triggered_after_confirm and _router._pending_confirmations.get(chat_id) and chat_id not in _router._awaiting_confirmations:
                confirmation_text = _generate_confirmation_text(
                    _router._pending_confirmations[chat_id]["tool"],
                    _router._pending_confirmations[chat_id].get(
                        "display_args",
                        _router._pending_confirmations[chat_id].get("args", {}),
                    ),
                    user_input=user_input,
                )
                await memory.add_ai(conn, user_id, chat_id, confirmation_text)
                _router._awaiting_confirmations.add(chat_id)
                return confirmation_text, False
            return (latest_ai.content if latest_ai else "Done."), True

        elif intent == "deny":
            print("  [HitL] Declined — clearing pending action.")
            declined_pending = pending_for_chat.copy()
            _router._pending_confirmations.pop(chat_id, None)
            _router._awaiting_confirmations.discard(chat_id)
            decline_text = (
                "Ok, this event will not be deleted."
                if not _is_arabic(user_input)
                else "حسناً، لن يتم حذف هذا الحدث."
            )
            if declined_pending.get("tool") in WRITE_TOOLS:
                await memory.add_ai(conn, user_id, chat_id, decline_text)
                return decline_text, False

        else:
            print("  [HitL] New intent detected — clearing pending action and handling as fresh request.")
            _router._pending_confirmations.pop(chat_id, None)
            _router._awaiting_confirmations.discard(chat_id)

    # ── Normal agent turn ─────────────────────────────────────────────────────
    state_messages = memory.get_messages()
    n_existing = len(state_messages)

    try:
        result = await asyncio.wait_for(
            asyncio.to_thread(app.invoke, {"messages": state_messages}),
            timeout=300.0,
        )
    except asyncio.TimeoutError:
        raise TimeoutError("The assistant took too long to respond. Please try again.")

    staging_data = _router._hitl_staging.get()
    if staging_data:
        _router._pending_confirmations[chat_id] = staging_data.copy()
        _router._hitl_staging.set({})

    new_messages = result["messages"][n_existing:]
    latest_ai = None
    hitl_triggered = False
    write_tool_called = False
    tool_msgs_in_turn = []
    for msg in new_messages:
        if isinstance(msg, ToolMessage):
            try:
                tc = json.loads(msg.content)
                if isinstance(tc, dict) and tc.get("status") == "awaiting_user_confirmation":
                    hitl_triggered = True
            except Exception:
                pass
            tool_msgs_in_turn.append(msg)
            await memory.add_tool(
                conn, user_id, chat_id,
                msg.content,
                tool_call_id=getattr(msg, "tool_call_id", None),
            )
        elif isinstance(msg, AIMessage):
            tool_json = _router._extract_tool_json(msg.content)
            if tool_json and tool_json.get("tool") in _WRITE_TOOL_NAMES:
                write_tool_called = True
            if not hitl_triggered:
                if not _is_internal_payload(msg.content):
                    await memory.add_ai(conn, user_id, chat_id, msg.content)
                    latest_ai = msg

    if hitl_triggered and _router._pending_confirmations.get(chat_id) and chat_id not in _router._awaiting_confirmations:
        confirmation_text = _generate_confirmation_text(
            _router._pending_confirmations[chat_id]["tool"],
            _router._pending_confirmations[chat_id].get(
                "display_args",
                _router._pending_confirmations[chat_id].get("args", {}),
            ),
            user_input=user_input,
        )
        await memory.add_ai(conn, user_id, chat_id, confirmation_text)
        _router._awaiting_confirmations.add(chat_id)
        return confirmation_text, False

    # ── Pre-action leak guard ───────────────────────────────────────────
    if (not hitl_triggered
            and not write_tool_called
            and latest_ai
            and (_is_pre_confirmation_question(latest_ai.content)
                 or _is_pre_execution_statement(latest_ai.content))):
        print("  [Guard] Pre-action text detected — re-invoking with proceed instruction.")
        proceed_injection = HumanMessage(
            content="Yes — proceed immediately. Call the tool right now without asking again."
        )
        state_messages_retry = memory.get_messages() + [proceed_injection]
        n_retry = len(state_messages_retry)
        try:
            retry_result = await asyncio.wait_for(
                asyncio.to_thread(app.invoke, {"messages": state_messages_retry}),
                timeout=300.0,
            )
        except asyncio.TimeoutError:
            raise TimeoutError("The assistant took too long to respond. Please try again.")
        staging_data = _router._hitl_staging.get()
        if staging_data:
            _router._pending_confirmations[chat_id] = staging_data.copy()
            _router._hitl_staging.set({}) # Clear the context variable safely
        retry_new = retry_result["messages"][n_retry:]
        retry_hitl = False
        retry_write_tool_called = False
        retry_latest_ai = None
        for msg in retry_new:
            if isinstance(msg, ToolMessage):
                try:
                    tc = json.loads(msg.content)
                    if isinstance(tc, dict) and tc.get("status") == "awaiting_user_confirmation":
                        retry_hitl = True
                except Exception:
                    pass
                await memory.add_tool(conn, user_id, chat_id, msg.content,
                                      tool_call_id=getattr(msg, "tool_call_id", None))
            elif isinstance(msg, AIMessage):
                tool_json = _router._extract_tool_json(msg.content)
                if tool_json and tool_json.get("tool") in _WRITE_TOOL_NAMES:
                    retry_write_tool_called = True
                if not retry_hitl:
                    if not _is_internal_payload(msg.content):
                        await memory.add_ai(conn, user_id, chat_id, msg.content)
                        retry_latest_ai = msg
        if retry_hitl and _router._pending_confirmations.get(chat_id) and chat_id not in _router._awaiting_confirmations:
            confirmation_text = _generate_confirmation_text(
                _router._pending_confirmations[chat_id]["tool"],
                _router._pending_confirmations[chat_id].get(
                    "display_args",
                    _router._pending_confirmations[chat_id].get("args", {}),
                ),
                user_input=user_input,
            )
            await memory.add_ai(conn, user_id, chat_id, confirmation_text)
            _router._awaiting_confirmations.add(chat_id)
            return confirmation_text, False
        if retry_latest_ai and not _is_internal_payload(retry_latest_ai.content):
            return retry_latest_ai.content, retry_write_tool_called

    # ── Hallucinated-success guard ────────────────────────────────────────────
    if (not hitl_triggered
            and not write_tool_called
            and latest_ai
            and _is_hallucinated_success(latest_ai.content)):
        print("  [Guard] Hallucinated success detected — re-invoking with correction instruction.")
        correction_injection = HumanMessage(
            content=(
                "You just claimed to have completed an action, but no tool was called. "
                "Do NOT narrate or confirm success — output the tool call JSON immediately."
            )
        )
        state_messages_retry = memory.get_messages() + [correction_injection]
        n_retry = len(state_messages_retry)
        try:
            retry_result = await asyncio.wait_for(
                asyncio.to_thread(app.invoke, {"messages": state_messages_retry}),
                timeout=300.0,
            )
        except asyncio.TimeoutError:
            raise TimeoutError("The assistant took too long to respond. Please try again.")
        staging_data = _router._hitl_staging.get()
        if staging_data:
            _router._pending_confirmations[chat_id] = staging_data.copy()
            _router._hitl_staging.set({})
        retry_new = retry_result["messages"][n_retry:]
        retry_hitl = False
        retry_write_tool_called = False
        retry_latest_ai = None
        for msg in retry_new:
            if isinstance(msg, ToolMessage):
                try:
                    tc = json.loads(msg.content)
                    if isinstance(tc, dict) and tc.get("status") == "awaiting_user_confirmation":
                        retry_hitl = True
                except Exception:
                    pass
                await memory.add_tool(conn, user_id, chat_id, msg.content,
                                      tool_call_id=getattr(msg, "tool_call_id", None))
            elif isinstance(msg, AIMessage):
                tool_json = _router._extract_tool_json(msg.content)
                if tool_json and tool_json.get("tool") in _WRITE_TOOL_NAMES:
                    retry_write_tool_called = True
                if not retry_hitl:
                    if not _is_internal_payload(msg.content):
                        await memory.add_ai(conn, user_id, chat_id, msg.content)
                        retry_latest_ai = msg
        if retry_hitl and _router._pending_confirmations.get(chat_id) and chat_id not in _router._awaiting_confirmations:
            confirmation_text = _generate_confirmation_text(
                _router._pending_confirmations[chat_id]["tool"],
                _router._pending_confirmations[chat_id].get(
                    "display_args",
                    _router._pending_confirmations[chat_id].get("args", {}),
                ),
                user_input=user_input,
            )
            await memory.add_ai(conn, user_id, chat_id, confirmation_text)
            _router._awaiting_confirmations.add(chat_id)
            return confirmation_text, False
        if retry_latest_ai and not _is_internal_payload(retry_latest_ai.content):
            return retry_latest_ai.content, retry_write_tool_called

    if _router._pending_confirmations.get(chat_id) and chat_id not in _router._awaiting_confirmations:
        _router._awaiting_confirmations.add(chat_id)

    if latest_ai and not _is_internal_payload(latest_ai.content):
        return latest_ai.content, write_tool_called
    return "I wasn't able to generate a proper response. Please try again.", False
    if _is_arabic(user_input):
        return "عذرًا، لم أتمكن من معالجة طلبك بشكل صحيح. يرجى المحاولة مرة أخرى.", False
    return "I ran into an internal layout glitch processing that request. Could you please try again?", False