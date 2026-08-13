"""Orchestrator — request/response Pydantic models."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class Attachment(BaseModel):
    # In-chat document attached by the user. The full extracted text is sent
    # back on every turn so the orchestrator can include it in the LLM context.
    filename: str
    text: str


class ChatRequest(BaseModel):
    message: str
    # Persisted by the frontend across turns so the scheduler's HitL state
    # (pending_confirmation) survives multi-turn conversations.
    chat_id: str | None = None
    # Conversation history BEFORE the current message, in chronological order.
    # Shape: [{"role": "user"|"assistant", "content": str}, ...]
    # Used by the General agent for context. Ignored by Scheduler and RAG.
    history: list[dict[str, str]] = []
    # Documents attached in the current chat session. When non-empty, their
    # text is injected into the General agent's preamble and the orchestrator
    # answers from the LLM directly instead of redirecting to RAG.
    attachments: list[Attachment] = []


class ChatResponse(BaseModel):
    reply: str
    # Which sub-agent handled this turn:
    #   "general"  — answered by the LLM (with or without attachments)
    #   "redirect" — orchestrator declined; frontend should navigate via redirect_to
    agent_used: str
    # Echoed back so the frontend can keep it for the next request.
    chat_id: str
    # Populated only when agent_used == "rag" (citations from ChromaDB).
    sources: list[dict[str, Any]] = []
    # When the user's intent requires a different agent and the orchestrator
    # cannot satisfy it inline, this field points the frontend at the right
    # page: "rag" → /consultation-agent, "scheduler" → /calendar.
    redirect_to: str | None = None


class ExtractResponse(BaseModel):
    filename: str
    text: str
    char_count: int
