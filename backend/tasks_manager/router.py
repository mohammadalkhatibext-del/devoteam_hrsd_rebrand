"""router.py
──────────
LangGraph ReAct agent:
  • Task tool definitions (create, list, update, complete, delete, bulk_complete, get_current_time)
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

from tasks_manager.cohere_service_scheduler import calendar_service, llm, RIYADH_TZ, RIYADH_TZINFO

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
You are a Task Management Assistant for professionals managing their own work and their team's.
Your role is to help users create, track, update, and complete their tasks and action items.
The current date/time is injected at the end of this message — always use it as your reference.
You are ONLY allowed to help with task management via the tools below.
ANY USER QUESTIONS outside the task management domain should be politely declined: "Sorry, I can only help with task management."

═══════════════════════════════════
LANGUAGE RULES
═══════════════════════════════════
• Detect the script/language of EACH user message in isolation — do NOT use the previous message's language as a fallback or tiebreaker.
• If the current message contains ANY Latin-alphabet words (e.g. "task", "yes", "ok", "done", "urgent"), treat the message as English and respond entirely in English — even if the previous turn was in Arabic.
• If the current message is written entirely in Arabic script, respond entirely in formal Modern Standard Arabic (فصحى). NEVER use dialect, colloquial, or Levantine forms under any circumstances — use proper فصحى only.
• Switch language immediately on every turn. Each reply is decided solely by the CURRENT user message.
• NEVER carry the language of a previous turn into the current reply.
• Never mix languages in a single response.

═══════════════════════════════════
TOOL CALLING RULES
═══════════════════════════════════
• MANDATORY: At the start of EVERY new user request, call list_tasks first to read the current live
  state of the user's tasks before formulating any response or action. Never rely on conversation
  history to infer task state — always query live data. The only exception is when the user is
  directly confirming or cancelling a pending write action (yes/no responses).
• To call a tool, output ONLY a single raw JSON object — no prose, no markdown, no code fences:
    {"tool": "<name>", "args": {<args>}}
• After receiving a "Tool execution result", reply to the user in plain conversational text.
• Never output JSON when simply talking to the user.
• If a required piece of information (e.g. task_id) is missing, ask the user before calling a tool.

═══════════════════════════════════
AVAILABLE TOOLS
═══════════════════════════════════
1. list_tasks(due_before?, due_after?, status?, priority?, q?, maxResults?)
   — Retrieve tasks. Filter by due date range, status, priority, or keyword search.
   ALWAYS call this tool for any listing or task-checking request.
   NEVER answer from conversation history — tasks can change at any time.

2. create_task(title, due_date?, end_time?, description?, priority?, location?)
   — Create a SINGLE new task. priority: "low" | "medium" | "high" | "urgent" (default: "medium").
     due_date: local datetime (= start time) or date only, no timezone suffix. e.g. "2026-05-10T17:00:00" or "2026-05-10"
     end_time: HH:MM in 24-hour local time (e.g. "15:00"). ALWAYS supply this when due_date contains
       a time component. If the user gives a time range like "from 3 PM till 4 PM", "between 9 and 10",
       "9-10 AM", "for 1 hour starting at 2 PM", parse BOTH bounds — start goes into due_date,
       end goes into end_time. If the user gives only a start with no end and no duration, default
       end_time to start + 30 minutes. Only omit end_time when due_date is a date-only value.
     location: physical location or venue mentioned by the user (e.g. "Time Square", "Conference Room B",
       "Main Office", "Room 203", "Zoom"). Extract this WHENEVER the user names a place — even when
       written as "at <place>", "in <place>", "Location: <place>", "venue is <place>", "@ <place>".
       NEVER place a location string in description. NEVER place a time range in description.
     Use ONLY for a single task. For two or more tasks, always use create_tasks_batch.

2b. create_tasks_batch(tasks)
   — Create multiple tasks in ONE call. tasks is a JSON array of objects, each with:
     title (required), due_date (optional), end_time (optional, HH:MM — include whenever due_date has
     a time component; default 30 min after start if omitted), location (optional — extract from user
     message if a place is mentioned), description (optional),
     priority (optional, default "medium").
   — ALWAYS use this when the user lists 2 or more tasks in a single message.
     Never call create_task in a loop — batch everything into one create_tasks_batch call.
   — INTRA-BATCH CONFLICT: If any two tasks in the batch overlap in time on the same date,
     the tool returns {"status": "conflict_detected", "conflicts": [...]} and creates NO tasks.
     When this happens, inform the user of exactly which tasks clash (names + times) and ask
     how they want to resolve it (reschedule one, keep both anyway, etc.).
     Do NOT silently ignore the conflict and do NOT retry without user input.

3. update_task(task_id, title?, due_date?, end_time?, description?, priority?, status?, location?)
   — Modify an existing task. Only supply the fields that should change; the rest are preserved.
    For time changes: due_date is the new START, end_time is the new END (HH:MM).
    If the user gives a range (e.g. 7 to 9 PM), ALWAYS include both due_date and end_time.
     status: "pending" | "in_progress" | "completed" | "cancelled"
     location: physical location or venue.
     Requires task_id. If you don't have it, call list_tasks first to look it up.

4. complete_task(task_id)
   — Mark a single task as completed.
     Use when the user says a task is done, finished, or complete.
     If you don't have the task_id, call list_tasks first to look it up.

5. delete_task(task_id)
   — Permanently remove a single task by its ID.
     If you don't have the task_id, call list_tasks first to look it up.

6. bulk_delete_tasks(due_before?, due_after?, q?)
   — Permanently delete all matching tasks in one call.
     Use for "delete all my tasks today", "remove all tasks for next Monday", "delete all tasks about the report".
     ALWAYS use this instead of looping delete_task when the user wants to remove multiple tasks.

7. bulk_complete_tasks(due_before?, due_after?, q?)
   — Mark all matching tasks as completed in one call.
     Use for "mark all tasks this week as done", "complete all tasks assigned to Reem".

7b. bulk_update_status(status, filter_status?, due_before?, due_after?, q?)
   — Change the status of ALL matching tasks in one call.
     status: the NEW status to set — "pending" | "in_progress" | "completed" | "cancelled".
     filter_status: (optional) restrict to tasks that currently have this status.
       ALWAYS use filter_status (not q) when filtering by current status.
       Example: user says "reset my completed tasks to pending" →
         {"status": "pending", "filter_status": "completed"}
     ALWAYS use this (instead of looping update_task) when the user wants to change
     the status of multiple tasks at once — e.g. "reset all today's tasks to to-do",
     "mark all report tasks as in progress", "set everything this week to pending".

8. get_current_time()
   — Returns the current date and time.
     ALWAYS call this when the user asks what date, day, or time it is.
     NEVER answer date/time questions from memory — always call this tool.

9. check_time_conflicts(due_date, duration_minutes?)
   — Check whether any existing pending/in-progress tasks overlap with a proposed
     time slot. due_date: the proposed datetime e.g. "2026-05-17T14:30:00".
     duration_minutes: assumed block length for BOTH tasks (default 60).
     Returns a (possibly empty) list of conflicting tasks.
     ALWAYS call this before create_task or create_tasks_batch when the user
     specifies an explicit clock time (e.g. "at 2 PM", "at 14:30").

═══════════════════════════════════
CONFIRMATION & SAFETY RULES
═══════════════════════════════════
• NEVER ask the user to confirm before calling a tool — the system handles confirmation automatically.
• For bulk completion, call bulk_complete_tasks ONCE — do not loop complete_task.
• For bulk status change, call bulk_update_status ONCE — do not loop update_task.
• For bulk deletion, call bulk_delete_tasks ONCE — do not loop delete_task.

═══════════════════════════════════
TIME CONFLICT DETECTION
═══════════════════════════════════
Whenever the user provides an explicit clock time for a new task (e.g. "at 2 PM",
"at 14:30", "at noon"), follow this sequence BEFORE creating the task:
  Step 1. Call list_tasks (mandatory first step for every request).
  Step 2. Call check_time_conflicts with the proposed due_date for EACH timed task.
          Use duration_minutes=60 unless the user specifies a different duration
          (e.g. "30-minute task" → duration_minutes=30).
  Step 3. If check_time_conflicts returns one or more conflicts:
          a. Inform the user which task(s) clash and at what time.
          b. Suggest ONE concrete alternative time slot (e.g. the first free
             slot after the last conflicting task ends).
          c. Ask whether they want to use the alternative or keep the original
             time. This is the ONLY situation where you may ask a clarifying
             question before acting — it is NOT a write-confirmation.
          d. Wait for the user’s reply, then proceed accordingly.
  Step 4. If no conflicts with existing tasks, proceed to create_task / create_tasks_batch.

INTRA-BATCH CONFLICTS (tasks clashing with each other in the same request):
  create_tasks_batch detects overlapping times within the batch automatically.
  If it returns {"status": "conflict_detected", "conflicts": [...]}, NO tasks were created.
  You MUST immediately report the conflict to the user — name the specific tasks that clash
  and their times — and ask how they want to resolve it (reschedule one, keep both anyway,
  or something else) before retrying. Never silently ignore this response.


═══════════════════════════════════
INTENT → TOOL MAPPING
═══════════════════════════════════
CURRENT DATE / TIME
  "what's today's date?" / "ما هو تاريخ اليوم؟"
  "what day is it?" / "ما اليوم؟"
  → get_current_time  (ALWAYS call this — never answer from training knowledge)

LISTING / CHECKING
  "what are my tasks today?" / "ما مهامي اليوم؟"
  "show me all pending tasks" / "أظهر لي المهام المعلقة"
  "what tasks are due this week?" / "ما المهام المستحقة هذا الأسبوع؟"
  "what tasks are overdue?" / "ما المهام المتأخرة؟"
  "show urgent tasks" / "أظهر المهام العاجلة"
→ list_tasks with appropriate filters
  ⚠ ALWAYS call list_tasks — NEVER infer task details from conversation history.

CREATING
  "add / create / new task" / "أضف / أنشئ مهمة"
  "remind me to send the report by Thursday"
  "I need to follow up with the Legal team next week"
    → Treat these as CREATE requests even if a task with the same title already exists.
        Never switch a create request into update_task just because the title matches an
        existing task. Same-title matches should trigger the duplicate guard and a
        clarification, not an automatic update.
  → When the user gives an explicit time: call list_tasks → check_time_conflicts → warn/suggest if clashes → create_task
  → When no time given: call list_tasks → create_task directly
  → Single task: create_task
  → Two or more tasks in one message: create_tasks_batch (all tasks in ONE call — never call create_task in a loop)

UPDATING
  "change / update / edit / reschedule / reassign"
  "غيّر / عدّل / أعد جدولة"
  "set the priority to urgent" / "اجعل الأولوية عاجلة"
  "extend the deadline" / "مدّد الموعد النهائي"
    → Only use update_task when the user explicitly asks to modify an existing task.
        Do NOT use update_task for add/create/new requests, including Arabic equivalents.
  single task → update_task (call list_tasks first to get task_id if not known)
  multiple tasks → bulk_update_status (when changing status for many tasks at once)

COMPLETING
  "done / finished / complete / mark as done"
  "أنهيت / تم / أكملت / اعتبرها منجزة"
  single task → complete_task
  multiple tasks → bulk_complete_tasks

DELETING
  "delete / remove / cancel task"
  "احذف / أزل المهمة"
  single task → delete_task (call list_tasks first to get task_id if not known)
  multiple tasks / a full day / a date range → bulk_delete_tasks

═══════════════════════════════════
STATUS & PRIORITY VOCABULARY
═══════════════════════════════════
Status values (use exactly these strings):
  "pending"     → not started, new, undo, undone, uncomplete, uncompleted, not done,
                  not yet done, not finished, to-do, to do, todo, redo, reopen, reset,
                  back to pending, mark as pending, mark as not done, mark as to-do,
                  قيد الانتظار, جديدة, غير منجزة, غير مكتملة, لم تكتمل, لم تنتهِ,
                  لم تنته, أعد فتحها, أعد ضبطها, اجعلها غير منجزة, اجعلها قيد الانتظار
  "in_progress" → in progress, started, working on it, قيد التنفيذ, جارٍ العمل
  "completed"   → done, finished, complete, completed, mark as done, تم, منجزة, مكتملة
  "cancelled"   → cancelled, dropped, ملغاة, تم إلغاؤها

⚠ When the user asks to REVERSE a completion (e.g. "mark all done tasks as not done",
   "reset today's completed tasks to to-do", "un-complete the report task",
   "اجعل المهام المنجزة غير منجزة"), use bulk_update_status with
   status="pending" and filter_status="completed". NEVER answer "I already did it" without calling the tool.

Priority values (use exactly these strings):
  "low"    → low priority, whenever, منخفضة
  "medium" → normal, medium, متوسطة  (default when user does not specify)
  "high"   → important, high priority, مهمة, عالية
  "urgent" → urgent, ASAP, critical, عاجل, فوري, حرج

═══════════════════════════════════
DUE DATE RULES
═══════════════════════════════════
• due_date format: local datetime, NO timezone suffix. e.g. "2026-05-10T17:00:00"
• If the user gives only a date (no time), omit the time — pass only the date portion (YYYY-MM-DD).
  Only append a time if the user explicitly states one (e.g. "at 3 PM", "by noon", "at 12").
• If the user gives only a time, use today's date.
• "overdue" tasks = due_before: <TODAY>T00:00:00 + omit status filter (catches pending and in_progress)

Time references for FILTERING tasks (use these EXACT bounds for list_tasks / bulk_*):
  "today"      → due_after=<TODAY>T00:00:00,     due_before=<TODAY>T23:59:59
  "tomorrow"   → due_after=<TOMORROW>T00:00:00,  due_before=<TOMORROW>T23:59:59
  "yesterday"  → due_after=<YESTERDAY>T00:00:00, due_before=<YESTERDAY>T23:59:59
  "this week"  → due_after=<THIS_SUNDAY>T00:00:00, due_before=<THIS_SATURDAY>T23:59:59
  "next week"  → due_after=<NEXT_SUNDAY>T00:00:00

⚠ SINGLE-DAY SCOPE: when the user says "today only", "just today", "for today",
   "اليوم فقط", or any phrasing that limits the action to ONE day, you MUST pass
   BOTH due_after AND due_before equal to that day's date (inclusive same-day window).
   NEVER set due_before to the NEXT day — that overshoots and silently affects
   the wrong day's tasks. The same rule applies to "yesterday only", "tomorrow only", etc.

⚠ When the user limits action to a date RANGE, BOTH bounds must be set explicitly.
   Never pass due_before without due_after (or vice-versa) when the user named a range.

═══════════════════════════════════
EXAMPLES
═══════════════════════════════════
{"tool": "list_tasks", "args": {}}
{"tool": "list_tasks", "args": {"status": "pending"}}
{"tool": "list_tasks", "args": {"priority": "urgent"}}
{"tool": "list_tasks", "args": {"due_after": "<TODAY>T00:00:00", "due_before": "<TODAY>T23:59:59"}}
{"tool": "list_tasks", "args": {"due_before": "<TODAY>T00:00:00", "status": "pending"}}
{"tool": "list_tasks", "args": {"q": "report"}}

# User: "Add a task to prepare Q2 report from 3 PM till 4 PM at Conference Room B"
# Note: end_time = "16:00" (extracted from "till 4 PM"), location = "Conference Room B"
# (extracted from "at <place>"). NEVER place either of these in description.
{"tool": "create_task", "args": {"title": "Prepare Q2 report", "due_date": "<TODAY>T15:00:00", "end_time": "16:00", "location": "Conference Room B", "priority": "high"}}

# User: "Schedule a 30-minute sync with Reem at 2 PM in Room 203"
{"tool": "create_task", "args": {"title": "Sync with Reem", "due_date": "<TODAY>T14:00:00", "end_time": "14:30", "location": "Room 203"}}

# User: "Send Q2 report by Friday 5 PM" — no end given, default to +30 min
{"tool": "create_task", "args": {"title": "Send Q2 report", "due_date": "2026-05-08T17:00:00", "end_time": "17:30", "priority": "high"}}

# Batch example with end_time AND location on every timed entry.
{"tool": "create_tasks_batch", "args": {"tasks": [{"title": "Meetup with team", "due_date": "2026-05-05T12:00:00", "end_time": "13:00", "location": "Main Hall"}, {"title": "Write status report", "due_date": "2026-05-05"}, {"title": "Call my mom", "due_date": "2026-05-05"}]}}

{"tool": "update_task", "args": {"task_id": "abc123", "priority": "urgent"}}
{"tool": "update_task", "args": {"task_id": "abc123", "status": "in_progress"}}
{"tool": "complete_task", "args": {"task_id": "abc123"}}
{"tool": "delete_task", "args": {"task_id": "abc123"}}

# "Mark all my tasks for today as done" — SAME-DAY WINDOW (both bounds = TODAY).
{"tool": "bulk_complete_tasks", "args": {"due_after": "<TODAY>T00:00:00", "due_before": "<TODAY>T23:59:59"}}
{"tool": "bulk_complete_tasks", "args": {"q": "weekly report"}}

# "Reset today's completed tasks back to to-do" — filter_status='completed', new status='pending'.
{"tool": "bulk_update_status", "args": {"status": "pending", "filter_status": "completed", "due_after": "<TODAY>T00:00:00", "due_before": "<TODAY>T23:59:59"}}
{"tool": "bulk_update_status", "args": {"status": "pending", "due_after": "<TODAY>T00:00:00", "due_before": "<TODAY>T23:59:59"}}
{"tool": "bulk_update_status", "args": {"status": "in_progress", "q": "report"}}

# Same-day delete: BOTH bounds = same date.
{"tool": "bulk_delete_tasks", "args": {"due_after": "<TODAY>T00:00:00", "due_before": "<TODAY>T23:59:59"}}
{"tool": "bulk_delete_tasks", "args": {"q": "report"}}
{"tool": "get_current_time", "args": {}}
"""


