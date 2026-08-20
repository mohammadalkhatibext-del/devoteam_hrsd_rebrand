"""Pydantic request and response models for the My Agents module."""

from __future__ import annotations

from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field, field_validator


# Minimum length for an agent's system instructions. The UI documented this rule
# and showed it in the story, but nothing enforced it on either side, so a
# one-word behaviour spec produced a perfectly valid agent (BUG-U07). Measured
# after stripping, so whitespace cannot pad a value to length.
# Keep in sync with MIN_INSTRUCTIONS_CHARS in src/components/agents/CreateAgentModal.jsx.
MIN_SYSTEM_PROMPT_CHARS = 10


def _validate_system_prompt(value: str) -> str:
    """Reject instructions that are blank or shorter than the documented minimum."""
    text = (value or "").strip()
    if len(text) < MIN_SYSTEM_PROMPT_CHARS:
        raise ValueError(
            f"System instructions must be at least {MIN_SYSTEM_PROMPT_CHARS} characters."
        )
    return text


# ─── Request schemas ──────────────────────────────────────────────────────────


class CreateAgentRequest(BaseModel):
    """Payload for creating a new agent."""

    name: str = Field(..., description="Display name for the agent")
    description: Optional[str] = Field(
        None, description="Short description of what this agent does"
    )
    system_prompt: str = Field(
        ...,
        min_length=MIN_SYSTEM_PROMPT_CHARS,
        description=(
            "Static instructions that define the agent's core persona and behavior. "
            "This text is never auto-modified by the Trainer."
        ),
    )

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, v: str) -> str:
        text = (v or "").strip()
        if not text:
            raise ValueError("Name is required.")
        return text

    _check_system_prompt = field_validator("system_prompt")(_validate_system_prompt)


class UpdateAgentRequest(BaseModel):
    """Payload for updating an existing agent's metadata. All fields are optional."""

    name: Optional[str] = Field(None, description="New display name")
    description: Optional[str] = Field(None, description="New short description")
    system_prompt: Optional[str] = Field(None, description="New system instructions")
    learned_behavior: Optional[str] = Field(None, description="Manually edited learned behavior text")

    @field_validator("system_prompt")
    @classmethod
    def _check_system_prompt(cls, v: Optional[str]) -> Optional[str]:
        # A PATCH that omits the field leaves it untouched; one that sends it
        # must still satisfy the minimum.
        if v is None:
            return v
        return _validate_system_prompt(v)


class ChatRequest(BaseModel):
    """Payload for sending a message to an agent."""

    chat_id: Optional[str] = Field(
        None,
        description=(
            "UUID of an existing conversation to continue. "
            "Pass null or omit to start a new conversation."
        ),
    )
    message: str = Field(..., description="The user's message to send to the agent")


class RateRequest(BaseModel):
    """Payload for rating a completed conversation."""

    rating: str = Field(
        ..., description="Must be exactly 'positive' or 'negative'"
    )
    feedback: Optional[str] = Field(
        None,
        description="Optional free-text feedback. Most useful when rating is 'negative'.",
    )


# ─── Response schemas ─────────────────────────────────────────────────────────


class CreateAgentResponse(BaseModel):
    """Response after successfully creating an agent."""

    agent_id: str = Field(..., description="The ID of the newly created agent")
    name: str = Field(..., description="Display name of the agent")


class AgentListItem(BaseModel):
    """Summary representation of a single agent, used in list responses."""

    agent_id: str = Field(..., description="The ID of the agent")
    name: str = Field(..., description="Display name of the agent")
    description: Optional[str] = Field(None, description="Short description")
    system_prompt: str = Field(..., description="Static system instructions")
    learned_behavior: Optional[str] = Field(
        None, description="Current active learned-behavior summary"
    )
    has_pending_proposal: bool = Field(
        ...,
        description=(
            "True when the Trainer has staged a behavior update awaiting user "
            "confirmation. The frontend should show a confirmation UI."
        ),
    )
    trainer_last_run_at: Optional[datetime] = Field(
        None, description="Timestamp of the Trainer's last processing run for this agent"
    )
    created_at: Optional[datetime] = Field(
        None, description="Creation timestamp (UTC). Rendered in the Edit modal."
    )
    document_count: int = Field(
        0, description="Number of documents uploaded to this agent's knowledge base"
    )


