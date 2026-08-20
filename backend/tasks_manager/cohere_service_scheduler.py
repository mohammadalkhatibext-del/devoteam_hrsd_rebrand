"""cohere_service_scheduler.py
─────────────────────────────
External service adapters:
  • CohereLLM       — wraps the Cohere SDK chat API
  • DBTaskStore     — Oracle-backed task store (reads/writes the tasks table)
  • calendar_service, llm — singleton instances imported by router.py
"""

import contextvars
import json
import os
import datetime
import re
import uuid
from types import SimpleNamespace
from typing import Optional

import cohere
import oracledb


# ─── Description normalisation ───────────────────────────────────────────────
# The frontend's TaskPage block-editor serialises descriptions as
#   [{"id":"b...","type":"paragraph","content":"...","checked":false}]
# When that JSON-as-string flows back through the agent's list_tasks tool,
# Cohere happily quotes it verbatim and the user sees the raw structure
# in chat. Convert to plain text whenever a task crosses the API boundary.
_BLOCK_PREFIXES = {
    "h1": "", "h2": "", "h3": "",
    "bullet": "• ",
    "todo": "☐ ",
    "paragraph": "",
}


def _looks_like_block_json(raw: str) -> bool:
    if not isinstance(raw, str):
        return False
    stripped = raw.lstrip()
    return stripped.startswith("[") and '"type"' in stripped


def _strip_html(raw: str) -> str:
    return re.sub(r"<[^>]+>", "", raw or "").strip()


def description_to_text(raw) -> str:
    """Convert a stored task description to plain text.

    Accepts the block-editor JSON shape, raw HTML, or plain text. Empty
    inputs produce ``""``. See src/utils/taskDescription.js for the
    frontend mirror of this logic — keep them in sync.
    """
    if not isinstance(raw, str) or not raw.strip():
        return ""
    if _looks_like_block_json(raw):
        try:
            blocks = json.loads(raw)
            if isinstance(blocks, list):
                lines: list[str] = []
                for b in blocks:
                    if not isinstance(b, dict):
                        continue
                    btype = b.get("type") or "paragraph"
                    prefix = "☑ " if btype == "todo" and b.get("checked") else _BLOCK_PREFIXES.get(btype, "")
                    content = (b.get("content") or "").strip()
                    if content or prefix:
                        lines.append(f"{prefix}{content}".rstrip())
                return "\n".join(line for line in lines if line.strip())
        except json.JSONDecodeError:
            pass
    if "<" in raw and ">" in raw:
        return _strip_html(raw)
    return raw


# ─── Timezone ────────────────────────────────────────────────────────────────
RIYADH_TZ = "Asia/Riyadh"
RIYADH_TZINFO = datetime.timezone(datetime.timedelta(hours=3))


# ─── CohereLLM ───────────────────────────────────────────────────────────────
class CohereLLM:
    """Adapter wrapping Cohere's chat API to match the invoke(messages) interface."""

    def __init__(self, model: str = "command-a-03-2025", api_key: Optional[str] = None):
        self.model = model
        self.api_key = api_key or os.getenv("COHERE_API_KEY", "")
        if not self.api_key:
            raise RuntimeError("COHERE_API_KEY not set.")
        self._client = cohere.ClientV2(api_key=self.api_key)

    def invoke(self, messages: list):
        """Send messages (OpenAI-style role/content dicts) to Cohere and return object with .content.

        Retries up to 2 additional times with exponential back-off on any transient
        error (network blip, temporary 5xx). A 429 rate-limit is re-raised immediately
        so the caller's _friendly_error() can surface a readable message to the user.
        """
        import time
        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                response = self._client.chat(
                    model=self.model,
                    messages=messages,
                    max_tokens=2048,  # Hard cap — prevents runaway repetition loops
                )
                text = response.message.content[0].text
                return SimpleNamespace(content=str(text))
            except Exception as exc:
                raw = str(exc)
                # Do not retry rate-limit errors — surface them immediately.
                if '429' in raw or 'Trial key' in raw or 'rate limit' in raw.lower():
                    raise
                last_exc = exc
                if attempt < 2:
                    wait = 1.5 ** attempt  # 1 s, then 1.5 s
                    print(f"  [CohereLLM] Transient error (attempt {attempt + 1}/3), retrying in {wait:.1f}s: {exc}")
                    time.sleep(wait)
        raise last_exc  # type: ignore[misc]