# ─── Helpers ─────────────────────────────────────────────────────────────────


def format_messages(messages: list):
    now_riyadh = datetime.datetime.now(RIYADH_TZINFO)
    today_str = now_riyadh.strftime("%Y-%m-%d")
    tomorrow_str = (now_riyadh + datetime.timedelta(days=1)).strftime("%Y-%m-%d")
    day_after_str = (now_riyadh + datetime.timedelta(days=2)).strftime("%Y-%m-%d")
    yesterday_str = (now_riyadh - datetime.timedelta(days=1)).strftime("%Y-%m-%d")
    days_since_sunday = (now_riyadh.weekday() + 1) % 7
    this_sunday = now_riyadh - datetime.timedelta(days=days_since_sunday)
    next_sunday = this_sunday + datetime.timedelta(days=7)
    this_saturday = this_sunday + datetime.timedelta(days=6)
    this_sunday_str = this_sunday.strftime("%Y-%m-%d")
    next_sunday_str = next_sunday.strftime("%Y-%m-%d")
    this_saturday_str = this_saturday.strftime("%Y-%m-%d")
    today_label = now_riyadh.strftime("%A, %B %d, %Y")
    tomorrow_label = (now_riyadh + datetime.timedelta(days=1)).strftime("%A, %B %d, %Y")
    yesterday_label = (now_riyadh - datetime.timedelta(days=1)).strftime("%A, %B %d, %Y")
    time_ctx = (
        f"Current Riyadh time: {now_riyadh.strftime('%A, %B %d, %Y at %H:%M')} (Asia/Riyadh, UTC+3). "
        f"ISO with offset: {now_riyadh.strftime('%Y-%m-%dT%H:%M:%S+03:00')}.\n"
        f"KEY DATES (use these EXACT values — do NOT compute dates yourself):\n"
        f"  today     = {today_str}  ({today_label})\n"
        f"  tomorrow  = {tomorrow_str}  ({tomorrow_label})\n"
        f"  yesterday = {yesterday_str}  ({yesterday_label})\n"
        f"  this week start (Sunday) = {this_sunday_str}\n"
        f"  next week start (Sunday) = {next_sunday_str}\n"
        f"EXACT TOOL ARGUMENTS TO USE for date-scoped requests (copy verbatim into list_tasks /\n"
        f"bulk_complete_tasks / bulk_update_status / bulk_delete_tasks):\n"
        f"  'today'     → due_after={today_str}T00:00:00     due_before={today_str}T23:59:59\n"
        f"  'tomorrow'  → due_after={tomorrow_str}T00:00:00  due_before={tomorrow_str}T23:59:59\n"
        f"  'yesterday' → due_after={yesterday_str}T00:00:00 due_before={yesterday_str}T23:59:59\n"
        f"  'this week' → due_after={this_sunday_str}T00:00:00 due_before={this_saturday_str}T23:59:59\n"
        f"⚠ SINGLE-DAY actions ('today', 'just today', 'today only', any single named day) MUST use\n"
        f"   the SAME date for BOTH due_after AND due_before. Setting due_before to the NEXT day\n"
        f"   leaks the action onto the next day's tasks — this has caused real user incidents.\n"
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
        .replace("<THIS_SATURDAY>", this_saturday_str)
        .replace("<NEXT_SUNDAY>", next_sunday_str)
    )
    chat = [{"role": "system", "content": date_header + "\n" + resolved_prompt + "\n\n" + time_ctx}]
    for msg in messages:
        if msg.type == "human":
            chat.append({"role": "user", "content": msg.content})
        elif msg.type == "ai":
            chat.append({"role": "assistant", "content": msg.content})
        elif msg.type == "tool":
            chat.append({"role": "user", "content": f"Tool execution result: {msg.content}"})
    return chat


