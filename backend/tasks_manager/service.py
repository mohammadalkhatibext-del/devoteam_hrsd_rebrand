"""service.py
────────────
Primary entry point for the scheduling agent.

All public functions are async and accept an Oracle connection + user_id so
that conversation history is persisted in the chat_history table
(agent_type = 'tasks') instead of flat JSON files on disk.

NOTE: Despite some legacy 'scheduler' naming inherited from the original code
(this file used to live alongside the AI Scheduler), this module is the
Task Manager backend. agent_type is 'tasks' so chat_history rows do NOT
collide with the AI Scheduler (which uses agent_type='scheduler').

Usage (from an async context):
  reply = await run_agent(conn, user_id, chat_id, "What's on my calendar today?")
"""

from __future__ import annotations


import re
import json
import datetime
import uuid
import contextvars
from typing import Any, List, Optional

import tasks_manager.router as _router
from tasks_manager.router import (
    app,
    tools,
    WRITE_TOOLS,
    _requires_confirmation,
    SYSTEM_PROMPT,
    AIMessage,
    HumanMessage,
    ToolMessage,
    BaseMessage,
)
from tasks_manager.cohere_service_scheduler import llm, _current_user_id, RIYADH_TZINFO
from db.pool import execute, fetchall, fetchone


# ─── Raw-JSON leak guard ──────────────────────────────────────────────────────

def _is_raw_json(text: str) -> bool:
    """Return True if text is a bare JSON object or array (tool result leaked into AI reply)."""
    s = text.strip()
    if not (s.startswith("{") or s.startswith("[")):
        return False
    try:
        json.loads(s)
        return True
    except Exception:
        return False


_MALFORMED_TOOL_ARTIFACT_PATTERNS = (
    # Object-like payloads containing tool-calling keys, even when invalid JSON.
    re.compile(r"[\{\[][^\n]{0,1200}\btool\b\s*[:=]", re.IGNORECASE),
    re.compile(r"[\{\[][^\n]{0,1200}\bargs\b\s*[:=]", re.IGNORECASE),
    # Fenced blocks that look like tool payloads.
    re.compile(r"```(?:json)?[\s\S]{0,3000}\b(tool|args)\b\s*[:=]", re.IGNORECASE),
)


def _looks_like_malformed_tool_artifact(text: str) -> bool:
    """Return True for non-parseable tool-like payloads leaked as assistant text."""
    s = (text or "").strip()
    if not s:
        return False

    # Parseable tool JSON is handled elsewhere; this helper targets malformed forms.
    try:
        if _router._extract_tool_json(s) is not None:
            return False
    except Exception:
        pass

    if not any(ch in s for ch in "{}[]") and "```" not in s:
        return False
    return any(p.search(s) for p in _MALFORMED_TOOL_ARTIFACT_PATTERNS)


def _is_internal_payload(text: str) -> bool:
    """Return True when content looks like internal tool/protocol output.

    This is a defense-in-depth gate used before persisting/surfacing assistant
    text so internal tool-calling artifacts never reach the chat bubble.
    """
    s = (text or "").strip()
    if not s:
        return False

    if "You just claimed to have completed an action" in text:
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


def _is_arabic_text(text: str) -> bool:
    s = (text or "").strip()
    if not s:
        return False
    letters = re.findall(r'[A-Za-z\u0600-\u06FF]', s)
    if not letters:
        return False
    arabic = re.findall(r'[\u0600-\u06FF]', s)
    return (len(arabic) / len(letters)) >= 0.3


def _finalize_confirmed_write_reply(tool_name: str, result: Any, user_input: str) -> str:
    """Build a final user-visible reply after a confirmed write tool executes.

    This intentionally avoids a second graph pass so confirmed delete actions
    cannot re-enter another confirmation loop.
    """
    is_ar = _is_arabic_text(user_input)

    if tool_name == "delete_task":
        if isinstance(result, dict) and not result.get("deleted", True):
            if is_ar:
                return "لم أجد هذه المهمة، لذلك لم يتم حذف أي شيء."
            return "I couldn't find that task, so nothing was deleted."
        if is_ar:
            return "تم حذف المهمة نهائياً بنجاح."
        return "Done. The task has been permanently deleted."

    if tool_name == "bulk_delete_tasks":
        if isinstance(result, dict):
            deleted = result.get("deleted") if isinstance(result.get("deleted"), list) else []
            count = int(result.get("deleted_count") or len(deleted))
            failed = int(result.get("failed_count") or 0)
            titles = [str(t.get("title") or "").strip() for t in deleted if isinstance(t, dict)]
            titles = [t for t in titles if t][:5]

            if is_ar:
                if count == 0:
                    return "لم يتم العثور على مهام مطابقة للحذف."
                if titles:
                    base = "تم حذف المهام نهائياً: " + "، ".join(titles)
                else:
                    base = f"تم حذف {count} مهام نهائياً."
                if failed > 0:
                    base += f" تعذر حذف {failed} مهمة."
                return base

            if count == 0:
                return "No matching tasks were found to delete."
            if titles:
                base = "Done. Permanently deleted: " + ", ".join(titles)
            else:
                base = f"Done. Permanently deleted {count} task(s)."
            if failed > 0:
                base += f" Failed to delete {failed} task(s)."
            return base

    if tool_name == "bulk_update_status" and isinstance(result, dict):
        new_status = str(result.get("status") or "").strip().lower()
        if new_status == "cancelled":
            updated = result.get("updated") if isinstance(result.get("updated"), list) else []
            count = int(result.get("updated_count") or len(updated))
            failed = int(result.get("failed_count") or 0)
            titles = [str(t.get("title") or "").strip() for t in updated if isinstance(t, dict)]
            titles = [t for t in titles if t][:5]

            if is_ar:
                if count == 0:
                    return "لم يتم العثور على مهام مطابقة للإلغاء."
                if titles:
                    base = "تم إلغاء المهام: " + "، ".join(titles)
                else:
                    base = f"تم إلغاء {count} مهام بنجاح."
                if failed > 0:
                    base += f" تعذر إلغاء {failed} مهمة."
                return base

            if count == 0:
                return "No matching tasks were found to cancel."
            if titles:
                base = "Done. Cancelled: " + ", ".join(titles)
            else:
                base = f"Done. Cancelled {count} task(s)."
            if failed > 0:
                base += f" Failed to cancel {failed} task(s)."
            return base

    if is_ar:
        return "تم تنفيذ الإجراء بنجاح."
    return "Done. The action has been completed successfully."


def _is_bracket_placeholder(text: str) -> bool:
    """Return True if the entire response is a bare Markdown reference placeholder such as
    '[Task list]' — a known Cohere model quirk where it generates a bracketed label
    instead of real content."""
    return bool(re.fullmatch(r'\s*\[[^\]\n]{1,120}\]\s*', text))


# ─── Pre-confirmation leak guard ──────────────────────────────────────────────

_PRE_CONFIRM_PHRASES = (
    "does that work",
    "does that sound right",
    "is that correct",
    "shall i proceed",
    "shall i go ahead",
    "should i go ahead",
    "sound good",
    "sound right",
    "does this work",
    "would you like me to",
    "would that work",
    "confirm that",
    "want me to",
    "is that ok",
    "is that okay",
    "هل يناسبك",
    "هل هذا صحيح",
    "هل تريد",
    "هل تودّ",
)


def _is_pre_confirmation_question(text: str) -> bool:
    """Return True if the AI message is a pre-confirmation question asked without calling any tool.
    These are forbidden — the HitL system handles confirmation automatically."""
    if not text:
        return False
    stripped = text.strip()
    if not (stripped.endswith("?") or stripped.endswith("؟")):
        return False
    lower = stripped.lower()
    return any(phrase in lower for phrase in _PRE_CONFIRM_PHRASES)


