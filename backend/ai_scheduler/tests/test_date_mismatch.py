"""Regression tests for the scheduler's explicit date/weekday mismatch guard.

These tests simulate the exact failure mode from the chat transcript:
  - "June 9th, Thursday" should be rejected because June 9, 2026 is Tuesday.
  - The guard should trigger before the LLM graph runs.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("COHERE_API_KEY", "test-key")

_BACKEND = Path(__file__).resolve().parents[2]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from ai_scheduler import service  # noqa: E402
from ai_scheduler.router import _english_weekday_date_mismatch_reply  # noqa: E402


class FakeConn:
    """Minimal stand-in for the Oracle connection object."""


async def _fake_fetchone(*_args, **_kwargs):
    return None


async def _fake_execute(*_args, **_kwargs):
    return 1


def test_weekday_date_mismatch_helper_flags_explicit_conflict():
    reply = _english_weekday_date_mismatch_reply("can you book it june 9th, thursday?")
    assert reply is not None
    assert "June 09, 2026 is a Tuesday" in reply
    assert "Thursday" in reply


def test_weekday_date_mismatch_helper_allows_matching_date_and_weekday():
    reply = _english_weekday_date_mismatch_reply("can you book it june 9th, tuesday?")
    assert reply is None


def test_run_agent_rejects_mismatch_before_graph(monkeypatch):
    calls = {"invoke": 0}

    def _fail_invoke(*_args, **_kwargs):
        calls["invoke"] += 1
        raise AssertionError("app.invoke should not run for a date/weekday mismatch")

    monkeypatch.setattr(service, "fetchone", _fake_fetchone, raising=True)
    monkeypatch.setattr(service, "execute", _fake_execute, raising=True)
    monkeypatch.setattr(service.app, "invoke", _fail_invoke, raising=True)
    service._router._pending_confirmations.clear()
    service._router._awaiting_confirmations.clear()

    reply, mutated = asyncio.run(
        service.run_agent(
            FakeConn(),
            "user-1",
            "chat-1",
            "can you book it june 9th, thursday?",
        )
    )

    assert mutated is False
    assert "June 09, 2026 is a Tuesday" in reply
    assert calls["invoke"] == 0