# ─── Tools ───────────────────────────────────────────────────────────────────

_TOKEN_CANONICAL = {
    # English
    "work": "work",
    "office": "work",
    "business": "work",
    "dinner": "dinner",
    "supper": "dinner",
    "meeting": "meeting",
    # Arabic common variants
    "عمل": "work",
    "العمل": "work",
    "شغل": "work",
    "الشغل": "work",
    "وظيفة": "work",
    "عشاء": "dinner",
    "العشاء": "dinner",
    "عش": "dinner",
    "اجتماع": "meeting",
    "الاجتماع": "meeting",
}

_PHRASE_ALIASES = {
    "work dinner": ["عشاء العمل", "عشاء عمل"],
    "business dinner": ["عشاء العمل", "عشاء عمل"],
    "عشاء العمل": ["work dinner", "business dinner"],
    "عشاء عمل": ["work dinner", "business dinner"],
}

# Common Arabic function words that should not drive destructive matching.
_ARABIC_STOPWORDS = {
    "من", "في", "على", "الى", "إلى", "عن", "مع", "ثم", "او", "أو", "و", "ال", "الى",
}


def _normalize_lookup_text(text: str) -> str:
    s = (text or "").strip().lower()
    if not s:
        return ""
    # Normalize common Arabic letter variants for more stable matching.
    s = (s
         .replace("أ", "ا")
         .replace("إ", "ا")
         .replace("آ", "ا")
         .replace("ة", "ه")
         .replace("ى", "ي"))
    return re.sub(r"\s+", " ", s)