_PRE_EXECUTION_PATTERNS = (
    # English pre-action statements
    re.compile(r"\b(i\s+(will|'ll|am\s+going\s+to)|i'm\s+going\s+to)\s+(change|update|edit|move|reschedule|create|add|delete|remove|mark)\b", re.IGNORECASE),
    re.compile(r"\bi\s+will\s+(set|adjust|modify)\b", re.IGNORECASE),
    # Arabic pre-action statements (MSA/common polite forms)
    re.compile(r"\b(سأقوم\s+ب|سوف\s+أ|سأ)\s*(تغيير|تعديل|تحديث|إعادة\s*جدولة|إنشاء|إضافة|حذف|إزالة|تعيين)\b", re.UNICODE),
)


def _is_pre_execution_statement(text: str) -> bool:
    """Return True when the assistant announces an action instead of executing it.

    Used to force immediate tool execution for non-destructive requests so the
    user is not asked for an unnecessary extra turn.
    """
    if not text or not text.strip():
        return False
    t = text.strip()
    # Skip questions; pre-confirmation question guard handles those.
    if t.endswith("?"):
        return False
    return any(p.search(t) for p in _PRE_EXECUTION_PATTERNS)


# ─── Hallucinated-success guard ───────────────────────────────────────────────

# Past-tense verbs the model reaches for when it claims a write went through.
_SUCCESS_VERBS = (
    "created|added|deleted|completed|removed|updated|marked|reset|restored|"
    "changed|cancelled|canceled|moved|rescheduled|cleared|uncompleted|unmarked"
)

_HALLUCINATED_SUCCESS_PATTERNS = (
    # Arabic past-passive "تم/تمت" claims
    re.compile(r'تم[ت]?\s+(تسجيل|إضافة|إنشاء|حذف|تحديث|إلغاء|إكمال|اكتمال)', re.UNICODE),
    re.compile(r'تمت\s+(الإضافة|العملية|الحذف|التحديث|المهمة|الإنشاء)', re.UNICODE),
    # Arabic completion phrasings often produced by the model without tool execution.
    re.compile(r'تم[ت]?\s+جدول(?:ة|ت)\s+.*(?:كمنجز|كمنجزة|كمكتمل|كمكتملة)', re.UNICODE),
    re.compile(r'تم[ت]?\s+وضع\s+علام(?:ة|ه)\s+.*(?:منجز|مكتمل|مكتملة|مكتمل[ة]?)', re.UNICODE),
    re.compile(r'تم[ت]?\s+اعتبار(?:ها|ه)?\s+.*(?:منجز|مكتمل|مكتملة)', re.UNICODE),
    # English "I've created/added/deleted/reset/completed..."
    #
    # The verb list has to cover the un-complete vocabulary too ("reset",
    # "restored", "changed"); without it a false "I have reset all completed
    # tasks back to pending" sailed past every guard (BUG-T02).
    re.compile(
        r"\bi(?:'ve| have)\s+(" + _SUCCESS_VERBS + r")",
        re.IGNORECASE,
    ),
    # English "The task has been created/added/deleted/reset..."
    re.compile(
        r"\b(?:has|have)\s+been\s+(" + _SUCCESS_VERBS + r")",
        re.IGNORECASE,
    ),
    # English "Successfully created/added/deleted/reset..."
    re.compile(
        r"\bsuccessfully\s+(" + _SUCCESS_VERBS + r")",
        re.IGNORECASE,
    ),
    # English "Done. The task..."
    re.compile(r'\bdone[.,!]\s*(the\s+)?task', re.IGNORECASE),
)


def _is_hallucinated_success(text: str) -> bool:
    """Return True if the AI claims to have completed a write operation without calling any tool.
    Used to detect hallucinated success messages so they can be corrected by re-invocation."""
    if not text:
        return False
    for pattern in _HALLUCINATED_SUCCESS_PATTERNS:
        if pattern.search(text):
            return True
    return False


_WRITE_INTENT_PATTERNS = (
    re.compile(r'\b(add|create|new\s+task|update|edit|change|reschedule|complete|finish|done|mark|delete|remove|cancel)\b', re.IGNORECASE),
    re.compile(r'(أضف|انشئ|أنشئ|مهمة\s+جديدة|عدّل|عدل|غيّر|غير|أعد\s*جدولة|اكمل|أكمل|خل[ّ]ص|منجز|منجزة|مكتمل|مكتملة|احذف|ازل|أزل|الغ|إلغاء|ألغ)', re.UNICODE),
)


def _looks_like_write_intent(user_input: str) -> bool:
    t = (user_input or "").strip()
    if not t:
        return False
    return any(p.search(t) for p in _WRITE_INTENT_PATTERNS)


# Bulk tools report how many rows they actually touched. A zero here means the
# filter matched nothing (or every row failed), so any "I reset them all" reply
# is false and must be replaced.
_BULK_WRITE_COUNTS = ("deleted_count", "updated_count", "completed_count")


def _blocked_write_outcome(tool_payloads: list) -> str | None:
    """Return a blocking outcome code when tool results indicate no write occurred.

    Used to prevent false "created/updated/deleted" assistant replies when the
    underlying tool explicitly reported a non-success write outcome.
    """
    for p in tool_payloads:
        if not isinstance(p, dict):
            continue
        status = str(p.get("status") or "").strip().lower()
        if status in {"duplicate_exists", "conflict_detected"}:
            return status
        skipped = p.get("skipped_duplicates")
        if isinstance(skipped, list) and skipped:
            created_count = p.get("count")
            try:
                created_count = int(created_count)
            except Exception:
                created_count = None
            if created_count == 0:
                return "duplicate_exists"

        # ── Tool raised, or the tool name did not exist ────────────────────
        if status == "error" or p.get("error"):
            return "write_failed"

        # ── Single-row write that matched nothing ──────────────────────────
        # DBTaskStore answers a stale/wrong task_id with updated/deleted False.
        # Without this branch the agent narrated the edit as done (BUG-T02).
        if status in _router._FAILED_WRITE_STATUSES:
            return "write_missed"
        for key in ("updated", "deleted"):
            if key in p and not p[key]:
                return "write_missed"

        # ── Bulk write that touched no rows ────────────────────────────────
        for count_key in _BULK_WRITE_COUNTS:
            if count_key not in p:
                continue
            try:
                n = int(p.get(count_key) or 0)
            except (TypeError, ValueError):
                continue
            if n == 0:
                return "write_missed"
    return None


def _any_write_succeeded(tool_payloads: list) -> bool:
    """Return True when at least one tool result shows a row was actually written.

    Used to keep the deterministic "nothing changed" override off turns where
    part of the work did land — there the model's own summary is more accurate
    than a blanket failure message.
    """
    for p in tool_payloads:
        if not isinstance(p, dict):
            continue
        if p.get("updated") is True or p.get("deleted") is True:
            return True
        for count_key in _BULK_WRITE_COUNTS + ("count",):
            try:
                if int(p.get(count_key) or 0) > 0:
                    return True
            except (TypeError, ValueError):
                continue
        # create_task returns the new row with no updated/deleted flag.
        status = str(p.get("status") or "").strip().lower()
        if (p.get("task_id")
                and "updated" not in p
                and "deleted" not in p
                and not p.get("warning")
                and not p.get("error")
                and status not in _router._FAILED_WRITE_STATUSES
                and status not in {"duplicate_exists", "conflict_detected"}):
            return True
    return False


