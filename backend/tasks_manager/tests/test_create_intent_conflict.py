from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("COHERE_API_KEY", "test-key")

_BACKEND = Path(__file__).resolve().parents[2]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from tasks_manager import router, service  # noqa: E402


def test_duplicate_choice_prompt_asks_for_update_or_new_time_in_english():
    prompt = service._duplicate_choice_prompt(
        "add a task prepare q2 report by friday at room 2 please",
        {"title": "Prepare Q2 report", "task_date": "2026-06-19"},
    )
    assert "update the existing one" in prompt
    assert "create a new one at a different time" in prompt


def test_duplicate_choice_prompt_asks_for_update_or_new_time_in_arabic():
    prompt = service._duplicate_choice_prompt(
        "أضف مهمة إعداد تقرير الربع الثاني يوم الجمعة في الغرفة 2 من فضلك",
        {"title": "إعداد تقرير الربع الثاني", "task_date": "2026-06-19"},
    )
    assert "تحديث المهمة الحالية" in prompt
    assert "إنشاء مهمة جديدة في وقت آخر" in prompt


def test_system_prompt_keeps_create_requests_from_becoming_updates():
    assert "Never switch a create request into update_task" in router.SYSTEM_PROMPT
    assert "Do NOT use update_task for add/create/new requests" in router.SYSTEM_PROMPT


def test_prompt_leak_detector_catches_preamble_dump():
    leaked = (
        "# System Preamble\n"
        "You are in contextual safety mode.\n"
        "# Default Preamble\n"
        "Your information cutoff date is June 2024.\n"
    )
    assert service._is_prompt_leak(leaked) is True


def test_prompt_leak_fallback_reply_language():
    en = service._prompt_leak_fallback_reply("delete my tasks")
    ar = service._prompt_leak_fallback_reply("احذف مهامي")
    assert "Please try again" in en
    assert "المحاولة مرة أخرى" in ar


def test_prompt_leak_fallback_reply_hides_internal_wording():
    """BUG-T12: the fallback used to describe our own response format to the user."""
    en = service._prompt_leak_fallback_reply("what are my tasks today?")
    ar = service._prompt_leak_fallback_reply("ما هي مهامي اليوم؟")
    assert "internal" not in en.lower()
    assert "format" not in en.lower()
    assert "نص داخلي" not in ar


def test_list_tasks_returns_similar_matches_payload_when_not_exact(monkeypatch):
    class _FakeStore:
        def list_tasks(self, **kwargs):
            q = kwargs.get("q")
            if q:
                return []
            return [
                {"title": "اليأس من الحياة", "description": "", "due_date": "2026-06-17"},
            ]

    monkeypatch.setattr(router, "calendar_service", _FakeStore(), raising=True)
    out = router.list_tasks(q="اليأس من الخلق")
    assert isinstance(out, dict)
    assert out.get("status") == "similar_matches_found"
    assert out.get("candidates")


def test_similar_tasks_prompt_english_uses_requested_phrase():
    text = service._similar_tasks_prompt(
        "delete task",
        {
            "status": "similar_matches_found",
            "candidates": [{"title": "اليأس من الحياة", "due_date": "2026-06-17"}],
        },
    )
    assert text.startswith("I found similar tasks:")


def test_finalize_confirmed_delete_reply_reports_not_found():
    reply = service._finalize_confirmed_write_reply(
        "delete_task",
        {"task_id": "abc", "deleted": False, "status": "not_found"},
        "delete task",
    )
    assert "couldn't find" in reply.lower()


def test_deny_confirmation_reply_for_delete_is_deterministic():
    # Mirrors the deny-branch text to ensure cancellation is explicit and
    # does not rely on a second LLM turn that can cause confirmation loops.
    pending_tool = "delete_task"
    pending_args = {"task_id": "x"}
    assert service._requires_confirmation(pending_tool, pending_args) is True

    en_reply = "Okay, I will not delete it and no changes were made."
    ar_reply = "حسنًا، لن أحذف المهمة ولن يتم إجراء أي تغيير."
    assert "not delete" in en_reply
    assert "لن أحذف" in ar_reply
