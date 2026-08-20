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
from orchestrator import degeneration as _degen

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
Classify the user's LATEST request into exactly one category. Reply with JSON only — no prose.

Reply shape: {{"intent": "<category>", "secondary": "<category>" or null}}

"secondary" is for messages that clearly ask for TWO different things — typically an
action this chat cannot perform (tasks / scheduling / document lookup) combined with a
question that can simply be answered. In that case:
  - "intent"    = the part that can be answered here (usually "general")
  - "secondary" = the action the user also asked for
Use null for "secondary" whenever the message asks for only one thing.

Categories:
- "scheduling" : calendar, meetings, events, appointments, schedule, reschedule, book, cancel a meeting, check agenda
- "tasks"      : personal to-do list, action items, follow-ups — "add a task", "what are my tasks", "mark X done", "remind me to", task priority/status updates (NOT calendar events)
- "document"   : asks about the contents of a document, file, policy text, report, attachment, "what does the document say", "summarize this file", document search / lookup
- "general"    : everything else — the default. Any work question at all: writing and drafting, research, explanations, technical and coding help, analysis, planning, advice, HR or process questions asked in general terms, and ordinary conversation. When in doubt, choose "general".

Few-shot examples:
"schedule a meeting tomorrow at 3pm"          → {{"intent": "scheduling", "secondary": null}}
"ما اجتماعاتي اليوم"                          → {{"intent": "scheduling", "secondary": null}}
"cancel my Tuesday meeting"                   → {{"intent": "scheduling", "secondary": null}}
"احذف اجتماع الثلاثاء"                         → {{"intent": "scheduling", "secondary": null}}
"add a task to review the budget"             → {{"intent": "tasks", "secondary": null}}
"what are my tasks for today"                 → {{"intent": "tasks", "secondary": null}}
"mark the report task as done"                → {{"intent": "tasks", "secondary": null}}
"أضف مهمة لمراجعة التقرير"                      → {{"intent": "tasks", "secondary": null}}
"ما هي مهامي اليوم"                            → {{"intent": "tasks", "secondary": null}}
"what does the vacation policy document say"  → {{"intent": "document", "secondary": null}}
"summarize the attached report"               → {{"intent": "document", "secondary": null}}
"ابحث في الوثائق عن سياسة الإجازات"            → {{"intent": "document", "secondary": null}}
"لخص لي الملف"                                  → {{"intent": "document", "secondary": null}}
"draft a memo to the team"                    → {{"intent": "general", "secondary": null}}
"why is my Terraform plan failing"            → {{"intent": "general", "secondary": null}}
"explain the difference between Kafka and RabbitMQ" → {{"intent": "general", "secondary": null}}
"help me prepare for a difficult client call" → {{"intent": "general", "secondary": null}}
"اكتب لي بريدًا إلكترونيًا للعميل"                 → {{"intent": "general", "secondary": null}}
"how much annual leave do I get"              → {{"intent": "general", "secondary": null}}

Mixed requests — one answerable question plus one action:
"Add a task to review the budget and tell me about SpaceX" → {{"intent": "general", "secondary": "tasks"}}
"remind me to call the client, and what is a RACI matrix?" → {{"intent": "general", "secondary": "tasks"}}
"أضف مهمة لمراجعة الميزانية وأخبرني عن الذكاء الاصطناعي"      → {{"intent": "general", "secondary": "tasks"}}

Follow-ups — use the conversation above to resolve what the user means. A short reply
that continues the previous topic inherits that topic's category:
prior turn was about tasks, latest "Yes, add one for tomorrow at 2pm" → {{"intent": "tasks", "secondary": null}}
prior turn was about tasks, latest "نعم أضف واحدة غدًا"              → {{"intent": "tasks", "secondary": null}}
prior turn was about the calendar, latest "make it 4pm instead"      → {{"intent": "scheduling", "secondary": null}}

Conversation so far (oldest first; may be empty):
{history}
{prior_context}
Latest request: "{message}"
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


_VALID_INTENTS = ("scheduling", "tasks", "document", "general")

# How many prior turns the classifier sees. Enough to resolve "yes, add one for
# tomorrow" against the turn that prompted it, short enough to stay a cheap call.
_CLASSIFIER_HISTORY_TURNS = 6
_CLASSIFIER_HISTORY_CHARS = 300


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


def _format_history(history: list[dict[str, str]] | None) -> str:
    """Render the tail of the conversation for the classifier prompt."""
    if not history:
        return "(no previous turns)"
    lines: list[str] = []
    for turn in history[-_CLASSIFIER_HISTORY_TURNS:]:
        role = str(turn.get("role") or "user").strip()
        content = " ".join(str(turn.get("content") or "").split())
        if not content:
            continue
        if len(content) > _CLASSIFIER_HISTORY_CHARS:
            content = content[:_CLASSIFIER_HISTORY_CHARS] + "…"
        lines.append(f"{role}: {content}")
    return "\n".join(lines) if lines else "(no previous turns)"