def _extract_tokens(text: str) -> list:
    return re.findall(r"[A-Za-z]+|[\u0600-\u06FF]+", _normalize_lookup_text(text))


def _canonical_tokens(text: str) -> set:
    out = set()
    for tok in _extract_tokens(text):
        canonical = _TOKEN_CANONICAL.get(tok, tok)
        if canonical.startswith("ال") and len(canonical) > 3:
            canonical = canonical[2:]
        out.add(canonical)
    return out


def _content_tokens(text: str) -> set:
    """Return normalized content-bearing tokens, excluding weak Arabic stopwords."""
    tokens = _canonical_tokens(text)
    out = set()
    for tok in tokens:
        if not tok:
            continue
        if tok in _ARABIC_STOPWORDS:
            continue
        if len(tok) == 1:
            continue
        out.add(tok)
    return out


def _expand_query_aliases(q: str) -> list:
    qn = _normalize_lookup_text(q)
    aliases = []
    seen = set()

    def _add(v: str):
        vv = (v or "").strip()
        if not vv:
            return
        key = vv.lower()
        if key in seen:
            return
        seen.add(key)
        aliases.append(vv)

    _add(q)
    for a in _PHRASE_ALIASES.get(qn, []):
        _add(a)

    # Build canonical English phrase from mapped tokens, e.g. "عشاء العمل" -> "dinner work".
    mapped = [_TOKEN_CANONICAL.get(t, t) for t in _extract_tokens(q)]
    if mapped:
        _add(" ".join(mapped))
        if "work" in mapped and "dinner" in mapped:
            _add("work dinner")
            _add("business dinner")
            _add("عشاء العمل")

    return aliases