# ─── Context variable — set by run_agent before invoking the graph ────────────
# The @tool functions in router.py are synchronous, so they can't receive the
# async Oracle connection directly. Instead, run_agent sets this context var
# before calling app.invoke(), and DBTaskStore reads it to know which user's
# tasks to operate on.
_current_user_id: contextvars.ContextVar[str] = contextvars.ContextVar(
    "current_user_id", default=""
)

# ─── Lazy-initialized synchronous Oracle connection pool ─────────────────────
# Separate from the async pool in db/pool.py — tool functions are sync so they
# need a sync connection. Uses the same credentials / wallet from .env.
_sync_pool: Optional[oracledb.ConnectionPool] = None


def _get_sync_pool() -> oracledb.ConnectionPool:
    global _sync_pool
    if _sync_pool is None:
        oracledb.defaults.fetch_lobs = False
        wallet_dir = os.environ.get("ORACLE_WALLET_DIR") or None
        _sync_pool = oracledb.create_pool(
            user=os.environ.get("ORACLE_USER", ""),
            password=os.environ.get("ORACLE_PASSWORD", ""),
            dsn=os.environ.get("ORACLE_DSN", ""),
            config_dir=wallet_dir,
            wallet_location=wallet_dir,
            wallet_password=os.environ.get("ORACLE_WALLET_PASSWORD") or None,
            min=1,
            max=5,
            increment=1,
        )
        print("[tasks_manager] Synchronous Oracle pool created for agent tools.")
    return _sync_pool