# A follow-up that leans on the previous turn is short — "yes, add one for
# tomorrow at 2pm". Long messages carry their own intent and should not inherit.
_FOLLOW_UP_MAX_WORDS = 12


def _inherit_prior_intent(message: str, prior_redirect: str | None) -> str | None:
    """Intent carried over from the previous redirect, for the keyword fallback.

    The keyword table only ever sees the current message, so "Yes, add one for
    tomorrow at 2pm" scores as "general" and the user never reaches the feature
    they were just pointed at. When the previous assistant turn was a redirect
    and this message is a short continuation, inherit that redirect's intent.
    The LLM classifier gets the same context far more precisely via the prompt;
    this only covers the path where that call failed.
    """
    if not prior_redirect:
        return None
    if len(message.split()) > _FOLLOW_UP_MAX_WORDS:
        return None
    return {"tasks": "tasks", "scheduler": "scheduling", "rag": "document"}.get(prior_redirect)


async def _classify_intent(
    co: cohere.AsyncClient,
    message: str,
    history: list[dict[str, str]] | None = None,
    prior_redirect: str | None = None,
) -> tuple[str, str | None]:
    """Return (intent, secondary_intent).

    `intent` is one of 'scheduling', 'tasks', 'document', 'general'. `secondary`
    is a second intent present in the same message (or None) — a mixed request
    like "add a task to review the budget and tell me about SpaceX" answers the
    general half in chat and surfaces the task half as a redirect, instead of
    silently dropping one of them.

    `history` and `prior_redirect` give the classifier the conversation context
    US-02 requires: a bare follow-up ("Yes, add one for tomorrow at 2pm") means
    nothing on its own and used to fall through to the general agent.

    NOTE (develop_v11): The Calendar & Scheduling module is hidden for the
    client live version, so any 'scheduling' intent is downgraded to 'general'
    here — this answers in-chat instead of redirecting to the now-hidden
    /calendar page. Remove the `_disable_scheduling` coercion to restore the
    scheduler redirect.
    """
    model  = os.environ.get("COHERE_MODEL", "command-a-03-2025")
    prior_context = (
        f"The assistant's previous reply redirected the user to: {prior_redirect}\n"
        if prior_redirect else ""
    )
    prompt = _CLASSIFIER_PROMPT.format(
        message=message.replace('"', "'"),
        history=_format_history(history),
        prior_context=prior_context,
    )
    try:
        # Classification is a deterministic labelling job, not generation:
        # temperature 0 so the same message always routes the same way, and a
        # tight token cap because the reply is a two-key JSON object.
        response = await co.chat(
            message=prompt,
            model=model,
            temperature=0.0,
            max_tokens=48,
        )
        raw = response.text.strip()
        match = re.search(r'\{[^}]+\}', raw)
        if match:
            parsed = json.loads(match.group())
            intent = str(parsed.get("intent", "")).lower()
            secondary = str(parsed.get("secondary") or "").lower() or None
            if secondary not in _VALID_INTENTS or secondary == intent:
                secondary = None
            if intent in _VALID_INTENTS:
                logger.debug("Classifier → %s (secondary=%s) (LLM)", intent, secondary)
                return _disable_scheduling(intent), _disable_secondary(secondary)
    except Exception as exc:
        logger.warning("LLM classifier failed (%s) — using keyword fallback", exc)

    intent = _keyword_classify(message)
    if intent == "general":
        inherited = _inherit_prior_intent(message, prior_redirect)
        if inherited:
            logger.debug("Classifier → %s (inherited from prior redirect)", inherited)
            return _disable_scheduling(inherited), None
    logger.debug("Classifier → %s (keywords)", intent)
    return _disable_scheduling(intent), None


def _disable_scheduling(intent: str) -> str:
    """Calendar & Scheduling module is hidden for the client live version
    (develop_v11) — route scheduling requests to the general in-chat agent so
    the orchestrator never emits a redirect to the hidden /calendar page."""
    return "general" if intent == "scheduling" else intent


def _disable_secondary(secondary: str | None) -> str | None:
    """Same hidden-module rule for the secondary intent: a scheduling side-ask
    must not produce a redirect button to /calendar. Drop it instead of
    downgrading — 'general' is meaningless as a secondary."""
    return None if secondary == "scheduling" else secondary


async def _last_redirect_target(conn: Any, chat_id: str) -> str | None:
    """The redirect target of the most recent assistant turn, if it was a pure one.

    Read from action_type rather than inferred from the reply text, so the
    signal survives copy changes and translation.

    Only a bare "redirect:<target>" counts. A mixed turn is stored under
    _MIXED_ACTION_PREFIX ("general+redirect:<target>") and deliberately does NOT
    match: there the assistant *answered* the user and merely offered a side
    route, so a short follow-up ("tell me more") is continuing the answer, not
    accepting the route. Treating it as a redirect made every follow-up to a
    mixed request inherit the action intent and get bounced to Tasks.
    """
    if not chat_id:
        return None
    try:
        row = await fetchone(
            conn,
            """
            SELECT action_type FROM chat_history
            WHERE chat_id = :chat_id AND role = 'assistant' AND is_deleted = 0
            ORDER BY sequence_number DESC
            FETCH FIRST 1 ROWS ONLY
            """,
            {"chat_id": chat_id},
        )
    except Exception:
        logger.exception("Failed to read last redirect for chat %s", chat_id)
        return None
    action = str((row or {}).get("action_type") or "")
    return action[len("redirect:"):] if action.startswith("redirect:") else None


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