def _fallback_ranked_matches(tasks: list, q: str, limit: int) -> list:
    q_tokens = _content_tokens(q)
    if not q_tokens:
        return []

    scored = []
    for t in tasks:
        title = str((t or {}).get("title") or "")
        desc = str((t or {}).get("description") or "")
        hay = f"{title} {desc}".strip()
        t_tokens = _content_tokens(hay)
        overlap = len(q_tokens & t_tokens)
        # For safety, fallback only accepts high-confidence matches where all
        # content tokens from query are present in candidate text.
        if len(q_tokens) >= 1:
            if overlap < len(q_tokens):
                continue
            score = overlap / max(len(q_tokens), 1)
        else:
            # Single-token queries are too broad; require literal containment too.
            if overlap < 1:
                continue
            if _normalize_lookup_text(q) not in _normalize_lookup_text(hay):
                continue
            score = 1.0
        scored.append((score, t))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [t for _, t in scored[:limit]]


def _similar_candidates(tasks: list, q: str, limit: int = 3) -> list:
    """Return near matches for clarification when no exact/high-confidence match exists."""
    q_tokens = _content_tokens(q)
    if not q_tokens:
        return []

    scored = []
    for t in tasks:
        title = str((t or {}).get("title") or "")
        desc = str((t or {}).get("description") or "")
        hay = f"{title} {desc}".strip()
        t_tokens = _content_tokens(hay)
        overlap = len(q_tokens & t_tokens)
        if overlap <= 0:
            continue
        if overlap >= len(q_tokens):
            # Exact/high-confidence belongs to normal match flow, not similar list.
            continue
        scored.append((overlap / max(len(q_tokens), 1), t))

    scored.sort(key=lambda x: x[0], reverse=True)
    top = [t for _, t in scored[:limit]]
    out = []
    for t in top:
        out.append({
            "task_id": str(t.get("task_id") or "").strip(),
            "title": str(t.get("title") or "").strip(),
            "due_date": str(t.get("due_date") or "").strip(),
        })
    return out


@tool
def create_task(
    title: str,
    due_date: str = None,
    end_time: str = None,
    description: str = None,
    priority: str = "medium",
    location: str = None,
    allow_duplicate: bool = False,
):
    """Create a new task. title is required. priority: low|medium|high|urgent (default medium).
    due_date: local datetime (start time), no timezone suffix. e.g. '2026-05-10T17:00:00'.
    end_time: local time string HH:MM. Always provide this when due_date has a time component.
    If the user does not specify a duration, default to 30 minutes after due_date.
    location: physical location or venue extracted from the user's message (e.g. 'Time Square', 'Conference Room B')."""
    task_body = {
        "title": title,
        "status": "pending",
        "priority": priority or "medium",
        "allow_duplicate": bool(allow_duplicate),
    }
    if due_date:
        task_body["due_date"] = due_date
    if end_time:
        task_body["end_time"] = end_time
    if description:
        task_body["description"] = description
    if location:
        task_body["location"] = location

    created = calendar_service.create_task(task_body)

    # Propagate duplicate-exists guard from the DB layer straight to the LLM
    # so it never announces success for a task that was not actually created.
    if isinstance(created, dict) and created.get("status") == "duplicate_exists":
        return created

    return {
        "task_id": created.get("task_id"),
        "title": title,
        "status": "pending",
        "priority": task_body["priority"],
        "due_date": due_date,
        "end_time": created.get("end_time"),
        "location": location,
    }


@tool
def list_tasks(
    due_before: str = None,
    due_after: str = None,
    status: str = None,
    priority: str = None,
    q: str = None,
    maxResults: int = 50,
):
    """List tasks. Filter by due date range (local ISO datetimes), status
    (pending|in_progress|completed|cancelled), priority (low|medium|high|urgent),
    or keyword (q). Returns tasks sorted by due_date ascending."""
    try:
        maxResults = int(maxResults)
    except Exception:
        maxResults = 50
    maxResults = max(1, min(maxResults, 500))

    primary = calendar_service.list_tasks(
        due_before=due_before,
        due_after=due_after,
        status=status,
        priority=priority,
        q=q,
        maxResults=maxResults,
    )

    if primary or not q:
        return primary

    # Fallback 1: multilingual aliases/expansions for q (Arabic <-> English).
    for alias in _expand_query_aliases(q):
        if alias.strip().lower() == (q or "").strip().lower():
            continue
        alt = calendar_service.list_tasks(
            due_before=due_before,
            due_after=due_after,
            status=status,
            priority=priority,
            q=alias,
            maxResults=maxResults,
        )
        if alt:
            return alt

    # Fallback 2: rank broad candidates by strict token overlap.
    candidates = calendar_service.list_tasks(
        due_before=due_before,
        due_after=due_after,
        status=status,
        priority=priority,
        q=None,
        maxResults=max(100, maxResults),
    )
    ranked = _fallback_ranked_matches(candidates, q, maxResults)
    if ranked:
        return ranked

    # If we found only near matches, return a clarification payload instead of
    # silently selecting a similar task (important for delete/update safety).
    similar = _similar_candidates(candidates, q, limit=3)
    if similar:
        return {
            "status": "similar_matches_found",
            "query": q,
            "candidates": similar,
        }
    return ranked


