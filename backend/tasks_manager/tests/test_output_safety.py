from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("COHERE_API_KEY", "test-key")

_BACKEND = Path(__file__).resolve().parents[2]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from tasks_manager import service  # noqa: E402


def test_internal_payload_detects_malformed_tool_object_like_text():
    leaked = "{'tool': 'list_tasks', 'args': {'q': 'report'}"
    assert service._looks_like_malformed_tool_artifact(leaked) is True
    assert service._is_internal_payload(leaked) is True


def test_internal_payload_detects_mixed_prose_with_tool_keys():
    leaked = "I will proceed now. {tool: update_task, args: {task_id: 'x', status: 'completed'}}"
    assert service._looks_like_malformed_tool_artifact(leaked) is True
    assert service._is_internal_payload(leaked) is True


def test_safe_user_text_rejects_prompt_dump_and_garbage():
    prompt_dump = "# System Preamble\nYou are in contextual safety mode."
    garbage = "No valid response generated. Try updating messages."
    assert service._is_safe_user_text(prompt_dump) is False
    assert service._is_safe_user_text(garbage) is False


def test_safe_user_reply_returns_fallback_for_tool_artifact():
    leaked = "```json\n{\n  \"tool\": \"delete_task\",\n  \"args\": {\"task_id\": \"123\"}\n}\n```"
    reply = service._safe_user_reply(leaked, "delete my task")
    # The leaked payload must not reach the user, and neither must a
    # description of our internal formats (BUG-T12).
    assert "delete_task" not in reply
    assert "Please try again" in reply


def test_safe_user_reply_keeps_clean_conversational_text():
    text = "Done. I updated the task status to completed."
    reply = service._safe_user_reply(text, "mark it done")
    assert reply == text


def test_safe_user_reply_uses_arabic_fallback_for_arabic_input():
    leaked = "{tool: list_tasks, args: {}}"
    reply = service._safe_user_reply(leaked, "احذف المهمة")
    assert "list_tasks" not in reply
    assert "المحاولة مرة أخرى" in reply