def _deterministic_blocked_write_reply(user_input: str, blocked_code: str) -> str:
    """User-visible fallback reply when a write was blocked by tool logic."""
    is_ar = _is_arabic_text(user_input)
    if blocked_code == "duplicate_exists":
        if is_ar:
            return "لم يتم إنشاء مهمة جديدة لأن مهمة بنفس الاسم موجودة بالفعل في نفس اليوم."
        return "No new task was created because a task with the same title already exists on that date."
    if blocked_code == "conflict_detected":
        if is_ar:
            return "لم يتم إنشاء المهام بسبب تعارض في الأوقات بين المهام المطلوبة."
        return "No tasks were created because there is a time conflict between the requested tasks."
    if blocked_code == "write_failed":
        if is_ar:
            return (
                "حدث خطأ أثناء تنفيذ العملية ولم يتم تغيير أي مهمة. "
                "يرجى المحاولة مرة أخرى."
            )
        return (
            "Something went wrong while applying that change, so no task was "
            "modified. Please try again."
        )
    if blocked_code == "write_missed":
        if is_ar:
            return (
                "لم يتم تغيير أي مهمة — لم أعثر على مهمة مطابقة لطلبك. "
                "يرجى التحقق من اسم المهمة أو تاريخها والمحاولة مرة أخرى."
            )
        return (
            "No task was changed — I couldn't find a task matching that request. "
            "Please check the task title or date and try again."
        )
    if is_ar:
        return "لم يتم تنفيذ العملية كما طُلب."
    return "The requested write action was not applied."


def _similar_tasks_prompt(user_input: str, payload: dict) -> str:
    """Deterministic clarification when only near title matches are found."""
    is_ar = _is_arabic_text(user_input)
    candidates = payload.get("candidates") if isinstance(payload, dict) else None
    candidates = candidates if isinstance(candidates, list) else []

    names = []
    for item in candidates[:3]:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        due = str(item.get("due_date") or "").strip()
        if not title:
            continue
        names.append(f"{title} ({due})" if due else title)

    if names:
        joined = ", ".join(names)
        if is_ar:
            return f"وجدت مهام مشابهة: {joined}. يرجى تحديد المهمة المقصودة بالاسم الكامل."
        return f"I found similar tasks: {joined}. Please specify the exact task title you want."

    if is_ar:
        return "وجدت مهام مشابهة. يرجى تحديد المهمة المقصودة بالاسم الكامل."
    return "I found similar tasks: please specify the exact task title you want."


def _duplicate_choice_prompt(user_input: str, payload: dict) -> str:
    """Ask the user whether to update the existing task or create a new one at another time."""
    is_ar = _is_arabic_text(user_input)
    title = str(payload.get("title") or "").strip()
    task_date = str(payload.get("task_date") or "").strip()
    if is_ar:
        if title and task_date:
            return (
                f"وجدت مهمة بنفس الاسم \"{title}\" بتاريخ {task_date}. "
                "بما أنك طلبت إضافة مهمة جديدة، هل تريد تحديث المهمة الحالية أم إنشاء مهمة جديدة في وقت آخر؟"
            )
        return "وجدت مهمة مشابهة بنفس اليوم. هل تريد تحديث المهمة الحالية أم إنشاء مهمة جديدة في وقت آخر؟"
    if title and task_date:
        return (
            f"I found an existing task titled \"{title}\" on {task_date}. "
            "Since you asked to add a new task, do you want me to update the existing one or create a new one at a different time?"
        )
    return "I found a matching task. Do you want me to update the existing one or create a new one at a different time?"


_HALLUCINATED_DUPLICATE_PATTERNS = (
    re.compile(r'\bduplicate\s+task\b', re.IGNORECASE),
    re.compile(r'\byou\s+already\s+have\s+a\s+task\b', re.IGNORECASE),
    re.compile(r'\[\s*duplicate[^\]]*\]', re.IGNORECASE),
    re.compile(r'\bمهمة\s+مكررة\b', re.UNICODE),
    # Arabic "already added / already exists" claims without tool-backed evidence.
    # These phrases appear when the model infers a duplicate from chat history
    # (e.g. "أُضيفت بالفعل") instead of calling list_tasks first.
    re.compile(r'(أُضيفت|أضيفت|أُضيف|أضيف|مُضاف[هة]?)\s+بالفعل', re.UNICODE),
    re.compile(r'(تمت|تم)\s+إضاف[تة][هةها]*\s+بالفعل', re.UNICODE),
    re.compile(r'موجود[هة]?\s+بالفعل', re.UNICODE),
    re.compile(r'سبق\s+(وأن\s+)?(أضفت|أضيفت|تم\s+إضافة)', re.UNICODE),
    re.compile(r'قد\s+(أُضيفت|أضيفت|أُضيف|أضيف)\s', re.UNICODE),
)


def _is_hallucinated_duplicate(text: str) -> bool:
    """Return True if the assistant claims duplicate tasks without tool-backed evidence."""
    if not text:
        return False
    for pattern in _HALLUCINATED_DUPLICATE_PATTERNS:
        if pattern.search(text):
            return True
    return False


def _normalize_ai_output(text: str) -> str:
    """Strip model-generated bracket labels and collapse surrounding whitespace."""
    t = (text or "").strip()
    # Remove leading bracket labels like: [Duplicate task detected]
    t = re.sub(r'^\s*\[[^\]\n]{1,120}\]\s*(?:\n\s*)*', '', t)
    return t.strip()


_PROMPT_LEAK_PATTERNS = (
    re.compile(r'\bSYSTEM\s+PREAMBLE\b', re.IGNORECASE),
    re.compile(r'\bDEFAULT\s+PREAMBLE\b', re.IGNORECASE),
    re.compile(r'\bcontextual\s+safety\s+mode\b', re.IGNORECASE),
    re.compile(r'\byour\s+information\s+cutoff\s+date\b', re.IGNORECASE),
    re.compile(r'\byou\s+are\s+(?:a\s+large\s+language\s+model|Command\b)', re.IGNORECASE),
    re.compile(r'\bAVAILABLE TOOLS\b', re.IGNORECASE),
    re.compile(r'\bTOOL CALLING RULES\b', re.IGNORECASE),
    re.compile(r'\bCONFIRMATION & SAFETY RULES\b', re.IGNORECASE),
    re.compile(r'\bINTENT\s*→\s*TOOL MAPPING\b', re.IGNORECASE),
    re.compile(r'\bDUE DATE RULES\b', re.IGNORECASE),
    re.compile(r'^\s*#\s*User\s*:', re.IGNORECASE | re.MULTILINE),
)


def _has_instruction_dump_signals(text: str) -> bool:
    """Return True when content resembles leaked model instructions/policies."""
    t = (text or "").strip()
    if not t:
        return False
    hits = 0
    signals = (
        r'\bYou\s+are\b',
        r'\bIf\s+you\s+are\s+asked\b',
        r'\bUse\s+Markdown\b',
        r'\bReply\s+with\b',
        r'\bDefault\s+Preamble\b',
        r'\bSystem\s+Preamble\b',
        r'\bAPA\s+style\b',
    )
    for pat in signals:
        if re.search(pat, t, re.IGNORECASE):
            hits += 1
    bullet_like = len(re.findall(r'^\s*-\s+', t, re.MULTILINE))
    if hits >= 2 and bullet_like >= 3:
        return True
    if len(re.findall(r'\bIf\s+you\s+are\s+asked\b', t, re.IGNORECASE)) >= 3:
        return True
    return False


def _has_extreme_repetition(text: str) -> bool:
    t = (text or "").lower()
    if len(t) < 200:
        return False
    # Catch pathological loops like "end of the" / "always state" repeated many times.
    if len(re.findall(r'\bend of the\b', t)) >= 10:
        return True
    if len(re.findall(r'\balways\s*state\b', t)) >= 8:
        return True
    if re.search(r'(.{2,30}?)\1{6,}', t):
        return True
    # Generic consecutive repeated n-gram loop (3+ words repeated 6+ times).
    if re.search(r'\b(\w+(?:\s+\w+){2,6})\b(?:[\s,.;:!\-]+\1\b){5,}', t):
        return True
    return False


def _is_prompt_leak(text: str) -> bool:
    if not text:
        return False
    return (
        any(p.search(text) for p in _PROMPT_LEAK_PATTERNS)
        or _has_extreme_repetition(text)
        or _has_instruction_dump_signals(text)
    )