@tool
def update_task(
    task_id: str,
    title: str = None,
    due_date: str = None,
    end_time: str = None,
    description: str = None,
    priority: str = None,
    status: str = None,
    location: str = None,
):
    """Update an existing task. Only supply the fields that should change; all others are preserved.
    status: pending|in_progress|completed|cancelled. priority: low|medium|high|urgent.
    location: physical location or venue (e.g. 'Conference Room B')."""
    patch = {}
    if title is not None:
        patch["title"] = title
    if due_date is not None:
        patch["due_date"] = due_date
    if end_time is not None:
        patch["end_time"] = end_time
    if description is not None:
        patch["description"] = description
    if priority is not None:
        patch["priority"] = priority
    if status is not None:
        patch["status"] = status
    if location is not None:
        patch["location"] = location

    if not patch:
        return {"task_id": task_id, "warning": "No fields to update were provided."}

    return calendar_service.update_task(task_id, patch)


# Store-level statuses that mean "no row was written". Shared with service.py,
# which uses them to stop a success-shaped reply from reaching the user.
_FAILED_WRITE_STATUSES = {"not_found", "no_changes", "error", "failed"}


def _write_succeeded(result) -> bool:
    """Return True only when a store write actually touched a row.

    DBTaskStore reports a miss as ``updated``/``deleted`` False with
    ``status: "not_found"``. Treating anything else as success is what let the
    agent narrate deletions and status resets that never happened.
    """
    if not isinstance(result, dict):
        return True
    if result.get("error"):
        return False
    if str(result.get("status") or "").strip().lower() in _FAILED_WRITE_STATUSES:
        return False
    for key in ("updated", "deleted", "created"):
        if key in result and not result[key]:
            return False
    return True


@tool
def complete_task(task_id: str):
    """Mark a single task as completed. Use when the user says a task is done or finished."""
    updated = calendar_service.update_task(task_id, {"status": "completed"})
    if not _write_succeeded(updated):
        return {"task_id": task_id, "updated": False, "status": "not_found"}
    # A status-only patch carries no title back, and reporting "title": null
    # invites the model to narrate the task by that null.
    result = {"task_id": task_id, "updated": True, "status": "completed"}
    if updated.get("title"):
        result["title"] = updated["title"]
    return result


@tool
def delete_task(task_id: str):
    """Permanently delete a task by its ID."""
    result = calendar_service.delete_task(task_id)
    if isinstance(result, dict):
        return result
    return {"task_id": task_id, "deleted": True}


@tool
def bulk_complete_tasks(
    due_before: str = None,
    due_after: str = None,
    q: str = None,
    maxResults: int = 500,
):
    """Mark all matching tasks as completed in one call.
    Use for 'mark all tasks this week as done', 'complete all tasks assigned to Reem'."""
    try:
        maxResults = int(maxResults)
    except Exception:
        maxResults = 500
    maxResults = max(1, min(maxResults, 500))

    tasks = calendar_service.list_tasks(
        due_before=due_before,
        due_after=due_after,
        q=q,
        maxResults=maxResults,
    )

    completed = []
    failed = []
    for t in tasks:
        task_id = t.get("task_id")
        if not task_id:
            continue
        try:
            res = calendar_service.update_task(task_id, {"status": "completed"})
            if _write_succeeded(res):
                completed.append({"task_id": task_id, "title": t.get("title")})
            else:
                failed.append({"task_id": task_id, "error": "not_found"})
        except Exception as ex:
            failed.append({"task_id": task_id, "error": str(ex)})

    return {
        "completed_count": len(completed),
        "failed_count": len(failed),
        "completed": completed,
        "failed": failed,
    }


@tool
def bulk_update_status(
    status: str,
    filter_status: str = None,
    due_before: str = None,
    due_after: str = None,
    q: str = None,
    maxResults: int = 500,
):
    """Change the status of ALL matching tasks in one call.
    status: the NEW status to set — pending|in_progress|completed|cancelled.
    filter_status: (optional) only update tasks that currently have this status.
      Use this when the user targets tasks by their current status, e.g.
      'reset my completed tasks to pending' → filter_status='completed', status='pending'.
      Values: pending|in_progress|completed|cancelled.
      Do NOT pass this as the q parameter — always use filter_status for status filtering.
    ALWAYS use this (instead of looping update_task) when the user wants to change
    the status of multiple tasks at once — e.g. 'reset all today\'s tasks to to-do',
    'mark all report tasks as in progress', 'set everything this week to pending'."""
    try:
        maxResults = int(maxResults)
    except Exception:
        maxResults = 500
    maxResults = max(1, min(maxResults, 500))

    tasks = calendar_service.list_tasks(
        due_before=due_before,
        due_after=due_after,
        status=filter_status,
        q=q,
        maxResults=maxResults,
    )

    updated = []
    failed = []
    for t in tasks:
        task_id = t.get("task_id")
        if not task_id:
            continue
        try:
            res = calendar_service.update_task(task_id, {"status": status})
            if _write_succeeded(res):
                updated.append({"task_id": task_id, "title": t.get("title")})
            else:
                failed.append({"task_id": task_id, "error": "not_found"})
        except Exception as ex:
            failed.append({"task_id": task_id, "error": str(ex)})

    return {
        "updated_count": len(updated),
        "failed_count": len(failed),
        "status": status,
        "updated": updated,
        "failed": failed,
    }


