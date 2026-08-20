"""Regression tests for BUG-T02 and BUG-T12.

BUG-T02 — the tasks chat agent reported success for deletions and
un-completions it never performed. Three things had to be true at once for that
to reach the user:

  1. DBTaskStore.update_task returned the patch body even when the UPDATE
     matched no row, so a miss looked identical to a write.
  2. _blocked_write_outcome only recognised duplicate/conflict outcomes, so a
     "not_found" result was not treated as a blocked write.
  3. _is_hallucinated_success did not list the un-complete verbs ("reset",
     "restored", ...), so the phrase guard did not fire either.

BUG-T12 — task listing degraded as a conversation grew, because every stored
tool result was replayed into the prompt as a user turn. ConversationMemory now
prunes all but the most recent few.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("COHERE_API_KEY", "test-key")

_BACKEND = Path(__file__).resolve().parents[2]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from tasks_manager import service  # noqa: E402
from tasks_manager import router  # noqa: E402


# ── The three replies observed in the bug report ─────────────────────────────

def test_hallucinated_success_detects_reported_delete_claim():
    assert service._is_hallucinated_success(
        "I have deleted the 'Call client' task as requested."
    ) is True


def test_hallucinated_success_detects_reported_bulk_reset_claim():
    assert service._is_hallucinated_success(
        "I have reset all completed tasks for today back to pending."
    ) is True


def test_hallucinated_success_detects_reported_single_reset_claim():
    assert service._is_hallucinated_success(
        "I have reset the 'Autosave check' task back to pending status."
    ) is True


def test_hallucinated_success_ignores_ordinary_prose():
    assert service._is_hallucinated_success("You have 3 tasks due today.") is False
    assert service._is_hallucinated_success("Which task did you mean?") is False


# ── Tool results that mean "nothing was written" ─────────────────────────────

def test_blocked_outcome_flags_delete_that_matched_no_row():
    payloads = [{"task_id": "abc", "deleted": False, "status": "not_found"}]
    assert service._blocked_write_outcome(payloads) == "write_missed"


def test_blocked_outcome_flags_update_that_matched_no_row():
    payloads = [{"task_id": "abc", "updated": False, "status": "not_found"}]
    assert service._blocked_write_outcome(payloads) == "write_missed"


def test_blocked_outcome_flags_bulk_update_that_touched_nothing():
    payloads = [{"updated_count": 0, "failed_count": 0, "status": "pending",
                 "updated": [], "failed": []}]
    assert service._blocked_write_outcome(payloads) == "write_missed"


def test_blocked_outcome_flags_tool_error():
    payloads = [{"status": "error", "error": "ORA-00001"}]
    assert service._blocked_write_outcome(payloads) == "write_failed"


def test_blocked_outcome_ignores_successful_write():
    payloads = [{"task_id": "abc", "updated": True, "updated_count": 1,
                 "status": "pending"}]
    assert service._blocked_write_outcome(payloads) is None


def test_blocked_outcome_ignores_read_only_results():
    # list_tasks returns a list; get_current_time returns a string.
    assert service._blocked_write_outcome([[{"task_id": "a"}], "12:00"]) is None


def test_blocked_outcome_ignores_successful_bulk_write():
    payloads = [{"deleted_count": 2, "failed_count": 0,
                 "deleted": [{"task_id": "a"}, {"task_id": "b"}], "failed": []}]
    assert service._blocked_write_outcome(payloads) is None


# ── The override only fires when nothing at all was written ──────────────────

def test_any_write_succeeded_true_for_created_task():
    payloads = [{"task_id": "abc", "title": "Draft report", "status": "pending"}]
    assert service._any_write_succeeded(payloads) is True


def test_any_write_succeeded_false_for_missed_write():
    payloads = [{"task_id": "abc", "deleted": False, "status": "not_found"}]
    assert service._any_write_succeeded(payloads) is False


def test_any_write_succeeded_true_for_partial_batch():
    payloads = [
        {"task_id": "a", "updated": True, "updated_count": 1},
        {"task_id": "b", "deleted": False, "status": "not_found"},
    ]
    assert service._any_write_succeeded(payloads) is True


# ── Deterministic replacement copy ───────────────────────────────────────────

def test_missed_write_reply_states_nothing_changed():
    reply = service._deterministic_blocked_write_reply(
        "delete the Call client task", "write_missed"
    )
    assert "No task was changed" in reply


def test_failed_write_reply_states_nothing_changed():
    reply = service._deterministic_blocked_write_reply(
        "delete the Call client task", "write_failed"
    )
    assert "no task was" in reply.lower()


def test_missed_write_reply_is_arabic_for_arabic_input():
    reply = service._deterministic_blocked_write_reply("احذف مهمة التقرير", "write_missed")
    assert "لم يتم تغيير أي مهمة" in reply


# ── Tool layer only counts confirmed writes ──────────────────────────────────

def test_write_succeeded_rejects_not_found():
    assert router._write_succeeded({"task_id": "a", "deleted": False,
                                    "status": "not_found"}) is False


def test_write_succeeded_rejects_error_payload():
    assert router._write_succeeded({"error": "boom"}) is False


def test_write_succeeded_accepts_real_update():
    assert router._write_succeeded({"task_id": "a", "updated": True,
                                    "status": "completed"}) is True


# ── BUG-T12: stale tool results must not accumulate in the replayed context ──

def _memory_with(types):
    mem = service.ConversationMemory()
    mem._messages = [{"type": t, "content": f"{t}-{i}"} for i, t in enumerate(types)]
    return mem


def test_prune_keeps_only_the_most_recent_tool_results():
    mem = _memory_with(["human", "tool", "ai", "human", "tool", "ai", "human", "tool", "ai"])
    mem.prune_tool_results(1)
    kept = [m for m in mem._messages if m["type"] == "tool"]
    assert [m["content"] for m in kept] == ["tool-7"]


def test_prune_never_touches_human_or_ai_turns():
    types = ["human", "tool", "ai", "human", "tool", "ai"]
    mem = _memory_with(types)
    mem.prune_tool_results(0)
    assert [m["type"] for m in mem._messages] == ["human", "ai", "human", "ai"]


def test_prune_is_a_noop_when_under_the_limit():
    mem = _memory_with(["human", "tool", "ai"])
    before = list(mem._messages)
    mem.prune_tool_results(4)
    assert mem._messages == before


def test_prune_preserves_relative_order():
    mem = _memory_with(["tool", "human", "tool", "ai", "tool"])
    mem.prune_tool_results(2)
    assert [m["content"] for m in mem._messages] == ["human-1", "tool-2", "ai-3", "tool-4"]