def _prompt_leak_fallback_reply(user_input: str) -> str:
    """User-facing text for a reply that failed the output-safety gate.

    Deliberately says nothing about response formats or internal payloads: the
    user did nothing wrong and cannot act on that detail. It reads as a plain
    retry prompt (BUG-T12).
    """
    if _is_arabic_text(user_input):
        return "تعذّر عليّ إكمال هذا الطلب. يرجى المحاولة مرة أخرى."
    return "I wasn't able to complete that request. Please try again."


# ─── Garbage response guard ───────────────────────────────────────────────────

_GARBAGE_RESPONSE_PHRASES = (
    "no valid response",
    "try updating messages",
    "i cannot provide a response",
    "i'm unable to generate",
    "i am unable to generate",
    "unable to process",
    "cannot process",
)


def _is_garbage_response(text: str) -> bool:
    """Return True if the LLM produced a known garbage/failure phrase instead of a real reply.
    Common with Cohere when the conversation is long and the model gets confused."""
    if not text or not text.strip():
        return True
    low = text.strip().lower()
    return any(phrase in low for phrase in _GARBAGE_RESPONSE_PHRASES)


def _is_safe_user_text(text: str) -> bool:
    """Single safety gate for any user-visible assistant text."""
    s = (text or "").strip()
    if not s:
        return False
    if _is_internal_payload(s):
        return False
    if _is_prompt_leak(s):
        return False
    if _is_garbage_response(s):
        return False
    if _looks_like_malformed_tool_artifact(s):
        return False
    return True


def _safe_user_reply(candidate: str, user_input: str) -> str:
    """Normalize and enforce output safety before any assistant text is returned."""
    cleaned = _normalize_ai_output(candidate)
    if _is_safe_user_text(cleaned):
        return cleaned
    return _prompt_leak_fallback_reply(user_input)


# ─── Conversation Memory (async, DB-backed) ───────────────────────────────────

