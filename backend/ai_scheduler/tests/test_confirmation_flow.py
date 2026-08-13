from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("COHERE_API_KEY", "test-key")

_BACKEND = Path(__file__).resolve().parents[2]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from ai_scheduler import service  # noqa: E402


def test_classify_confirmation_intent_prefers_confirm_for_mixed_cancel_phrase():
    intent = service._classify_confirmation_intent(
        "ok now cancel it",
        {"tool": "delete_event", "args": {"event_id": "evt-1"}},
    )
    assert intent == "confirm"


def test_classify_confirmation_intent_explicit_no_wins():
    intent = service._classify_confirmation_intent(
        "no, cancel my request",
        {"tool": "delete_event", "args": {"event_id": "evt-1"}},
    )
    assert intent == "deny"


def test_classify_confirmation_intent_defaults_to_confirm_when_llm_fails(monkeypatch):
    class _FailingLLM:
        def invoke(self, _messages):
            raise RuntimeError("network")

    monkeypatch.setattr(service, "llm", _FailingLLM(), raising=True)

    intent = service._classify_confirmation_intent(
        "please continue",
        {"tool": "delete_event", "args": {"event_id": "evt-1"}},
    )
    assert intent == "confirm"


def test_pre_execution_statement_guard_detects_action_announcement():
    assert service._is_pre_execution_statement("I'll look up the event and cancel it for you.") is True


def test_finalize_confirmed_delete_reply_uses_title_not_id():
    reply = service._finalize_confirmed_delete_reply(
        "delete_event",
        "🗑️ Event AQMkADAwATNiZmYAZS1hZWI5 deleted.",
        "yes please",
        event_title="QA team meeting: E2E tests",
    )
    assert "QA team meeting: E2E tests" in reply
    assert "AQMkADAwATNiZmYAZS1hZWI5" not in reply
    assert "deleted" in reply.lower()


def test_finalize_confirmed_delete_reply_fallback_when_no_title():
    reply = service._finalize_confirmed_delete_reply(
        "delete_event",
        "🗑️ Event AQMkADAwATNiZmYAZS1hZWI5 deleted.",
        "yes please",
    )
    assert "AQMkADAwATNiZmYAZS1hZWI5" not in reply
    assert "deleted" in reply.lower()


def test_delete_confirmation_uses_fetched_event_metadata_deterministically():
    text = service._generate_confirmation_text(
        "delete_event",
        {
            "event_id": "evt-1",
            "_event_title": "QA team meeting: E2E tests",
            "_event_start": "June 11, 2026 at 14:00",
        },
        user_input="ok, now cancel it",
    )
    assert "QA team meeting: E2E tests" in text
    assert "June 11, 2026 at 14:00" in text
    assert "tomorrow" not in text.lower()


def test_sanitize_tool_args_removes_internal_metadata_keys():
    sanitized = service._sanitize_tool_args(
        {
            "event_id": "evt-1",
            "_event_title": "QA team meeting: E2E tests",
            "_event_start": "June 11, 2026 at 14:00",
        }
    )
    assert sanitized == {"event_id": "evt-1"}