# Marks a turn that answered the user AND offered a side route. Distinct from a
# bare "redirect:" so _last_redirect_target can tell the two apart; the prefix
# still ends in "redirect:<target>" so the client parses the target the same way.
# How much new text to accumulate between degeneration checks while streaming.
_DEGEN_CHECK_EVERY_CHARS = 400

# Marker consumed by localizeError() on the client, which maps it to the
# "could not process response, please rephrase" copy in both languages.
_DEGENERATE_REPLY_ERROR = "The reply was malformed and has been discarded."


_MIXED_ACTION_PREFIX = "general+redirect:"


def _mixed_action_type(side_redirect: str | None) -> str:
    """action_type for an in-chat answer, with or without a secondary redirect."""
    return f"{_MIXED_ACTION_PREFIX}{side_redirect}" if side_redirect else "general"


def _secondary_redirect(secondary: str | None, attachments: list[dict]) -> str | None:
    """Redirect target for the action half of a mixed request, or None.

    Mirrors the primary-intent routing rules: a document side-ask is already
    satisfied when files are attached to this chat, so it earns no button.
    """
    if secondary == "tasks":
        return "tasks"
    if secondary == "document" and not attachments:
        return "rag"
    return None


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

    prior_redirect = await _last_redirect_target(conn, chat_id)
    intent, secondary = await _classify_intent(co, message, history, prior_redirect)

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
    # A mixed request ("add a task … and tell me about X") is answered here for
    # the answerable half, and the action half becomes a redirect button — the
    # user is never told an action happened that did not happen, and never
    # loses the route to the feature they asked for.
    side_redirect = _secondary_redirect(secondary, atts)
    reply = await _general.run(co, message, history, attachments=atts)

    # Same gate as the streaming path — see orchestrate_stream.
    reason = _degen.rejection_reason(message, reply)
    if reason:
        logger.warning(
            "Discarding %s reply for chat %s (%d chars)", reason, chat_id, len(reply)
        )
        return {
            "reply": _DEGENERATE_REPLY_ERROR,
            "agent_used": "general",
            "chat_id": chat_id,
            "sources": [],
            "redirect_to": None,
            "error": reason,
        }

    try:
        await _persist_turn(
            conn, user_id=user_id, chat_id=chat_id, role="assistant",
            content=reply, action_type=_mixed_action_type(side_redirect),
            chat_title=None,
        )
    except Exception:
        logger.exception("Failed to persist general reply for chat %s", chat_id)
    return {
        "reply":       reply,
        "agent_used":  "general",
        "chat_id":     chat_id,
        "sources":     [],
        "redirect_to": side_redirect,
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
    prior_redirect = await _last_redirect_target(conn, chat_id)
    intent, secondary = await _classify_intent(co, message, history, prior_redirect)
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
    # See the non-stream path: a mixed request answers its answerable half here
    # and carries the action half out as a redirect button on the done frame.
    side_redirect = _secondary_redirect(secondary, atts)
    full_reply = ""
    # A degenerating generation is worth catching mid-flight rather than at the
    # end: every further token is billed and makes the wall of nonsense longer.
    # Re-checked every _DEGEN_CHECK_EVERY_CHARS, since the detector needs a
    # reasonable sample before it can say anything.
    next_check_at = _DEGEN_CHECK_EVERY_CHARS
    aborted_reason = None
    async for token in _general.stream_run(co, message, history, attachments=atts):
        full_reply += token
        if len(full_reply) >= next_check_at:
            next_check_at = len(full_reply) + _DEGEN_CHECK_EVERY_CHARS
            if _degen.is_degenerate(full_reply):
                aborted_reason = "degenerate"
                break
        yield _json.dumps({"token": token})

    # The language check needs the finished reply — a correct Arabic answer can
    # open with a quoted English term.
    reason = aborted_reason or _degen.rejection_reason(message, full_reply)
    if reason:
        # Nothing is persisted: a reply the user was never meant to read must not
        # come back when the thread is reloaded, and must not enter the history
        # the next turn is classified against. The client swaps the streamed
        # bubble for its standard error card, which offers Retry.
        logger.warning(
            "Discarding %s reply for chat %s (%d chars)", reason, chat_id, len(full_reply)
        )
        yield _json.dumps({"error": _DEGENERATE_REPLY_ERROR})
        return

    if full_reply.strip():
        try:
            await _persist_turn(
                conn, user_id=user_id, chat_id=chat_id, role="assistant",
                content=full_reply,
                action_type=_mixed_action_type(side_redirect),
                chat_title=None,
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
        "redirect_to": side_redirect,
    })
