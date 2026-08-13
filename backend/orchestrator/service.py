"""Orchestrator service — classify intent and route to the right agent.

New routing model
─────────────────
The orchestrator no longer dispatches to the RAG or Scheduler backends. Instead
it answers from the LLM directly when it can, and otherwise produces a
"redirect" response that the frontend uses to navigate to the dedicated page:

  general                                 → LLM answers in chat (general agent)
  document   + attachments in current chat → LLM answers in chat using the
                                             attached document(s) as context
  document   + no attachments              → reply asks user to use the RAG
                                             page;  redirect_to = "rag"
  scheduling                               → reply asks user to use the
                                             scheduler page; redirect_to = "scheduler"

Classification still runs as a single cheap LLM call with a keyword fallback.
The HitL fast-path for the scheduler is removed because the scheduler is no
longer invoked from here.
"""

from __future__ import annotations

import datetime
import json
import logging
import os
import re
import uuid
from typing import Any

import cohere

from db.pool import execute, fetchone

from orchestrator.agents import general as _general

logger = logging.getLogger(__name__)


def _json_default(obj):
    if isinstance(obj, (datetime.datetime, datetime.date)):
        return obj.isoformat()
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


# ── Cohere client factory ─────────────────────────────────────────────────────

def _get_cohere_client() -> cohere.AsyncClient:
    base_url: str | None = os.environ.get("COHERE_BASE_URL") or None
    return cohere.AsyncClient(
        api_key=os.environ["COHERE_API_KEY"],
        base_url=base_url,
    )


# ── Intent classification ─────────────────────────────────────────────────────

_CLASSIFIER_PROMPT = """\
Classify this user request into exactly one category. Reply with JSON only — no prose.

Categories:
- "scheduling" : calendar, meetings, events, appointments, schedule, reschedule, book, cancel a meeting, check agenda
- "tasks"      : personal to-do list, action items, follow-ups — "add a task", "what are my tasks", "mark X done", "remind me to", task priority/status updates (NOT calendar events)
- "document"   : asks about the contents of a document, file, policy text, report, attachment, "what does the document say", "summarize this file", document search / lookup
- "general"    : everything else — the default. Any work question at all: writing and drafting, research, explanations, technical and coding help, analysis, planning, advice, HR or process questions asked in general terms, and ordinary conversation. When in doubt, choose "general".

Few-shot examples:
"schedule a meeting tomorrow at 3pm"          → {{"intent": "scheduling"}}
"ما اجتماعاتي اليوم"                          → {{"intent": "scheduling"}}
"cancel my Tuesday meeting"                   → {{"intent": "scheduling"}}
"احذف اجتماع الثلاثاء"                         → {{"intent": "scheduling"}}
"add a task to review the budget"             → {{"intent": "tasks"}}
"what are my tasks for today"                 → {{"intent": "tasks"}}
"mark the report task as done"                → {{"intent": "tasks"}}
"أضف مهمة لمراجعة التقرير"                      → {{"intent": "tasks"}}
"ما هي مهامي اليوم"                            → {{"intent": "tasks"}}
"what does the vacation policy document say"  → {{"intent": "document"}}
"summarize the attached report"               → {{"intent": "document"}}
"ابحث في الوثائق عن سياسة الإجازات"            → {{"intent": "document"}}
"لخص لي الملف"                                  → {{"intent": "document"}}
"draft a memo to the team"                    → {{"intent": "general"}}
"why is my Terraform plan failing"            → {{"intent": "general"}}
"explain the difference between Kafka and RabbitMQ" → {{"intent": "general"}}
"help me prepare for a difficult client call" → {{"intent": "general"}}
"اكتب لي بريدًا إلكترونيًا للعميل"                 → {{"intent": "general"}}
"how much annual leave do I get"              → {{"intent": "general"}}

Request: "{message}"
JSON:"""

_SCHEDULING_KEYWORDS = {
    # English
    "schedule", "meeting", "appointment", "calendar", "event", "reschedule",
    "book a", "cancel meeting", "delete meeting", "create event", "add event",
    "what's on my", "my agenda", "my schedule", "free slot", "availability",
    # Arabic
    "جدول", "اجتماع", "موعد", "تقويم", "حدث", "إلغاء اجتماع", "احذف اجتماع",
    "أضف اجتماع", "جدولة", "مواعيدي", "أحداث اليوم",
}
_DOCUMENT_KEYWORDS = {
    # English
    "document", "policy document", "report", "according to the", "what does the document",
    "in the file", "knowledge base", "uploaded", "attached", "attachment",
    "this pdf", "this docx", "summarize the", "summarise the", "find in the document",
    # Arabic
    "وثيقة", "ملف", "المرفق", "المرفقات", "ابحث في الوثيقة", "حسب الوثيقة",
    "قاعدة المعرفة", "لخص الملف", "لخص المستند",
}
_TASK_KEYWORDS = {
    # English — phrased to avoid colliding with scheduling ("event"/"meeting")
    "task", "tasks", "to-do", "todo", "to do list", "action item", "follow up",
    "follow-up", "remind me to", "add a task", "my tasks", "mark done",
    "mark as done", "in progress",
    # Arabic
    "مهمة", "مهام", "مهامي", "قائمة المهام", "ذكرني", "أضف مهمة", "حدد كمنجز",
    "قيد التنفيذ",
}