class AgentDetail(BaseModel):
    """Full detail representation of a single agent."""

    agent_id: str = Field(..., description="The ID of the agent")
    name: str = Field(..., description="Display name")
    description: Optional[str] = Field(None, description="Short description")
    system_prompt: str = Field(
        ..., description="Static instructions written by the user"
    )
    learned_behavior: Optional[str] = Field(
        None,
        description="Current active learned-behavior summary injected at runtime",
    )
    pending_behavior: Optional[str] = Field(
        None,
        description=(
            "Trainer's proposed behavior update. Populated only when a pending "
            "proposal exists — the frontend should render the confirmation UI."
        ),
    )
    trainer_last_run_at: Optional[datetime] = Field(
        None, description="Timestamp of the Trainer's last processing run"
    )
    is_active: bool = Field(..., description="Whether the agent is active")
    created_at: datetime = Field(..., description="Creation timestamp (UTC)")
    updated_at: datetime = Field(..., description="Last-updated timestamp (UTC)")


class DeleteAgentResponse(BaseModel):
    """Response after soft-deleting an agent."""

    status: str = Field(..., description="Always 'deleted'")
    agent_id: str = Field(..., description="The ID of the deleted agent")


class RateResponse(BaseModel):
    """Schema kept for documentation only — the rate endpoint streams SSE.

    SSE event shapes the client receives:
      - {"status": "rated", "chat_id": str, "rating": str}
      - {"status": "training"}
      - {"done": true, "pending_behavior": str | null}
      - {"error": str}
    """

    status: str = Field(..., description="Always 'rated'")
    chat_id: str = Field(..., description="The ID of the rated conversation")
    rating: str = Field(..., description="The rating that was applied")


class DeleteDocumentResponse(BaseModel):
    """Response after deleting a document."""

    status: str = Field(..., description="Always 'deleted'")
    storage_path: str = Field(..., description="The storage path of the deleted document")


class DocumentUploadResponse(BaseModel):
    """Response after a successful document ingestion."""

    filename: str = Field(..., description="Original filename of the uploaded document")
    document_id: Optional[str] = Field(
        None, description="Storage path for preview/download (base64url-encoded on the client)"
    )
    status: Optional[str] = Field(
        None, description="Ingestion status when async ingest is enabled"
    )
    job_id: Optional[str] = Field(
        None, description="Async ingest job id when ASYNC_INGEST is enabled"
    )
    chunks_created: Optional[int] = Field(
        None, description="Number of text chunks indexed into the vector store"
    )
    collection: Optional[str] = Field(
        None, description="Collection name the chunks were added to"
    )


class DocumentListItem(BaseModel):
    """A single document entry in the agent's knowledge base."""

    original_filename: str = Field(
        ..., description="Original filename of the uploaded document"
    )
    storage_path: str = Field(
        ..., description="Unique storage path identifying this upload"
    )
    status: str = Field(
        ...,
        description="Ingestion status: 'pending' | 'processing' | 'ready' | 'failed'",
    )
    chunk_count: int = Field(
        ..., description="Number of indexed chunks for this document"
    )
    created_at: datetime = Field(..., description="Upload timestamp (UTC)")


class ConfirmBehaviorRequest(BaseModel):
    """Optional body for the confirm-behavior endpoint.

    If `behavior` is provided, it overwrites pending_behavior before promotion —
    allowing the user to edit the chat_observer's suggestion before accepting it.
    """

    behavior: str | None = Field(
        None, description="Edited behavior text to use instead of the generated proposal"
    )


class BehaviorResponse(BaseModel):
    """Response after confirming or rejecting a Trainer behavior proposal."""

    status: str = Field(
        ..., description="Either 'confirmed' or 'rejected'"
    )
    agent_id: str = Field(
        ..., description="The ID of the agent whose behavior was updated"
    )