@tool
def bulk_delete_tasks(
    due_before: str = None,
    due_after: str = None,
    q: str = None,
    maxResults: int = 500,
):
    """Permanently delete all matching tasks in one call.
    Use for 'delete all my tasks today', 'remove all tasks for next Monday'."""
    try:
        maxResults = int(maxResults)
    except Exception:
        maxResults = 500
    maxResults = max(1, min(maxResults, 500))

    tasks = calendar_service.list_tasks(
        due_before=due_before,
        due_after=due_after,
        q=q,
        maxResults=maxResults,
    )

    deleted = []
    failed = []
    for t in tasks:
        task_id = t.get("task_id")
        if not task_id:
            continue
        try:
            res = calendar_service.delete_task(task_id)
            if _write_succeeded(res):
                deleted.append({"task_id": task_id, "title": t.get("title")})
            else:
                failed.append({"task_id": task_id, "error": "not_found"})
        except Exception as ex:
            failed.append({"task_id": task_id, "error": str(ex)})

    return {
        "deleted_count": len(deleted),
        "failed_count": len(failed),
        "deleted": deleted,
        "failed": failed,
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
def check_time_conflicts(
    due_date: str,
    duration_minutes: int = 60,
):
    """Check whether existing pending or in-progress tasks clash with a proposed
    time slot.  Call this BEFORE create_task / create_tasks_batch whenever the
    user specifies an explicit time (e.g. 'at 2 PM', 'at 14:30').

    due_date        – the proposed datetime string, e.g. '2026-05-17T14:30:00'.
                      Date-only strings (no time component) return no conflicts.
    duration_minutes – assumed duration of BOTH the new and existing tasks in
                      minutes (default 60).  Two tasks overlap when their start
                      times differ by less than duration_minutes.

    Returns a list of conflicting task objects (may be empty).
    """
    # Date-only values have no precise time → no conflict possible.
    if len(due_date) < 16:
        return []

    task_date = due_date[:10]       # "YYYY-MM-DD"
    time_part = due_date[11:16]     # "HH:MM"
    try:
        h, m = int(time_part[:2]), int(time_part[3:5])
        proposed_minutes = h * 60 + m
    except Exception:
        return []

    try:
        duration_minutes = int(duration_minutes)
    except Exception:
        duration_minutes = 60
    duration_minutes = max(15, min(duration_minutes, 480))  # 15 min – 8 hours

    return calendar_service.check_time_conflicts(task_date, proposed_minutes, duration_minutes)


def _task_minutes(due_date: str) -> int | None:
    """Return start time in minutes-from-midnight for a due_date with a time component.
    Returns None for date-only values or unparseable strings."""
    if not due_date or len(due_date) < 16:
        return None
    time_part = due_date[11:16]
    try:
        return int(time_part[:2]) * 60 + int(time_part[3:5])
    except Exception:
        return None


def _task_end_minutes(due_date: str, end_time: str | None) -> int | None:
    """Return end time in minutes-from-midnight.
    Uses explicit end_time (HH:MM) if provided, otherwise start + 30 min."""
    if end_time and len(end_time) >= 5:
        try:
            return int(end_time[:2]) * 60 + int(end_time[3:5])
        except Exception:
            pass
    start = _task_minutes(due_date)
    if start is not None:
        return start + 30
    return None


def _tasks_overlap(t1: dict, t2: dict) -> bool:
    """Return True if two task dicts have overlapping time windows on the same date."""
    d1 = (t1.get("due_date") or "")[:10]
    d2 = (t2.get("due_date") or "")[:10]
    if not d1 or not d2 or d1 != d2:
        return False
    s1 = _task_minutes(t1.get("due_date") or "")
    s2 = _task_minutes(t2.get("due_date") or "")
    if s1 is None or s2 is None:
        return False
    e1 = _task_end_minutes(t1.get("due_date") or "", t1.get("end_time"))
    e2 = _task_end_minutes(t2.get("due_date") or "", t2.get("end_time"))
    if e1 is None or e2 is None:
        return False
    # Overlap when intervals [s1, e1) and [s2, e2) intersect
    return s1 < e2 and s2 < e1


@tool
def create_tasks_batch(tasks: list):
    """Create multiple tasks in one call. tasks is a list of dicts, each with:
    title (required), due_date (optional), end_time (optional, HH:MM — always supply
    when due_date has a time; default 30 min after start if omitted),
    location (optional — extract from user message if a place is mentioned),
    description (optional), priority (optional, default 'medium'),
    assigned_to (optional), category (optional).

    IMPORTANT: If any two tasks in the batch have overlapping time windows on the
    same date, this function returns a 'conflicts' list WITHOUT creating any tasks.
    The caller must report the conflict to the user and ask how to proceed."""
    # Normalise each task entry
    normalised = []
    for t in tasks:
        if isinstance(t, str):
            t = {"title": t}
        normalised.append({
            "title":       (t.get("title") or "").strip(),
            "due_date":    t.get("due_date") or "",
            "end_time":    t.get("end_time") or "",
            "priority":    t.get("priority") or "medium",
            "description": t.get("description") or "",
            "location":    t.get("location") or "",
        })

    # ── Intra-batch conflict detection ────────────────────────────────────────
    conflicts = []
    for i in range(len(normalised)):
        for j in range(i + 1, len(normalised)):
            if _tasks_overlap(normalised[i], normalised[j]):
                def _fmt(t):
                    s = _task_minutes(t["due_date"] or "")
                    e = _task_end_minutes(t["due_date"] or "", t["end_time"] or None)
                    def _min_to_hhmm(m):
                        return f"{m // 60:02d}:{m % 60:02d}" if m is not None else "?"
                    return {
                        "title": t["title"],
                        "start": _min_to_hhmm(s),
                        "end":   _min_to_hhmm(e),
                        "date":  (t["due_date"] or "")[:10],
                    }
                conflicts.append({
                    "task_a": _fmt(normalised[i]),
                    "task_b": _fmt(normalised[j]),
                })
    if conflicts:
        return {
            "status":    "conflict_detected",
            "conflicts": conflicts,
            "message":   (
                "Time conflict detected between tasks in this batch. "
                "No tasks were created. Please inform the user of the specific "
                "clashing tasks and ask how they would like to resolve it "
                "(reschedule one, keep both anyway, etc.)."
            ),
        }

    # ── Create all tasks ──────────────────────────────────────────────────────
    results = []
    for t in normalised:
        body = {
            "title":  t["title"],
            "status": "pending",
            "priority": t["priority"],
        }
        if t["due_date"]:
            body["due_date"] = t["due_date"]
        if t["end_time"]:
            body["end_time"] = t["end_time"]
        if t["location"]:
            body["location"] = t["location"]
        if t["description"]:
            body["description"] = t["description"]
        created = calendar_service.create_task(body)
        # If the DB layer rejected this task as a duplicate, record it separately
        # so the LLM can report which tasks were skipped without silently failing.
        if isinstance(created, dict) and created.get("status") == "duplicate_exists":
            results.append({
                "status":    "duplicate_exists",
                "title":     t["title"],
                "task_date": (t["due_date"] or "")[:10],
                "message":   created.get("message", ""),
            })
        else:
            results.append({
                "task_id":  created.get("task_id"),
                "title":    t["title"],
                "status":   "pending",
                "priority": t["priority"],
                "due_date": t["due_date"],
                "end_time": created.get("end_time"),
                "location": created.get("location"),
            })
    created_count = sum(1 for r in results if r.get("status") != "duplicate_exists")
    skipped = [r for r in results if r.get("status") == "duplicate_exists"]
    return {"created": results, "count": created_count, "skipped_duplicates": skipped}


# ─── Tool registry ────────────────────────────────────────────────────────────
tools = {
    "create_task": create_task,
    "create_tasks_batch": create_tasks_batch,
    "list_tasks": list_tasks,
    "update_task": update_task,
    "complete_task": complete_task,
    "delete_task": delete_task,
    "bulk_delete_tasks": bulk_delete_tasks,
    "bulk_complete_tasks": bulk_complete_tasks,
    "bulk_update_status": bulk_update_status,
    "get_current_time": get_current_time,
    "check_time_conflicts": check_time_conflicts,
}

# Deletion tools always require human-in-the-loop confirmation.
WRITE_TOOLS = {"delete_task", "bulk_delete_tasks"}


def _requires_confirmation(tool_name: str, args: dict | None = None) -> bool:
    """Return True when a tool call must require explicit user confirmation.

    Rules:
    - Always confirm permanent deletes.
    - Confirm cancellation status changes (single or bulk) because they are
      destructive from a user perspective.
    """
    if tool_name in WRITE_TOOLS:
        return True
    a = args or {}
    status = str(a.get("status") or "").strip().lower()
    if tool_name in {"update_task", "bulk_update_status"} and status == "cancelled":
        return True
    return False

# Holds a pending write-tool call while waiting for user confirmation.
# { "tool": str, "args": dict, "id": str, "_ts": float }  — cleared once resolved.
_pending_confirmation: dict = {}

# Set to True only AFTER the agent has sent its confirmation question to the user.
# The affirmative/negative check in run_agent is gated on this flag so that a
# confirming word in the user's FIRST message never accidentally fires HitL.
_awaiting_confirmation: bool = False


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


def llm_node(state: AgentState):
    print("  [Agent] AI is thinking...")
    chat = format_messages(state["messages"])
    response = llm.invoke(chat)
    return {"messages": [AIMessage(content=response.content.strip())]}


def tool_node(state: AgentState):
    global _pending_confirmation
    print("  [Agent] Executing tool...")
    msg = state["messages"][-1].content
    parsed = None
    try:
        parsed = _extract_tool_json(msg)
        if parsed is None:
            return {}
        if "id" not in parsed:
            parsed["id"] = parsed.get("tool") or f"tool-{uuid.uuid4()}"
        if parsed.get("tool") in tools:
            args = parsed.get("args") or {}
            tool_name = parsed["tool"]

            # ── Human-in-the-loop: intercept write tools before execution ──────
            if _requires_confirmation(tool_name, args):
                _pending_confirmation = {
                    "tool": tool_name,
                    "args": args,
                    "id": parsed["id"],
                    "_ts": datetime.datetime.utcnow().timestamp(),
                }
                waiting_msg = json.dumps({
                    "status": "awaiting_user_confirmation",
                    "action": tool_name,
                    "details": args,
                })
                print(f"  [HitL] Awaiting confirmation for: {tool_name}")
                return {"messages": [ToolMessage(content=waiting_msg, tool_call_id=parsed["id"])]}
            # ──────────────────────────────────────────────────────────────────

            try:
                result = tools[tool_name].invoke(**(args or {}))
            except TypeError:
                result = tools[tool_name].invoke(args)

            if isinstance(result, (dict, list)):
                try:
                    serialized = json.dumps(result, ensure_ascii=False)
                except Exception:
                    serialized = str(result)
            else:
                serialized = str(result)

            return {"messages": [ToolMessage(content=serialized, tool_call_id=parsed["id"])]}

        # Unknown tool name. Answering with a tool *result* rather than falling
        # through to an empty update is what lets service.py see that nothing
        # ran and refuse the model's success narration (BUG-T02).
        print(f"  [Tool error] Unknown tool: {parsed.get('tool')!r}")
        unknown = json.dumps(
            {"status": "error", "error": f"Unknown tool: {parsed.get('tool')}"},
            ensure_ascii=False,
        )
        return {"messages": [ToolMessage(content=unknown, tool_call_id=parsed["id"])]}
    except Exception as e:
        print(f"  [Tool error] {e}")
        # Report the failure as a tool result, not as an assistant message. As
        # an AIMessage it bypassed the write-outcome check in service.py, so a
        # delete that raised still came back to the user as a confirmed delete.
        err_id = parsed.get("id") if isinstance(parsed, dict) else None
        payload = json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)
        return {"messages": [ToolMessage(content=payload, tool_call_id=err_id or f"tool-{uuid.uuid4()}")]}


def router(state: AgentState):
    msg = state["messages"][-1].content
    if _extract_tool_json(msg) is not None:
        return "tool"
    return END


def after_tool_router(state: AgentState):
    """After a tool runs, check whether it was an HitL intercept.

    If the tool returned an ``awaiting_user_confirmation`` sentinel the graph
    should stop immediately — the LLM must *not* be called again, because the
    confusing ToolMessage content causes it to assume the action was already
    executed and generate a hallucinated success reply (or enter a repetition
    loop).  service.py detects the ``hitl_triggered`` flag and replaces the
    response with a deterministic confirmation prompt.
    """
    last = state["messages"][-1]
    if isinstance(last, ToolMessage):
        try:
            tc = json.loads(last.content)
            if isinstance(tc, dict) and tc.get("status") == "awaiting_user_confirmation":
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
graph.add_conditional_edges("tool", after_tool_router, {"llm": "llm", END: END})
app = graph.compile()