def _keyword_classify(message: str) -> str:
    lower = message.lower()
    # Tasks first — "task" is a more specific signal than the broad scheduling
    # keywords ("schedule", "agenda") that often co-occur in to-do phrasing.
    if any(kw in lower for kw in _TASK_KEYWORDS):
        return "tasks"
    if any(kw in lower for kw in _SCHEDULING_KEYWORDS):
        return "scheduling"
    if any(kw in lower for kw in _DOCUMENT_KEYWORDS):
        return "document"
    return "general"


async def _classify_intent(co: cohere.AsyncClient, message: str) -> str:
    """Return 'scheduling', 'tasks', 'document', or 'general'.

    NOTE (develop_v11): The Calendar & Scheduling module is hidden for the
    client live version, so any 'scheduling' intent is downgraded to 'general'
    here — this answers in-chat instead of redirecting to the now-hidden
    /calendar page. Remove the `_disable_scheduling` coercion to restore the
    scheduler redirect.
    """
    model  = os.environ.get("COHERE_MODEL", "command-a-03-2025")
    prompt = _CLASSIFIER_PROMPT.format(message=message.replace('"', "'"))
    try:
        # Classification is a deterministic labelling job, not generation:
        # temperature 0 so the same message always routes the same way, and a
        # tight token cap because the reply is a one-key JSON object.
        response = await co.chat(
            message=prompt,
            model=model,
            temperature=0.0,
            max_tokens=32,
        )
        raw = response.text.strip()
        match = re.search(r'\{[^}]+\}', raw)
        if match:
            parsed = json.loads(match.group())
            intent = str(parsed.get("intent", "")).lower()
            if intent in ("scheduling", "tasks", "document", "general"):
                logger.debug("Classifier → %s (LLM)", intent)
                return _disable_scheduling(intent)
    except Exception as exc:
        logger.warning("LLM classifier failed (%s) — using keyword fallback", exc)

    intent = _keyword_classify(message)
    logger.debug("Classifier → %s (keywords)", intent)
    return _disable_scheduling(intent)


def _disable_scheduling(intent: str) -> str:
    """Calendar & Scheduling module is hidden for the client live version
    (develop_v11) — route scheduling requests to the general in-chat agent so
    the orchestrator never emits a redirect to the hidden /calendar page."""
    return "general" if intent == "scheduling" else intent


# ── Redirect copy ─────────────────────────────────────────────────────────────

def _redirect_text(target: str, message: str) -> str:
    """Bilingual redirect copy. Picks language from the user's message."""
    is_arabic = bool(re.search(r"[؀-ۿ]", message))
    if target == "scheduler":
        return (
            "يبدو أن طلبك يتعلق بالتقويم أو المواعيد. سأوجهك إلى وكيل الجدولة لإتمامه."
            if is_arabic else
            "It looks like your request is about calendar or scheduling. "
            "I'll redirect you to the Scheduler agent so we can handle it there."
        )
    if target == "rag":
        return (
            "سؤالك يتعلق بمحتوى وثيقة، ولكن لم يتم إرفاق أي ملف في هذه المحادثة. "
            "سأوجهك إلى وكيل الاستشارات للبحث في قاعدة المعرفة."
            if is_arabic else
            "Your question is about document content, but no file has been attached "
            "in this chat. I'll redirect you to the Consultation agent so you "
            "can search the knowledge base."
        )
    if target == "tasks":
        return (
            "يبدو أن طلبك يتعلق بمهامك الشخصية. سأوجهك إلى صفحة المهام لإدارتها هناك."
            if is_arabic else
            "It looks like your request is about your personal tasks. "
            "I'll redirect you to the Tasks page so you can manage them there."
        )
    return ""


# ── chat_history helpers ──────────────────────────────────────────────────────

_CHAT_TITLE_MAX = 80


async def _next_sequence(conn: Any, chat_id: str) -> int:
    row = await fetchone(
        conn,
        """
        SELECT COALESCE(MAX(sequence_number), 0) + 1 AS next_seq
        FROM chat_history
        WHERE chat_id = :chat_id
        """,
        {"chat_id": chat_id},
    )
    return int(row["next_seq"]) if row else 1