# ─── Oracle-backed Task Store ─────────────────────────────────────────────────
class DBTaskStore:
    """Reads and writes to the Oracle `tasks` table.

    The agent's status vocabulary (pending/in_progress/completed/cancelled)
    is mapped to the DB schema (todo/inprogress/done) on every read and write.
    The agent's 'urgent' priority is stored as 'high' (the DB maximum).
    """

    # agent status → Oracle DB status
    _TO_DB_STATUS: dict = {
        "pending":     "todo",
        "in_progress": "inprogress",
        "completed":   "done",
        "cancelled":   "todo",   # no cancelled state in DB
    }
    # Oracle DB status → agent status
    _FROM_DB_STATUS: dict = {
        "todo":       "pending",
        "inprogress": "in_progress",
        "done":       "completed",
    }

    def _user_id(self) -> str:
        uid = _current_user_id.get()
        if not uid:
            raise RuntimeError(
                "DBTaskStore: no user_id in context — "
                "run_agent must set _current_user_id before invoking the graph."
            )
        return uid

    @staticmethod
    def _row_to_task(row: dict) -> dict:
        task_date  = row.get("task_date")  or ""
        start_time = row.get("start_time") or ""
        if start_time:
            due_date = f"{task_date}T{start_time}:00"
        elif task_date:
            # No specific time set — return date-only so the LLM does not
            # invent or display a fake deadline time (e.g. "11:59 PM").
            due_date = task_date
        else:
            due_date = None

        db_status    = (row.get("status")   or "todo").lower()
        agent_status = DBTaskStore._FROM_DB_STATUS.get(db_status, "pending")
        db_priority  = (row.get("priority") or "medium").lower()

        raw_desc = description_to_text(row.get("description"))
        # Truncate long descriptions so that large task lists don't overflow
        # the LLM context window and cause degenerate model behaviour.
        description = raw_desc[:300] + "…" if len(raw_desc) > 300 else raw_desc

        return {
            "task_id":     row["task_id"],
            "title":       row.get("title") or "",
            "description": description,
            "status":      agent_status,
            "priority":    db_priority,
            "due_date":    due_date,
            "location":    row.get("location") or "",
        }

    def list_tasks(
        self,
        due_before: str = None,
        due_after:  str = None,
        status:     str = None,
        priority:   str = None,
        q:          str = None,
        maxResults: int = 100,
    ) -> list:
        user_id = self._user_id()
        pool = _get_sync_pool()

        conditions = ["user_id = :user_id", "is_deleted = 0"]
        params: dict = {"user_id": user_id}

        if status:
            db_status = self._TO_DB_STATUS.get(status, status)
            conditions.append("status = :status")
            params["status"] = db_status

        if priority:
            db_priority = "high" if priority == "urgent" else priority
            conditions.append("priority = :priority")
            params["priority"] = db_priority

        if q:
            conditions.append(
                "(LOWER(title) LIKE :q OR LOWER(description) LIKE :q)"
            )
            params["q"] = f"%{q.lower()}%"

        if due_after:
            conditions.append("task_date >= :due_after")
            params["due_after"] = due_after[:10]

        if due_before:
            conditions.append("task_date <= :due_before")
            params["due_before"] = due_before[:10]

        where = " AND ".join(conditions)
        sql = (
            f"SELECT task_id, title, description, task_date, start_time, "
            f"location, priority, status "
            f"FROM tasks "
            f"WHERE {where} "
            f"ORDER BY task_date ASC NULLS LAST, start_time ASC NULLS LAST "
            f"FETCH FIRST :maxResults ROWS ONLY"
        )
        params["maxResults"] = int(maxResults)

        with pool.acquire() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                cols = [d[0].lower() for d in cur.description]
                rows = [dict(zip(cols, row)) for row in cur.fetchall()]

        return [self._row_to_task(r) for r in rows]

    def create_task(self, body: dict) -> dict:
        user_id = self._user_id()
        pool    = _get_sync_pool()

        task_id     = str(uuid.uuid4())
        title       = (body.get("title") or "").strip()
        description = (body.get("description") or "").strip()
        priority    = body.get("priority") or "medium"
        if priority == "urgent":
            priority = "high"

        raw_due    = body.get("due_date") or ""
        task_date  = raw_due[:10] if raw_due else datetime.date.today().isoformat()
        start_time = raw_due[11:16] if len(raw_due) > 10 else None
        allow_duplicate = bool(body.get("allow_duplicate", False))

        # end_time: use explicit value from body, else compute start + 30 min as default
        raw_end = body.get("end_time") or ""
        if raw_end and len(raw_end) >= 5:
            # Accept full datetime strings (HH:MM is the first 5 chars after 'T') or plain HH:MM
            end_time = raw_end[11:16] if len(raw_end) > 10 else raw_end[:5]
        elif start_time:
            try:
                sh, sm = int(start_time[:2]), int(start_time[3:5])
                total = sh * 60 + sm + 30
                end_time = f"{total // 60 % 24:02d}:{total % 60:02d}"
            except Exception:
                end_time = None
        else:
            end_time = None

        location = (body.get("location") or "").strip()
        db_status = self._TO_DB_STATUS.get(body.get("status") or "pending", "todo")

        # ── Same-title + same-date duplicate guard ────────────────────────────
        # Enforced at the DB layer so it fires regardless of whether the LLM
        # remembered to call list_tasks first. Comparison is case-insensitive
        # and only considers active (non-deleted) tasks.
        if not allow_duplicate:
            with pool.acquire() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT task_id FROM tasks "
                        "WHERE user_id = :user_id "
                        "  AND is_deleted = 0 "
                        "  AND task_date = :task_date "
                        "  AND LOWER(title) = LOWER(:title) "
                        "FETCH FIRST 1 ROWS ONLY",
                        {"user_id": user_id, "task_date": task_date, "title": title},
                    )
                    existing_row = cur.fetchone()
                if existing_row:
                    return {
                        "status": "duplicate_exists",
                        "message": (
                            f"A task titled \"{title}\" already exists on {task_date}. "
                            "No new task was created. "
                            "Inform the user and ask if they want to create another one anyway or rename it."
                        ),
                        "existing_task_id": existing_row[0],
                        "title": title,
                        "task_date": task_date,
                    }

        with pool.acquire() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO tasks "
                    "  (task_id, user_id, title, description, task_date, "
                    "   start_time, end_time, location, priority, status) "
                    "VALUES "
                    "  (:task_id, :user_id, :title, :description, :task_date, "
                    "   :start_time, :end_time, :location, :priority, :status)",
                    {
                        "task_id":     task_id,
                        "user_id":     user_id,
                        "title":       title,
                        "description": description,
                        "task_date":   task_date,
                        "start_time":  start_time,
                        "end_time":    end_time,
                        "location":    location or None,
                        "priority":    priority,
                        "status":      db_status,
                    },
                )
            conn.commit()

        return {
            "task_id":  task_id,
            "title":    title,
            "status":   body.get("status", "pending"),
            "priority": priority,
            "due_date": raw_due or task_date,
            "end_time": end_time,
            "location": location,
        }

    def update_task(self, task_id: str, patch_body: dict) -> dict:
        user_id = self._user_id()
        pool    = _get_sync_pool()

        sets:   list = []
        params: dict = {"task_id": task_id, "user_id": user_id}

        if "title" in patch_body:
            sets.append("title = :title")
            params["title"] = patch_body["title"]
        if "description" in patch_body:
            sets.append("description = :description")
            params["description"] = patch_body["description"]
        if "status" in patch_body:
            sets.append("status = :status")
            params["status"] = self._TO_DB_STATUS.get(patch_body["status"], "todo")
        if "priority" in patch_body:
            p = patch_body["priority"]
            sets.append("priority = :priority")
            params["priority"] = "high" if p == "urgent" else p
        if "due_date" in patch_body:
            raw = patch_body["due_date"] or ""
            sets.append("task_date = :task_date")
            params["task_date"]  = raw[:10] if raw else None
            sets.append("start_time = :start_time")
            new_start = raw[11:16] if len(raw) > 10 else None
            params["start_time"] = new_start
            # Recompute end_time when due_date changes, unless explicitly overridden
            if "end_time" not in patch_body and new_start:
                try:
                    sh, sm = int(new_start[:2]), int(new_start[3:5])
                    total = sh * 60 + sm + 30
                    sets.append("end_time = :end_time")
                    params["end_time"] = f"{total // 60 % 24:02d}:{total % 60:02d}"
                except Exception:
                    pass
        if "end_time" in patch_body:
            raw_end = patch_body["end_time"] or ""
            sets.append("end_time = :end_time")
            params["end_time"] = raw_end[:5] if raw_end else None
        if "location" in patch_body:
            sets.append("location = :location")
            params["location"] = (patch_body["location"] or "").strip() or None

        if not sets:
            return {"task_id": task_id, "updated": False, "status": "no_changes"}

        sets.append("updated_at = SYSTIMESTAMP")
        set_clause = ", ".join(sets)

        with pool.acquire() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"UPDATE tasks SET {set_clause} "
                    f"WHERE task_id = :task_id AND user_id = :user_id AND is_deleted = 0",
                    params,
                )
                updated_count = int(cur.rowcount or 0)
            conn.commit()

        # A stale or wrong task_id matches no row. Returning the patch body
        # regardless made every miss look like a success, which the agent then
        # reported to the user as a completed edit — mirror delete_task and say
        # plainly that nothing was written.
        if updated_count == 0:
            return {"task_id": task_id, "updated": False, "status": "not_found"}

        return {"task_id": task_id, "updated": True, "updated_count": updated_count, **patch_body}

    def delete_task(self, task_id: str) -> dict:
        user_id = self._user_id()
        pool    = _get_sync_pool()

        with pool.acquire() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE tasks SET is_deleted = 1, updated_at = SYSTIMESTAMP "
                    "WHERE task_id = :task_id AND user_id = :user_id AND is_deleted = 0",
                    {"task_id": task_id, "user_id": user_id},
                )
                deleted_count = int(cur.rowcount or 0)
            conn.commit()

        if deleted_count == 0:
            return {"task_id": task_id, "deleted": False, "status": "not_found"}
        return {"task_id": task_id, "deleted": True, "deleted_count": deleted_count}

    def check_time_conflicts(
        self,
        task_date: str,
        proposed_minutes: int,
        duration_minutes: int = 60,
    ) -> list:
        """Return pending/in-progress tasks on task_date whose start_time
        falls within ±duration_minutes of proposed_minutes (minutes from midnight).

        Two tasks of equal duration D overlap when |start_A - start_B| < D.
        """
        user_id = self._user_id()
        pool    = _get_sync_pool()

        # Oracle: compute each row's start time in total minutes and compare.
        sql = """
            SELECT task_id, title, task_date, start_time, status, priority
            FROM tasks
            WHERE user_id    = :user_id
              AND is_deleted = 0
              AND status    IN ('todo', 'inprogress')
              AND task_date  = :task_date
              AND start_time IS NOT NULL
              AND ABS(
                    (TO_NUMBER(SUBSTR(start_time, 1, 2)) * 60
                     + TO_NUMBER(SUBSTR(start_time, 4, 2)))
                    - :proposed_minutes
                  ) < :duration_minutes
            ORDER BY start_time ASC
        """
        with pool.acquire() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, {
                    "user_id":          user_id,
                    "task_date":        task_date,
                    "proposed_minutes": proposed_minutes,
                    "duration_minutes": duration_minutes,
                })
                cols = [d[0].lower() for d in cur.description]
                rows = [dict(zip(cols, row)) for row in cur.fetchall()]

        result = []
        for row in rows:
            st = row.get("start_time") or ""
            result.append({
                "task_id":  row["task_id"],
                "title":    row.get("title") or "",
                "due_date": f"{row['task_date']}T{st}:00" if st else row["task_date"],
                "status":   self._FROM_DB_STATUS.get(
                                (row.get("status") or "todo").lower(), "pending"
                            ),
                "priority": row.get("priority") or "medium",
            })
        return result


# ─── Singleton instances (imported by router.py) ──────────────────────────────
calendar_service = DBTaskStore()
print("[tasks_manager] Running with DBTaskStore (Oracle-backed task store).")

class _LazyCohereLLM:
    """Defers CohereLLM construction (and its COHERE_API_KEY check) until the
    first attribute access. Importing this module no longer raises when the key
    is missing, so a missing/invalid key degrades only the Tasks Manager's AI
    features instead of crashing the entire FastAPI app at startup. The error
    then surfaces per-request, where the API layer turns it into a clean
    'service unavailable' message."""

    def __init__(self, **kwargs):
        self._kwargs = kwargs
        self._impl: Optional[CohereLLM] = None

    def _get(self) -> CohereLLM:
        if self._impl is None:
            self._impl = CohereLLM(**self._kwargs)
        return self._impl

    def __getattr__(self, name):
        # Only reached for attrs not set in __init__ (e.g. .invoke), so the
        # real client is built lazily on first use without recursion.
        return getattr(self._get(), name)


llm = _LazyCohereLLM(
    model=os.getenv("COHERE_SCHEDULER_MODEL", "command-a-03-2025"),
    api_key=os.getenv("COHERE_API_KEY", ""),
)