class ConversationMemory:
    """
    In-process cache of the current conversation turn.

    The canonical store is Oracle (chat_history, agent_type='tasks').
    This object is used as a lightweight buffer during a single run_agent call:
      - load()  → SELECT from DB into self._messages
      - add_*() → INSERT into DB and append to self._messages
      - get_messages() → return LangChain message objects from self._messages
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
              AND agent_type = 'tasks'
              AND is_deleted = 0
            ORDER BY sequence_number ASC
            """,
            {"user_id": user_id, "chat_id": chat_id},
        )
        self._messages = []
        for row in rows:
            entry: dict = {
                "type": row["role"],       # 'user' | 'assistant' | 'tool'
                "content": row["content"] or "",
                "ts": row["created_at"].isoformat() if row.get("created_at") else None,
            }
            # Restore tool_call_id from the tool_calls column (CLOB / JSON)
            if row["role"] == "tool" and row.get("tool_calls"):
                try:
                    raw = row["tool_calls"]
                    tc = json.loads(raw) if isinstance(raw, str) else raw
                    if isinstance(tc, dict) and "id" in tc:
                        entry["id"] = tc["id"]
                except Exception:
                    pass
            # Normalise role names to what the rest of this file expects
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
        # sequence_number = current MAX + 1 (matches orchestrator persistence)
        row = await fetchone(
            conn,
            """
            SELECT COALESCE(MAX(sequence_number), 0) + 1 AS next_seq
            FROM chat_history
            WHERE chat_id    = :chat_id
              AND agent_type = 'tasks'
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
                :message_id, :chat_id, :user_id, 'tasks',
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
                "token_count": len(content.split()),   # rough token estimate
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

    def prune_tool_results(self, keep_last: int) -> None:
        """Drop all but the most recent `keep_last` tool results from the replay buffer.

        format_messages() replays every stored tool result as a *user* turn
        ("Tool execution result: {...}"). A few list_tasks calls into a
        conversation, the transcript is mostly near-identical JSON blobs
        attributed to the user, and the model starts echoing raw JSON back
        instead of answering — which the output guard then has to replace with
        a fallback, and shortly after the turn fails outright (BUG-T12).

        Stale results carry no value either: the system prompt requires a fresh
        list_tasks call for live state on every request, and a separate guard
        explicitly tells the model not to infer task state from history.

        Only the in-process buffer is pruned; chat_history in Oracle keeps the
        full record.
        """
        if keep_last < 0:
            keep_last = 0
        tool_positions = [i for i, m in enumerate(self._messages) if m.get("type") == "tool"]
        if len(tool_positions) <= keep_last:
            return
        drop = set(tool_positions[:len(tool_positions) - keep_last])
        self._messages = [m for i, m in enumerate(self._messages) if i not in drop]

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

    def get_messages(self) -> List[BaseMessage]:
        out: List[BaseMessage] = []
        for i, m in enumerate(self._messages):
            t = m.get("type")
            c = m.get("content", "")
            if t == "human":
                out.append(HumanMessage(content=c))
            elif t == "ai":
                out.append(AIMessage(content=c))
            elif t == "tool":
                tool_call_id = m.get("id") or m.get("tool") or f"memory-{i}-{uuid.uuid4()}"
                out.append(ToolMessage(content=c, tool_call_id=tool_call_id))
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
        # type == "tool" → skip; internal agent reasoning
    return result


# ─── DB-backed conversation management ───────────────────────────────────────

async def list_conversations(
    conn: Any,
    user_id: str,
) -> list:
    """
    Return lightweight metadata for every task-manager conversation for this user,
    sorted newest-first. Title comes from chat_title (set on the first row of
    each thread by add_user()).
    """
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
          AND agent_type = 'tasks'
          AND is_deleted = 0
        GROUP BY chat_id
        ORDER BY MAX(created_at) DESC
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
    """Return normalized frontend messages for a specific conversation, or None if not found."""
    rows = await fetchall(
        conn,
        """
        SELECT role, content, created_at
        FROM chat_history
        WHERE user_id    = :user_id
          AND chat_id    = :chat_id
          AND agent_type = 'tasks'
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
    """Return the live conversation messages + metadata for a given chat_id."""
    msgs_raw = await fetchall(
        conn,
        """
        SELECT role, content, created_at
        FROM chat_history
        WHERE user_id    = :user_id
          AND chat_id    = :chat_id
          AND agent_type = 'tasks'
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
    """Soft-delete all messages in a conversation. Returns True if any rows were affected."""
    affected = await execute(
        conn,
        """
        UPDATE chat_history
        SET is_deleted = 1
        WHERE user_id    = :user_id
          AND chat_id    = :chat_id
          AND agent_type = 'tasks'
        """,
        {"user_id": user_id, "chat_id": chat_id},
    )
    return (affected or 0) > 0


# ─── HitL confirmation text generator ───────────────────────────────────────────

def _describe_bulk_filter(args: dict) -> str:
    parts = []
    if args.get("q"):
        parts.append(f"matching \"{args['q']}\"")
    if args.get("due_after"):
        parts.append(f"due after {args['due_after']}")
    if args.get("due_before"):
        parts.append(f"due before {args['due_before']}")
    return " ".join(parts) if parts else "matching the criteria"


def _static_confirmation_text(tool_name: str, args: dict) -> str:
    """Fallback deterministic confirmation prompt used when the LLM call fails."""
    if tool_name == "create_task":
        title = args.get("title", "?")
        priority = args.get("priority", "medium")
        due = args.get("due_date", "")
        msg = f"I'm about to create a task titled \"{title}\" with {priority} priority"
        if due:
            msg += f", due {due}"
        return msg + ". Shall I proceed?"

    if tool_name == "create_tasks_batch":
        tasks = args.get("tasks", [])
        count = len(tasks)
        titles = [t.get("title", "?") for t in tasks[:3]]
        title_list = ", ".join(f'"{t}"' for t in titles)
        if count > 3:
            title_list += f" and {count - 3} more"
        return f"I'm about to create {count} task(s): {title_list}. Shall I proceed?"

    if tool_name == "update_task" and str(args.get("status") or "").lower() == "cancelled":
        # In this system, cancelling a task permanently deletes it from the list.
        # The confirmation text must reflect the actual irreversible consequence, not
        # a harmless "status change" framing, so the user is never surprised.
        return "I'm about to permanently delete this task (in this system, cancelling removes it entirely). Are you sure?"

    if tool_name == "delete_task":
        return "I'm about to permanently delete this task. Are you sure?"

    if tool_name == "bulk_delete_tasks":
        desc = _describe_bulk_filter(args)
        return f"I'm about to permanently delete all tasks {desc}. Are you sure?"

    if tool_name == "bulk_complete_tasks":
        desc = _describe_bulk_filter(args)
        return f"I'm about to mark all tasks {desc} as completed. Shall I proceed?"

    if tool_name == "bulk_update_status":
        status = args.get("status", "pending")
        filter_status = args.get("filter_status")
        desc = _describe_bulk_filter(args)
        scope = f" with status \"{filter_status}\"" if filter_status else ""
        return f"I'm about to change the status of all tasks{scope} {desc} to \"{status}\". Shall I proceed?"

    return f"I'm about to perform: {tool_name}. Shall I proceed?"


def _generate_confirmation_text(tool_name: str, args: dict, user_input: str = "") -> str:
    """
    Generate a natural, context-aware confirmation prompt via a focused LLM call.
    Falls back to the static template if the LLM call fails.
    """
    action_summary = _static_confirmation_text(tool_name, args)  # used as a structured hint

    _now = datetime.datetime.now(RIYADH_TZINFO)
    _date_ctx = (
        f"TODAY is {_now.strftime('%A, %B %d, %Y')} (Riyadh time). "
        f"TOMORROW is {(_now + datetime.timedelta(days=1)).strftime('%A, %B %d, %Y')}. "
        f"Use these dates when describing the action to the user — do NOT infer dates from raw ISO values."
    )
    # When the action is a cancel (which the system converts to a permanent delete at
    # execution time), inject an explicit warning so the generated confirmation always
    # communicates the true consequence — not just a status flip.
    is_cancel_as_delete = (
        tool_name in ("update_task", "bulk_update_status")
        and str((args or {}).get("status") or "").lower() == "cancelled"
    )
    delete_warning = (
        "CRITICAL: In this system, cancelling a task PERMANENTLY DELETES it — it is NOT a "
        "simple status change. Your confirmation message MUST clearly warn the user that the "
        "task will be permanently removed and cannot be recovered. Name the specific task "
        "in your message if it is identifiable from what the user said. "
    ) if is_cancel_as_delete else ""

    prompt = (
        f"You are a task management assistant. {_date_ctx}\n"
        f"The user just said: \"{user_input}\"\n"
        f"You are about to perform the following action: {action_summary}\n"
        f"{delete_warning}\n"
        f"Write a single short, natural, conversational message asking the user to confirm "
        f"this action before you proceed. Be friendly and vary your phrasing — avoid always "
        f"ending with the same phrase like 'Is this correct?' or 'Shall I proceed?'. "
        f"Language rule: if the user wrote in Arabic, respond ONLY in formal Modern Standard Arabic (فصحى), "
        f"never in dialect. If the user wrote in English, respond in English. "
        f"Do NOT execute the action. Do NOT use bullet points or markdown. 1-2 sentences only."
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
    On the first message of a resumed session, scan the recent DB rows for an
    unresolved HitL round and restore _router._pending_confirmation if found.

    Reliable two-message pattern we detect (in chronological order):
      tool      → {"status": "awaiting_user_confirmation", ...}
      assistant → the confirmation question asked to the user

    NOTE: The AIMessage that contains the LLM's tool-call JSON (e.g. the
    update_task call that triggered HitL) is intentionally NOT written to the
    DB (filtered by _is_internal_payload in the normal-turn loop).  The old
    3-message pattern that expected that row as "assistant" therefore never
    matched correctly after list_tasks or other intermediate tool calls were
    present.  The 2-message pattern below is correct and sufficient.

    Always clears the module-level HitL globals first so that stale state from
    a previous request (or another concurrent user) never bleeds into this turn.
    """
    # Always reset — prevents stale globals from a previous request from leaking
    # into this turn.  The globals are re-populated below only if there really is
    # an unresolved HitL round in the DB for this (user_id, chat_id).
    _router._pending_confirmation.clear()
    _router._awaiting_confirmation = False

    rows = await fetchall(
        conn,
        """
        SELECT role, content, tool_calls
        FROM chat_history
        WHERE user_id    = :user_id
          AND chat_id    = :chat_id
          AND agent_type = 'tasks'
          AND is_deleted = 0
        ORDER BY sequence_number DESC
        FETCH FIRST 6 ROWS ONLY
        """,
        {"user_id": user_id, "chat_id": chat_id},
    )
    # The current user message was saved to DB before this function is called,
    # so the most-recent row may be the user's confirmation reply.
    # Skip it so we can detect the HitL pattern in the rows before it.
    if rows and rows[0]["role"] == "user":
        rows = rows[1:]
    if len(rows) < 2:
        return

    # rows are DESC.  We need:
    #   rows[0] → the most recent assistant message (confirmation question)
    #   rows[1] → the tool message with awaiting_user_confirmation payload
    last       = rows[0]   # most recent non-user row
    second_last = rows[1]  # row before that

    if last["role"] != "assistant":
        return
    if second_last["role"] != "tool":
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
    args = tool_content.get("details", {})
    tool_calls = second_last.get("tool_calls")
    tool_id = tool_name
    if tool_calls:
        try:
            tc = json.loads(tool_calls) if isinstance(tool_calls, str) else tool_calls
            tool_id = tc.get("id", tool_name)
        except Exception:
            pass

    if tool_name and _requires_confirmation(tool_name, args):
        _router._pending_confirmation.update({
            "tool": tool_name,
            "args": args,
            "id": tool_id,
            "_ts": datetime.datetime.utcnow().timestamp(),
        })
        _router._awaiting_confirmation = True
        print(f"  [HitL] Restored pending confirmation from DB: {tool_name} {args}")


# ─── Human-in-the-loop intent classifier ─────────────────────────────────────

_CONFIRM_AFFIRMATIVE = {
    "yes", "y", "yeah", "yep", "sure", "ok", "okay", "confirm", "proceed", "go", "done",
    "اه", "ااه", "آه", "اها", "ايه", "نعم", "اكيد", "أكيد", "موافق", "تفضل", "صح", "ايوه", "ايوا",
    "يلا", "اوكي", "أوكي", "اوك", "تمام", "تماما", "ماشي", "عملها", "عمله",
}

_CONFIRM_NEGATIVE = {
    "no", "n", "nope", "cancel", "dont", "don't", "stop", "abort", "nevermind",
    "لا", "لأ", "لالا", "الغ", "إلغاء", "الغاء", "وقف", "تراجع",
}


def _normalize_confirmation_input(text: str) -> str:
    t = (text or "").strip().lower()
    if not t:
        return ""
    # Light normalization for Arabic variants and punctuation/noise.
    t = (t
         .replace("أ", "ا")
         .replace("إ", "ا")
         .replace("آ", "ا")
         .replace("ى", "ي")
         .replace("ة", "ه"))
    t = re.sub(r"[^\w\u0600-\u06FF\s']+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _keyword_confirmation_intent(user_input: str) -> str:
    t = _normalize_confirmation_input(user_input)
    if not t:
        return "other"
    if t in _CONFIRM_AFFIRMATIVE:
        return "confirm"
    if t in _CONFIRM_NEGATIVE:
        return "deny"

    tokens = set(t.split())
    if tokens & _CONFIRM_AFFIRMATIVE:
        return "confirm"
    if tokens & _CONFIRM_NEGATIVE:
        return "deny"
    return "other"

def _classify_confirmation_intent(user_input: str, pending: dict) -> str:
    """
    Ask the LLM to classify the user's reply to a confirmation request.
    Returns 'confirm', 'deny', or 'other'.
    """
    # First pass: deterministic keyword check (fast and robust for short Arabic replies like "اه").
    quick = _keyword_confirmation_intent(user_input)
    if quick != "other":
        return quick

    tool_name = pending.get("tool", "action")
    args = pending.get("args", {})

    classification_prompt = (
        f"A task management assistant just asked the user to confirm this pending action:\n"
        f"  Action: {tool_name}\n"
        f"  Details: {json.dumps(args, ensure_ascii=False)}\n\n"
        f"The user replied: \"{user_input}\"\n\n"
        f"Classify the user's reply as exactly one of:\n"
        f"  confirm — the user agrees to go ahead "
        f"(examples: yes, ok, sure, proceed, اه, آه, ايه, نعم, تمام, ماشي, يلا, اوكي, موافق, صح, ايوه, عملها)\n"
        f"  deny    — the user wants to cancel "
        f"(examples: no, cancel, stop, don't, لا, الغ, إلغاء, لأ)\n"
        f"  other   — the user is asking something new or changing their request entirely\n\n"
        f"Reply with one word only: confirm, deny, or other."
    )

    try:
        result = llm.invoke([{"role": "user", "content": classification_prompt}])
        response = _normalize_confirmation_input(result.content)
        if response in {"confirm", "deny", "other"}:
            return response
        if "confirm" in response:
            return "confirm"
        if "deny" in response:
            return "deny"
        # Accept model outputs that answer with plain yes/no style labels.
        if response in {"yes", "ok", "okay", "true", "affirmative", "نعم", "موافق", "تأكيد"}:
            return "confirm"
        if response in {"no", "false", "negative", "لا", "رفض"}:
            return "deny"
        # Final deterministic fallback even when LLM call succeeded but used unexpected wording.
        return _keyword_confirmation_intent(user_input)
    except Exception as e:
        print(f"  [HitL] LLM classification failed ({e}), falling back to keywords.")
        return _keyword_confirmation_intent(user_input)


# ─── run_agent ────────────────────────────────────────────────────────────────

async def run_agent(
    conn: Any,
    user_id: str,
    chat_id: str,
    user_input: str,
) -> str:
    """
    Process one user turn and return the assistant's reply.

    Args:
        conn:       Oracle connection from the FastAPI dependency.
        user_id:    UUID string from the JWT sub claim.
        chat_id:    UUID string identifying this conversation.
        user_input: The raw message text from the user.
    """
    memory = ConversationMemory()

    # Inject user_id into the context variable so sync tool functions (DBTaskStore)
    # know which user's tasks to read/write from Oracle.
    # In asyncio, each task has its own context copy, so this is safe for concurrent requests.
    _current_user_id.set(user_id)

    # Persist the incoming user message first
    title = (user_input[:57] + "…") if len(user_input) > 57 else user_input
    existing = await fetchone(
        conn,
        """
        SELECT 1 AS x
        FROM chat_history
        WHERE chat_id    = :chat_id
          AND agent_type = 'tasks'
        FETCH FIRST 1 ROWS ONLY
        """,
        {"chat_id": chat_id},
    )
    is_new_chat = existing is None
    await memory.add_user(conn, user_id, chat_id, user_input, chat_title=title if is_new_chat else None)

    # Load full conversation history into the in-process buffer
    await memory.load(conn, user_id, chat_id)

    # Tool results are pruned before the char-budget trim: they are the bulk of
    # a long tasks conversation and the part that degrades the model fastest.
    # Keeping the last few preserves the immediate context of the previous turn
    # (e.g. "delete the second one") without replaying the whole history.
    MAX_TOOL_RESULTS_IN_CONTEXT = 4
    memory.prune_tool_results(MAX_TOOL_RESULTS_IN_CONTEXT)

    MAX_CONTEXT_CHARS = 300_000
    memory.trim(MAX_CONTEXT_CHARS, reserve_chars=len(user_input))

    # ── Restore HitL state for resumed sessions ───────────────────────────────
    await restore_hitl_state(conn, user_id, chat_id)

    # ── Resolve pending human-in-the-loop confirmation ────────────────────────
    if _router._pending_confirmation:
        pending_ts = _router._pending_confirmation.get("_ts")
        if pending_ts and (datetime.datetime.utcnow().timestamp() - pending_ts) > 180:
            print("  [HitL] Pending confirmation expired — clearing.")
            _router._pending_confirmation.clear()
            _router._awaiting_confirmation = False

    if _router._pending_confirmation and _router._awaiting_confirmation:
        intent = _classify_confirmation_intent(user_input, _router._pending_confirmation)
        print(f"  [HitL] Classified user intent as: {intent}")

        if intent == "confirm":
            pending = _router._pending_confirmation.copy()
            _router._pending_confirmation.clear()
            _router._awaiting_confirmation = False

            tool_name = pending["tool"]
            args = pending.get("args", {})
            tool_id = pending.get("id", tool_name)

            # Product rule: confirmed "cancel" actions should remove tasks
            # from the active list (hard delete), not only flip status.
            exec_tool_name = tool_name
            exec_args = dict(args or {})
            if tool_name == "update_task" and str(exec_args.get("status") or "").lower() == "cancelled":
                task_id = exec_args.get("task_id")
                if task_id:
                    exec_tool_name = "delete_task"
                    exec_args = {"task_id": task_id}
            elif tool_name == "bulk_update_status" and str(exec_args.get("status") or "").lower() == "cancelled":
                exec_tool_name = "bulk_delete_tasks"
                exec_args = {
                    k: exec_args.get(k)
                    for k in ("due_before", "due_after", "q", "maxResults")
                    if exec_args.get(k) is not None
                }

            if tool_name == "create_event":
                try:
                    if args.get("start_time") and not args.get("end_time"):
                        s2 = args["start_time"].rstrip("Z").split("+")[0]
                        dt = datetime.datetime.fromisoformat(s2)
                        args["end_time"] = (dt + datetime.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S")
                except Exception:
                    pass

            print(f"  [HitL] Confirmed — executing: {exec_tool_name}")
            try:
                result = tools[exec_tool_name].invoke(**(exec_args or {}))
            except TypeError:
                result = tools[exec_tool_name].invoke(exec_args)

            serialized = json.dumps(result, ensure_ascii=False) if isinstance(result, (dict, list)) else str(result)
            await memory.add_tool(conn, user_id, chat_id, serialized, tool_call_id=tool_id)

            # Duplicate-override confirmation should terminate with a deterministic
            # user-facing reply, not another graph pass that may rephrase incorrectly.
            if pending.get("_kind") == "duplicate_override":
                final_reply = (
                    "تم إنشاء مهمة جديدة بنفس الاسم بناءً على تأكيدك."
                    if _is_arabic_text(user_input)
                    else "Created a new task with the same title as requested."
                )
                await memory.add_ai(conn, user_id, chat_id, final_reply)
                return final_reply

            # Prevent double-confirm loops: once a confirmed write tool executes,
            # return a final message immediately instead of running another graph pass.
            if _requires_confirmation(tool_name, args):
                final_reply = _finalize_confirmed_write_reply(exec_tool_name, result, user_input)
                await memory.add_ai(conn, user_id, chat_id, final_reply)
                return final_reply

            state_messages = memory.get_messages()
            n_existing = len(state_messages)
            graph_result = app.invoke({"messages": state_messages})
            new_msgs = graph_result["messages"][n_existing:]
            latest_ai = None
            hitl_triggered_after_confirm = False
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
                        await memory.add_ai(conn, user_id, chat_id, m.content)
                        latest_ai = m
            if hitl_triggered_after_confirm and _router._pending_confirmation and not _router._awaiting_confirmation:
                confirmation_text = _generate_confirmation_text(
                    _router._pending_confirmation["tool"],
                    _router._pending_confirmation.get("args", {}),
                    user_input=user_input,
                )
                await memory.add_ai(conn, user_id, chat_id, confirmation_text)
                _router._awaiting_confirmation = True
                return confirmation_text
            return _safe_user_reply(latest_ai.content if latest_ai else "Done.", user_input)

        elif intent == "deny":
            pending = _router._pending_confirmation.copy()
            print("  [HitL] Declined — clearing pending action.")
            _router._pending_confirmation.clear()
            _router._awaiting_confirmation = False
            if pending.get("_kind") == "duplicate_override":
                reply = (
                    "تم إلغاء إنشاء المهمة الجديدة، ولم يتم إجراء أي تغيير."
                    if _is_arabic_text(user_input)
                    else "Okay, I did not create a new task and made no changes."
                )
                await memory.add_ai(conn, user_id, chat_id, reply)
                return reply

            # For regular confirmation-deny cases (e.g., delete/cancel), return
            # immediately so the same user message is NOT reinterpreted as a new
            # destructive intent that would trigger another confirmation cycle.
            if _requires_confirmation(pending.get("tool", ""), pending.get("args", {})):
                reply = (
                    "حسنًا، لن أحذف المهمة ولن يتم إجراء أي تغيير."
                    if _is_arabic_text(user_input)
                    else "Okay, I will not delete it and no changes were made."
                )
                await memory.add_ai(conn, user_id, chat_id, reply)
                return reply

        else:
            print("  [HitL] New intent detected — clearing pending action and handling as fresh request.")
            _router._pending_confirmation.clear()
            _router._awaiting_confirmation = False

    # ── Normal agent turn ─────────────────────────────────────────────────────
    state_messages = memory.get_messages()
    n_existing = len(state_messages)

    result = app.invoke({"messages": state_messages})

    new_messages = result["messages"][n_existing:]
    latest_ai = None
    hitl_triggered = False
    tool_called_this_turn = False
    # Track whether a write (create/update/complete/delete) tool was called this turn.
    # list_tasks, check_time_conflicts, and get_current_time are read-only tools.
    _WRITE_TOOL_NAMES = {
        "create_task", "create_tasks_batch", "update_task", "complete_task",
        "delete_task", "bulk_delete_tasks", "bulk_complete_tasks", "bulk_update_status",
    }
    write_tool_called = False
    last_create_task_args = None
    tool_payloads_this_turn = []
    similar_match_payload = None
    for msg in new_messages:
        if isinstance(msg, ToolMessage):
            tool_called_this_turn = True
            # Detect HitL intercept — do NOT save the LLM's post-intercept message
            try:
                tc = json.loads(msg.content)
                if isinstance(tc, dict) and tc.get("status") == "awaiting_user_confirmation":
                    hitl_triggered = True
                if isinstance(tc, dict):
                    tool_payloads_this_turn.append(tc)
                    if str(tc.get("status") or "").strip().lower() == "similar_matches_found":
                        similar_match_payload = tc
            except Exception:
                pass
            await memory.add_tool(
                conn, user_id, chat_id,
                msg.content,
                tool_call_id=getattr(msg, "tool_call_id", None),
            )
        elif isinstance(msg, AIMessage):
            # Check if this AI message is a write tool call
            tool_json = _router._extract_tool_json(msg.content)
            if tool_json and tool_json.get("tool") in _WRITE_TOOL_NAMES:
                write_tool_called = True
            if tool_json and tool_json.get("tool") == "create_task":
                args = tool_json.get("args") or {}
                if isinstance(args, dict):
                    last_create_task_args = args
            if not hitl_triggered:
                # Skip intermediate tool-calling messages and bare JSON arrays/objects
                # that the LLM echoed from a tool result instead of summarising.
                cleaned = _normalize_ai_output(msg.content)
                if _is_safe_user_text(cleaned) and tool_json is None:
                    await memory.add_ai(conn, user_id, chat_id, cleaned)
                latest_ai = AIMessage(content=cleaned)
            # After HitL trigger we skip the LLM's confused response;
            # we'll replace it with our own deterministic confirmation text below.

    # HitL was triggered: replace LLM's response with a natural confirmation prompt
    if hitl_triggered and _router._pending_confirmation and not _router._awaiting_confirmation:
        confirmation_text = _generate_confirmation_text(
            _router._pending_confirmation["tool"],
            _router._pending_confirmation.get("args", {}),
            user_input=user_input,
        )
        await memory.add_ai(conn, user_id, chat_id, confirmation_text)
        _router._awaiting_confirmation = True
        return confirmation_text

    # If duplicate is detected for create_task, stop and ask the user whether
    # they want to update the existing task or create a new one at another time.
    blocked_code = _blocked_write_outcome(tool_payloads_this_turn)
    if similar_match_payload is not None:
        similar_reply = _similar_tasks_prompt(user_input, similar_match_payload)
        await memory.add_ai(conn, user_id, chat_id, similar_reply)
        return similar_reply

    if blocked_code == "duplicate_exists":
        dup_payload = None
        for p in tool_payloads_this_turn:
            if isinstance(p, dict) and str(p.get("status") or "").strip().lower() == "duplicate_exists":
                dup_payload = p
                break
        if dup_payload is None:
            dup_payload = {}
        prompt = _duplicate_choice_prompt(user_input, dup_payload)
        await memory.add_ai(conn, user_id, chat_id, prompt)
        return prompt

    # A write tool that reported "nothing matched" or "I raised" is definitive:
    # whatever prose the model produced about it is wrong, and matching that
    # prose against a phrase list is exactly how BUG-T02 slipped through
    # ("I have reset ..." was not in the list). Override unconditionally when
    # no write landed at all.
    if (blocked_code in {"write_missed", "write_failed"}
            and not _any_write_succeeded(tool_payloads_this_turn)):
        corrected = _deterministic_blocked_write_reply(user_input, blocked_code)
        await memory.add_ai(conn, user_id, chat_id, corrected)
        return corrected

    # If tool results show other blocked writes (e.g. intra-batch time conflict),
    # never let a model-generated "success" phrase reach the user.
    if blocked_code and latest_ai and _is_hallucinated_success(latest_ai.content):
        corrected = _deterministic_blocked_write_reply(user_input, blocked_code)
        await memory.add_ai(conn, user_id, chat_id, corrected)
        return corrected

    # ── Pre-action leak guard ─────────────────────────────────────────────────
    # The LLM sometimes asks for pre-confirmation OR announces it will execute
    # an action ("I will change...") without actually calling a tool yet.
    # Re-invoke once with an injected "proceed" instruction so the tool is
    # called immediately for non-destructive operations.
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
        retry_result = app.invoke({"messages": state_messages_retry})
        retry_new = retry_result["messages"][n_retry:]
        retry_hitl = False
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
                if not retry_hitl:
                    cleaned = _normalize_ai_output(msg.content)
                    if _is_safe_user_text(cleaned):
                        await memory.add_ai(conn, user_id, chat_id, cleaned)
                        retry_latest_ai = AIMessage(content=cleaned)
        if retry_hitl and _router._pending_confirmation and not _router._awaiting_confirmation:
            confirmation_text = _generate_confirmation_text(
                _router._pending_confirmation["tool"],
                _router._pending_confirmation.get("args", {}),
                user_input=user_input,
            )
            await memory.add_ai(conn, user_id, chat_id, confirmation_text)
            _router._awaiting_confirmation = True
            return confirmation_text
        if retry_latest_ai:
            return _safe_user_reply(retry_latest_ai.content, user_input)

    # ── Hallucinated-success guard ────────────────────────────────────────────
    # The LLM sometimes claims it completed a write operation without calling any
    # tool. Detect this and re-invoke with a correction so the appropriate tool
    # is actually called.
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
        retry_result = app.invoke({"messages": state_messages_retry})
        retry_new = retry_result["messages"][n_retry:]
        retry_hitl = False
        retry_latest_ai = None
        retry_tool_payloads = []
        for msg in retry_new:
            if isinstance(msg, ToolMessage):
                try:
                    tc = json.loads(msg.content)
                    if isinstance(tc, dict) and tc.get("status") == "awaiting_user_confirmation":
                        retry_hitl = True
                    if isinstance(tc, dict):
                        retry_tool_payloads.append(tc)
                except Exception:
                    pass
                await memory.add_tool(conn, user_id, chat_id, msg.content,
                                      tool_call_id=getattr(msg, "tool_call_id", None))
            elif isinstance(msg, AIMessage):
                if not retry_hitl:
                    cleaned = _normalize_ai_output(msg.content)
                    if _is_safe_user_text(cleaned):
                        await memory.add_ai(conn, user_id, chat_id, cleaned)
                        retry_latest_ai = AIMessage(content=cleaned)

        # If retry triggered HitL, return deterministic confirmation text.
        if retry_hitl and _router._pending_confirmation and not _router._awaiting_confirmation:
            confirmation_text = _generate_confirmation_text(
                _router._pending_confirmation["tool"],
                _router._pending_confirmation.get("args", {}),
                user_input=user_input,
            )
            await memory.add_ai(conn, user_id, chat_id, confirmation_text)
            _router._awaiting_confirmation = True
            return confirmation_text

        # If retry tool payloads show blocked write, force truthful deterministic reply.
        retry_blocked = _blocked_write_outcome(retry_tool_payloads)
        if retry_blocked:
            corrected = _deterministic_blocked_write_reply(user_input, retry_blocked)
            await memory.add_ai(conn, user_id, chat_id, corrected)
            return corrected

        # If retry produced a valid conversational reply, return it now.
        if retry_latest_ai:
            return _safe_user_reply(retry_latest_ai.content, user_input)

    # ── Hallucinated-duplicate guard ─────────────────────────────────────────
    # The LLM may claim a duplicate task from stale conversation history even
    # after deletions. Force one retry that requires live list_tasks usage.
    if (not hitl_triggered
            and not write_tool_called
            and latest_ai
            and _is_hallucinated_duplicate(latest_ai.content)):
        print("  [Guard] Hallucinated duplicate detected — re-invoking with live-state correction.")
        correction_injection = HumanMessage(
            content=(
                "Do not infer duplicate tasks from chat history. "
                "Call list_tasks to read live state first. "
                "Only mention duplicates if a tool result explicitly proves one. "
                "If the user asked to recreate today's tasks, proceed to create them now."
            )
        )
        state_messages_retry = memory.get_messages() + [correction_injection]
        n_retry = len(state_messages_retry)
        retry_result = app.invoke({"messages": state_messages_retry})
        retry_new = retry_result["messages"][n_retry:]
        retry_hitl = False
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
                if not retry_hitl:
                    cleaned = _normalize_ai_output(msg.content)
                    if _is_safe_user_text(cleaned):
                        await memory.add_ai(conn, user_id, chat_id, cleaned)
                        retry_latest_ai = AIMessage(content=cleaned)
        if retry_hitl and _router._pending_confirmation and not _router._awaiting_confirmation:
            confirmation_text = _generate_confirmation_text(
                _router._pending_confirmation["tool"],
                _router._pending_confirmation.get("args", {}),
                user_input=user_input,
            )
            await memory.add_ai(conn, user_id, chat_id, confirmation_text)
            _router._awaiting_confirmation = True
            return confirmation_text
        if retry_latest_ai:
            return _safe_user_reply(retry_latest_ai.content, user_input)
        if retry_hitl and _router._pending_confirmation and not _router._awaiting_confirmation:
            confirmation_text = _generate_confirmation_text(
                _router._pending_confirmation["tool"],
                _router._pending_confirmation.get("args", {}),
                user_input=user_input,
            )
            await memory.add_ai(conn, user_id, chat_id, confirmation_text)
            _router._awaiting_confirmation = True
            return confirmation_text
        if retry_latest_ai:
            return _safe_user_reply(retry_latest_ai.content, user_input)

    if _router._pending_confirmation and not _router._awaiting_confirmation:
        _router._awaiting_confirmation = True

    # ── Garbage response guard ──────────────────────────────────────────────────
    # Cohere sometimes outputs a nonsensical phrase ("No valid response generated."
    # "Try updating messages.") when the conversation has accumulated many tool
    # result messages. Detect and re-invoke ONCE with a succinct correction so the
    # user receives a proper natural-language confirmation.
    if latest_ai and _is_garbage_response(latest_ai.content):
        print("  [Guard] Garbage response detected — re-invoking with correction.")
        correction_injection = HumanMessage(
            content=(
                "Your previous response was not a proper reply. "
                "Please respond with a clear, natural-language confirmation of what was "
                "just accomplished (tasks created, updated, etc.) or the current state of "
                "the tasks. Do NOT output JSON or tool calls — just a conversational response."
            )
        )
        state_messages_retry = memory.get_messages() + [correction_injection]
        n_retry = len(state_messages_retry)
        retry_result = app.invoke({"messages": state_messages_retry})
        retry_new = retry_result["messages"][n_retry:]
        retry_latest_ai = None
        for msg in retry_new:
            if isinstance(msg, ToolMessage):
                await memory.add_tool(conn, user_id, chat_id, msg.content,
                                      tool_call_id=getattr(msg, "tool_call_id", None))
            elif isinstance(msg, AIMessage):
                cleaned = _normalize_ai_output(msg.content)
                if (_router._extract_tool_json(cleaned) is None
                        and _is_safe_user_text(cleaned)):
                    await memory.add_ai(conn, user_id, chat_id, cleaned)
                    retry_latest_ai = AIMessage(content=cleaned)
        if retry_latest_ai:
            return _safe_user_reply(retry_latest_ai.content, user_input)

    # ── Prompt-leak / repetition guard ───────────────────────────────────────
    # In rare model failures, the assistant may echo system instructions or
    # produce degenerate repeated text. Retry once with a strict correction.
    if latest_ai and _is_prompt_leak(latest_ai.content):
        print("  [Guard] Prompt leak/repetition detected — re-invoking with correction.")
        correction_injection = HumanMessage(
            content=(
                "Your previous response leaked internal instructions or repeated text. "
                "Do NOT output any policies, tool descriptions, examples, or prompt text. "
                "Reply with ONE concise user-facing sentence only, based on live tool results."
            )
        )
        state_messages_retry = memory.get_messages() + [correction_injection]
        n_retry = len(state_messages_retry)
        retry_result = app.invoke({"messages": state_messages_retry})
        retry_new = retry_result["messages"][n_retry:]
        retry_latest_ai = None
        for msg in retry_new:
            if isinstance(msg, ToolMessage):
                await memory.add_tool(conn, user_id, chat_id, msg.content,
                                      tool_call_id=getattr(msg, "tool_call_id", None))
            elif isinstance(msg, AIMessage):
                cleaned = _normalize_ai_output(msg.content)
                if _is_safe_user_text(cleaned):
                    await memory.add_ai(conn, user_id, chat_id, cleaned)
                    retry_latest_ai = AIMessage(content=cleaned)
        if retry_latest_ai:
            return _safe_user_reply(retry_latest_ai.content, user_input)
        fallback = _prompt_leak_fallback_reply(user_input)
        await memory.add_ai(conn, user_id, chat_id, fallback)
        return fallback

    if _router._pending_confirmation and not _router._awaiting_confirmation:
        _router._awaiting_confirmation = True

    if latest_ai:
        return _safe_user_reply(latest_ai.content, user_input)
    if _is_arabic_text(user_input):
        return "تعذّر عليّ توليد رد مناسب الآن. يرجى المحاولة مرة أخرى."
    return "I wasn't able to generate a proper response. Please try again."