async def _persist_turn(
    conn: Any,
    *,
    user_id: str,
    chat_id: str,
    role: str,
    content: str,
    action_type: str | None,
    chat_title: str | None,
) -> None:
    seq = await _next_sequence(conn, chat_id)
    await execute(
        conn,
        """
        INSERT INTO chat_history
            (message_id, chat_id, user_id, agent_type, agent_id,
             sequence_number, role, content, action_type, chat_title,
             trainer_processed, is_deleted, created_at)
        VALUES
            (:message_id, :chat_id, :user_id, 'general', NULL,
             :sequence_number, :role, :content, :action_type, :chat_title,
             0, 0, SYSTIMESTAMP)
        """,
        {
            "message_id": str(uuid.uuid4()),
            "chat_id": chat_id,
            "user_id": user_id,
            "sequence_number": seq,
            "role": role,
            "content": content,
            "action_type": action_type,
            "chat_title": chat_title,
        },
    )


def _derive_title(message: str) -> str:
    cleaned = " ".join((message or "").split())
    return cleaned[:_CHAT_TITLE_MAX] if cleaned else ""


def _normalize_attachments(attachments: list[Any] | None) -> list[dict]:
    """Coerce Pydantic Attachment objects (or already-dicts) to plain dicts."""
    if not attachments:
        return []
    out: list[dict] = []
    for a in attachments:
        if hasattr(a, "model_dump"):
            out.append(a.model_dump())
        elif isinstance(a, dict):
            out.append(a)
    return out


async def _chat_has_prior_upload(conn: Any, chat_id: str) -> bool:
    """True if a file_card row exists in this chat — i.e. the user has
    uploaded a document at some point in this conversation. Used as a safety
    net so a 'document' intent on a follow-up turn (where the FE may have
    failed to replay the attachment) doesn't get redirected to the RAG page
    mid-conversation."""
    if not chat_id:
        return False
    try:
        row = await fetchone(
            conn,
            """
            SELECT 1 AS x FROM chat_history
            WHERE chat_id = :chat_id AND action_type = 'file_card'
            FETCH FIRST 1 ROWS ONLY
            """,
            {"chat_id": chat_id},
        )
        return bool(row)
    except Exception:
        logger.exception("Failed to check prior uploads for chat %s", chat_id)
        return False


# ── Main orchestration entry point ────────────────────────────────────────────

async def orchestrate(
    conn: Any,
    *,
    user_id: str,
    user_role: str = "user",
    chat_id: str,
    message: str,
    history: list[dict[str, str]],
    attachments: list[Any] | None = None,
) -> dict[str, Any]:
    """Classify the user's message and produce a reply or redirect."""
    co = _get_cohere_client()
    atts = _normalize_attachments(attachments)

    intent = await _classify_intent(co, message)

    # Persist the user turn (title only on first turn). We look specifically
    # for a prior user/assistant row so pre-existing file_card / tool rows
    # written by /orchestrator/upload-event don't count as "first turn" and
    # let the actual prompt be the title source.
    existing = await fetchone(
        conn,
        """
        SELECT 1 AS x FROM chat_history
        WHERE chat_id = :chat_id AND role IN ('user', 'assistant')
        FETCH FIRST 1 ROWS ONLY
        """,
        {"chat_id": chat_id},
    )
    first_turn_title = None if existing else _derive_title(message)
    try:
        await _persist_turn(
            conn,
            user_id=user_id,
            chat_id=chat_id,
            role="user",
            content=message,
            action_type=intent,
            chat_title=first_turn_title,
        )
    except Exception:
        logger.exception("Failed to persist user turn for chat %s", chat_id)

    # ── Redirect cases ───────────────────────────────────────────────────────
    if intent == "scheduling":
        reply = _redirect_text("scheduler", message)
        try:
            await _persist_turn(
                conn, user_id=user_id, chat_id=chat_id, role="assistant",
                content=reply, action_type="redirect:scheduler", chat_title=None,
            )
        except Exception:
            logger.exception("Failed to persist scheduler redirect for chat %s", chat_id)
        return {
            "reply":       reply,
            "agent_used":  "redirect",
            "chat_id":     chat_id,
            "sources":     [],
            "redirect_to": "scheduler",
        }

    if intent == "tasks":
        reply = _redirect_text("tasks", message)
        try:
            await _persist_turn(
                conn, user_id=user_id, chat_id=chat_id, role="assistant",
                content=reply, action_type="redirect:tasks", chat_title=None,
            )
        except Exception:
            logger.exception("Failed to persist tasks redirect for chat %s", chat_id)
        return {
            "reply":       reply,
            "agent_used":  "redirect",
            "chat_id":     chat_id,
            "sources":     [],
            "redirect_to": "tasks",
        }

    if intent == "document" and not atts:
        # Safety net: once a user has uploaded a document in this chat, never
        # redirect them to the RAG page for the rest of the conversation —
        # answer in-chat from history even if the FE failed to replay the
        # extracted text.
        if await _chat_has_prior_upload(conn, chat_id):
            logger.debug("Suppressing RAG redirect for chat %s — prior upload present", chat_id)
        else:
            reply = _redirect_text("rag", message)
            try:
                await _persist_turn(
                    conn, user_id=user_id, chat_id=chat_id, role="assistant",
                    content=reply, action_type="redirect:rag", chat_title=None,
                )
            except Exception:
                logger.exception("Failed to persist rag redirect for chat %s", chat_id)
            return {
                "reply":       reply,
                "agent_used":  "redirect",
                "chat_id":     chat_id,
                "sources":     [],
                "redirect_to": "rag",
            }

    # ── In-chat answer (general OR document with attachments) ────────────────
    reply = await _general.run(co, message, history, attachments=atts)
    try:
        await _persist_turn(
            conn, user_id=user_id, chat_id=chat_id, role="assistant",
            content=reply, action_type="general", chat_title=None,
        )
    except Exception:
        logger.exception("Failed to persist general reply for chat %s", chat_id)
    return {
        "reply":       reply,
        "agent_used":  "general",
        "chat_id":     chat_id,
        "sources":     [],
        "redirect_to": None,
    }


