"""
Chat title generation endpoint.

POST /chat-history/threads/{chat_id}/title

Given the first user message (sent in the request body), calls the
Cohere chat API with the same prompt used by ChatGPT / Claude / Gemini
and persists the resulting title into the chat_history.chat_title column
for every row belonging to that chat_id + user_id pair.

If the caller sends a message with length 0–500 chars, the Cohere call is
used for title generation. For very long messages (>500 chars), a rule-based
truncation fallback is applied server-side — matching the frontend logic so
callers always get a deterministic result even when they skip the client-
side shortcut.

The endpoint preserves the "title lock" behavior for already curated titles
(manual rename or previously generated title), but allows replacing bootstrap
seed titles that upstream services prefill from the first user message.
"""

from __future__ import annotations

import os
from typing import Any
import logging

import cohere
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from auth.dependencies import get_current_user
from db.pool import execute, get_db

router = APIRouter(prefix="/chat-history", tags=["Chat Title"])
logger = logging.getLogger(__name__)

# ── Cohere client ─────────────────────────────────────────────────────────────

def _cohere_client() -> cohere.AsyncClient:
    base_url: str | None = os.environ.get("COHERE_BASE_URL") or None
    return cohere.AsyncClient(
        api_key=os.environ["COHERE_API_KEY"],
        base_url=base_url,
    )


_TITLE_SYSTEM_PROMPT = (
    "You are a conversation title generator.\n"
    "Given the first message of a chat, generate a concise title.\n"
    "Rules:\n"
    "- 3 to 6 words maximum\n"
    "- Summarize the topic clearly\n"
    "- Same language as the user's message\n"
    "- No punctuation at the end\n"
    "- No quotes around the title\n"
    "- Do not start with 'How to', just summarize the topic directly\n"
    "Return ONLY the title text, nothing else."
)

# ── Request / Response models ─────────────────────────────────────────────────

class TitleRequest(BaseModel):
    first_user_message: str
    # If the caller already computed the title client-side (e.g. short / long
    # message shortcut), they can pass it here and we skip the LLM call.
    precomputed_title: str | None = None


class TitleResponse(BaseModel):
    title: str


# ── Helper ────────────────────────────────────────────────────────────────────

async def _generate_title_via_llm(message: str) -> str:
    """Call Cohere to produce a short title. Raises on failure."""
    model = os.environ.get("COHERE_MODEL", "command-a-03-2025")
    client = _cohere_client()
    response = await client.chat(
        message=message,
        model=model,
        preamble=_TITLE_SYSTEM_PROMPT,
        max_tokens=40,
        temperature=0.3,
    )
    text = (response.text or "").strip()
    return text or message[:60]


def _rule_based_title(message: str) -> str | None:
    """
    Apply the >500 char shortcut without an LLM call.
    Returns the title if a shortcut applies, otherwise None (= use LLM).
    """
    stripped = message.strip()
    if len(stripped) <= 500:
        return None
    words = stripped.split()
    return " ".join(words[:6]) + ("..." if len(words) > 6 else "")


def _normalized_text(text: str) -> str:
    """Collapse whitespace so title comparisons are stable."""
    return " ".join((text or "").split()).strip()


def _is_bootstrap_title(existing_title: str, first_user_message: str) -> bool:
    """Return True when an existing title matches common first-turn seed formats."""
    existing = _normalized_text(existing_title)
    first = _normalized_text(first_user_message)
    if not existing or not first:
        return False

    # Seed-title patterns used across agents before async title generation runs.
    first_words = first.split()
    first_six = " ".join(first_words[:6])
    first_six_dots = first_six + ("..." if len(first_words) > 6 else "")
    first_six_ellipsis = first_six + ("…" if len(first_words) > 6 else "")

    variants = {
        first,
        first[:60],
        first[:80],
        (first[:57] + "…") if len(first) > 57 else first,
        (first[:57] + "...") if len(first) > 57 else first,
        first_six_dots,
        first_six_ellipsis,
    }
    normalized_variants = {_normalized_text(v) for v in variants if v}
    if existing in normalized_variants:
        return True

    # Filename-seed legacy: older orchestrator builds wrote `<filename>[:80]`
    # into chat_title on the upload-event row, which then locked the thread
    # against re-generation. Recognise that shape so the first real user
    # message can still replace it.
    if existing.lower().endswith(('.pdf', '.docx', '.doc', '.txt')):
        return True

    return False


# ── Endpoint ──────────────────────────────────────────────────────────────────

@router.post(
    "/threads/{chat_id}/title",
    response_model=TitleResponse,
    summary="Generate and persist a title for a chat thread",
)
async def generate_thread_title(
    chat_id: str,
    body: TitleRequest,
    current_user: dict = Depends(get_current_user),
    conn: Any = Depends(get_db),
) -> TitleResponse:
    user_id = str(current_user["user_id"])

    # Verify the thread belongs to this user.
    from db.pool import fetchone
    header = await fetchone(
        conn,
        """
        SELECT chat_id, MAX(chat_title) AS existing_title
        FROM chat_history
        WHERE chat_id  = :chat_id
          AND user_id  = :user_id
          AND is_deleted = 0
        GROUP BY chat_id
        """,
        {"chat_id": chat_id, "user_id": user_id},
    )
    if not header:
        raise HTTPException(status_code=404, detail="Thread not found")

    # Keep lock semantics for curated titles, but allow replacement of
    # bootstrap seed titles that were prefilled from the first user message.
    existing_title = str(header["existing_title"]).strip() if header.get("existing_title") else ""
    if existing_title and not _is_bootstrap_title(existing_title, body.first_user_message):
        return TitleResponse(title=existing_title)

    # Determine the title to use.
    if body.precomputed_title:
        title = body.precomputed_title.strip()
    else:
        title = _rule_based_title(body.first_user_message) or ""
        if not title:
            try:
                title = await _generate_title_via_llm(body.first_user_message)
            except Exception as exc:
                logger.warning("Title generation LLM call failed for chat %s: %s", chat_id, exc)
                # Fallback: truncate first message.
                words = body.first_user_message.strip().split()
                title = " ".join(words[:6]) + ("..." if len(words) > 6 else "")

    if not title:
        title = body.first_user_message.strip()[:60] or "Conversation"

    # Persist to every row in this thread so all reads see the title.
    await execute(
        conn,
        """
        UPDATE chat_history
        SET    chat_title = :title
        WHERE  chat_id  = :chat_id
          AND  user_id  = :user_id
          AND  is_deleted = 0
        """,
        {"title": title, "chat_id": chat_id, "user_id": user_id},
    )

    return TitleResponse(title=title)