# ── Streaming orchestration (SSE) ─────────────────────────────────────────────

async def orchestrate_stream(
    conn: Any,
    *,
    user_id: str,
    user_role: str = "user",
    chat_id: str,
    message: str,
    history: list[dict[str, str]],
    attachments: list[Any] | None = None,
):
    """Async generator — classify intent and stream the reply (or redirect) as SSE events."""
    import json as _json

    co = _get_cohere_client()
    atts = _normalize_attachments(attachments)

    yield _json.dumps({"status": "Classifying intent…"})
    intent = await _classify_intent(co, message)
    yield _json.dumps({"status": f"Routing: {intent}"})

    # Persist the user turn
    existing = await fetchone(
        conn,
        "SELECT 1 AS x FROM chat_history WHERE chat_id = :chat_id FETCH FIRST 1 ROWS ONLY",
        {"chat_id": chat_id},
    )
    first_turn_title = None if existing else _derive_title(message)
    try:
        await _persist_turn(
            conn,
            user_id=user_id,
            chat_id=chat_id,
            role="user",
            content=message,
            action_type=intent,
            chat_title=first_turn_title,
        )
    except Exception:
        logger.exception("Failed to persist user turn for chat %s (stream)", chat_id)

    # Safety net: never redirect a "document" follow-up out of a chat that
    # already has an upload in it — answer in-chat instead. See the non-stream
    # path for the rationale.
    document_redirect = (
        intent == "document"
        and not atts
        and not await _chat_has_prior_upload(conn, chat_id)
    )

    # ── Redirect cases — stream the canned message and emit done with redirect_to
    if intent in ("scheduling", "tasks") or document_redirect:
        target = (
            "scheduler" if intent == "scheduling"
            else "tasks" if intent == "tasks"
            else "rag"
        )
        reply = _redirect_text(target, message)
        try:
            await _persist_turn(
                conn, user_id=user_id, chat_id=chat_id, role="assistant",
                content=reply, action_type=f"redirect:{target}", chat_title=None,
            )
        except Exception:
            logger.exception("Failed to persist redirect for chat %s (stream)", chat_id)
        # Single-token emit so the FE renders the message before the done event.
        yield _json.dumps({"token": reply})
        yield _json.dumps({
            "done": True,
            "agent_used": "redirect",
            "chat_id": chat_id,
            "sources": [],
            "redirect_to": target,
        })
        return

    # ── General / document-with-attachments: true Cohere token streaming ─────
    full_reply = ""
    async for token in _general.stream_run(co, message, history, attachments=atts):
        full_reply += token
        yield _json.dumps({"token": token})

    if full_reply.strip():
        try:
            await _persist_turn(
                conn, user_id=user_id, chat_id=chat_id, role="assistant",
                content=full_reply, action_type="general", chat_title=None,
            )
        except Exception:
            logger.exception("Failed to persist general reply for chat %s (stream)", chat_id)
    else:
        logger.warning("Stream produced empty reply for chat %s — skipping DB persist", chat_id)

    yield _json.dumps({
        "done": True,
        "agent_used": "general",
        "chat_id": chat_id,
        "sources": [],
        "redirect_to": None,
    })
