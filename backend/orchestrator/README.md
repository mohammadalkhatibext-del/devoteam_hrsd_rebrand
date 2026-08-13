# AI Assistant — Orchestrator

The Orchestrator is the backbone of the **AI Assistant** — the main chat interface on the Home page. It receives every user message, classifies the intent using a Cohere LLM call, and either answers in-chat or returns a **redirect** that the frontend uses to navigate the user to the right dedicated agent.

> **Behavior change (May 2026).** The Orchestrator no longer dispatches to the RAG or Scheduler backends. It only answers from the LLM directly (with optional in-chat document attachments) or returns a redirect payload. RAG and Scheduler remain available — but as **separate destinations**, not transparent sub-agents.

---

## What It Does

A single `POST /orchestrator/chat` endpoint accepts any free-form user message and returns either a generated reply or a redirect.

```
User message  (+ optional attachments in current chat)
     │
     ▼
┌─────────────────────┐
│  Intent Classifier  │   (Cohere LLM + keyword fallback)
└─────────────────────┘
     │
     ├── general                                      → General Agent answers in chat
     ├── document  + attachments in current chat      → General Agent answers in chat
     │                                                  using attached document(s) as
     │                                                  in-context evidence
     ├── document  + no attachments                   → reply with redirect_to="rag"
     │                                                  → frontend navigates to
     │                                                    /consultation-agent
     └── scheduling                                   → reply with redirect_to="scheduler"
                                                        → frontend navigates to /calendar
```

### Why this design

- **Predictable destinations** — the user always sees where their question is being answered. They are never silently hijacked into RAG or the scheduler.
- **In-chat document Q&A without indexing** — quick, single-session questions about a PDF/DOCX no longer require a vector embedding pass. The text is stitched into the LLM preamble for the current chat only.
- **Orchestrator remains stateless for uploads** — the `/orchestrator/extract` route still only returns text. The frontend may optionally persist the raw file via the Consultation Agent (private scope) so file cards remain clickable across sessions.

---

## Module Layout

```
backend/orchestrator/
├── router.py       # POST /orchestrator/chat, /chat/stream, /extract — FastAPI routes
├── service.py      # orchestrate() / orchestrate_stream() — classify + answer-or-redirect
├── schemas.py      # ChatRequest / ChatResponse / Attachment / ExtractResponse
└── agents/
    └── general.py  # General work agent (Cohere + system prompt + attachments)
```

---

## API

### `POST /orchestrator/chat`

**Auth:** Bearer JWT.

**Request:**
```json
{
  "message":  "Summarize the attached document and tell me what it says about overtime.",
  "chat_id":  "uuid-or-null",
  "history":  [
    { "role": "user",      "content": "..." },
    { "role": "assistant", "content": "..." }
  ],
  "attachments": [
    { "filename": "labor-policy-v2.pdf", "text": "<full extracted text>" }
  ]
}
```

- `chat_id` — pass `null` on the first turn; echo the returned value on subsequent turns.
- `history` — prior conversation turns.
- `attachments` — text of any file attached **in this chat session**. The frontend extracts the text via `POST /orchestrator/extract` (see below) and echoes it back on every turn. Server keeps no copy.

**Response:**
```json
{
  "reply":       "The attached document states that overtime …",
  "agent_used":  "general",
  "chat_id":     "3f8a1c2d-…",
  "sources":     [],
  "redirect_to": null
}
```

- `agent_used`: `"general"` for in-chat answers; `"redirect"` for redirect responses.
- `redirect_to`: `"rag"` | `"scheduler"` | `null`. When non-null the frontend should navigate (`rag` → `/consultation-agent`, `scheduler` → `/calendar`).
- `sources`: always `[]` for this endpoint.

### `POST /orchestrator/chat/stream`  (SSE)

Same request shape. Streams events:

```
data: {"status": "Classifying intent…"}
data: {"status": "Routing: general"}
data: {"token": "Th"}
data: {"token": "e attached document…"}
…
data: {"done": true, "agent_used": "general", "chat_id": "…", "sources": [], "redirect_to": null}
```

For redirects, the canned redirect message is emitted as a single `token`, then the `done` event carries `agent_used="redirect"` and the appropriate `redirect_to`.

### `POST /orchestrator/extract`

**Auth:** Bearer JWT.

Form-multipart with one `file` field — a single PDF or DOCX (≤ 15 MB).

**Response:**
```json
{ "filename": "labor-policy-v2.pdf", "text": "<full extracted text>", "char_count": 18234 }
```

The server **does not persist** the file. The frontend stores the returned text and sends it back as an `attachments` entry on every chat turn. The text is dropped when the user starts a new chat.

> ⚠️ **Orchestrator does not persist uploads.** The frontend can choose to store a private copy via the Consultation Agent (`/rag-assistant/documents`) so file cards can be rehydrated across devices.

---

## Intent Classification

`service.py` classifies intent in two steps:

1. **Cohere LLM** — single `command-r-08-2024` call returning JSON with one of three intents: `scheduling`, `document`, or `general`.
2. **Keyword fallback** — runs only if the LLM call fails or returns an unexpected value. English keyword sets for scheduling and document detection.

Intents map to behavior as:

| Intent       | Has attachments | Outcome                                  |
|--------------|-----------------|------------------------------------------|
| `general`    | any             | General agent answers in-chat            |
| `document`   | yes             | General agent answers in-chat with docs in preamble |
| `document`   | no              | Redirect → `/consultation-agent` (RAG)   |
| `scheduling` | any             | Redirect → `/calendar` (Scheduler)       |

The previous HitL fast-path (force-route to scheduler when a confirmation is pending) has been removed because the orchestrator no longer drives the scheduler.

---

## General Agent (`agents/general.py`)

Handles all in-chat answers — both pure general questions and document-grounded answers when the user has attached files.

**System prompt** lives in `agents/general.py` as `SYSTEM_PROMPT`. Edit there to change scope or tone. Behaviors:

- **General-purpose internal tool.** It is the assistant for *all* Devoteam employees — every function and seniority level — and is deliberately not specialised for executives, for one department, or for one kind of task. There is no approved topic list: writing, research, technical and coding help, analysis, planning, client work and ordinary work conversation are all in scope, and the default is to answer.
- **Devoteam scope, not Devoteam access.** The prompt states plainly that the assistant is not connected to internal systems (HR, payroll, CRM, project data, intranet) and knows no Devoteam-specific policies, rates, clients or entitlements. Devoteam-specific questions get an honest "I can't see that" plus a pointer to the authoritative source (manager, HR, the relevant team, or the Consultation Agent) — never an invented answer, and never a reply framed as an official Devoteam position.
- **Declines only four things**, each with one short sentence and an alternative: partisan political opinion, religious rulings, definitive legal/medical/financial rulings for the user's own situation, and unlawful/harmful content or content targeting a named colleague.
- **Mirrors the user's language** — English message → English reply, Arabic message → Arabic reply.
- Never fabricates policies, figures or citations.
- When attachments are present, treats them as authoritative context and cites the filename.

**Generation config** (`_generation_config()` in `agents/general.py`) regulates decoding for both `run()` and `stream_run()`, so a streamed and a non-streamed answer to the same question behave the same. Every value is env-overridable; an unparseable value silently falls back to the default.

| Env var | Default | Purpose |
|---|---|---|
| `GENERAL_AGENT_TEMPERATURE` | `0.3` | Low enough that factual answers stay stable and repeatable, high enough that drafting does not read like a template. |
| `GENERAL_AGENT_TOP_P` | `0.9` | Nucleus sampling — trims the long tail where fabricated names, figures and citations come from. |
| `GENERAL_AGENT_TOP_K` | `0` | Disabled; `p` does the filtering (Cohere applies `p` and `k` together). |
| `GENERAL_AGENT_FREQUENCY_PENALTY` | `0.1` | Mild anti-repetition; low enough not to distort technical vocabulary that legitimately repeats. |
| `GENERAL_AGENT_MAX_TOKENS` | `2048` | Hard ceiling on one reply — caps cost and stops a runaway generation hanging the stream. |

**Attachment handling** (`_build_preamble`):

- Per-file cap: 24 000 characters.
- Total cap across all attachments: 80 000 characters.
- Truncated content is suffixed with `…[truncated]…`.

These caps are tuned for `command-r` 128k context; raise carefully if your typical documents are larger.

---

## Persistence

Every turn (user message, generated reply, **and** redirect message) is written to `chat_history` with:

- `agent_type = 'general'` — this is what the sidebar reads to recognize an AI Assistant thread.
- `action_type` — set to the routing intent: `general`, `document`, `scheduling` for user turns; `general`, `redirect:rag`, or `redirect:scheduler` for assistant turns.

The `redirect:rag` / `redirect:scheduler` action_type values are how the frontend reconstructs the redirect CTA button when an old thread is reopened (the `chat-history/threads/{id}` endpoint returns `action_type` per message and the orchestrator hook decodes it).

**Orchestrator uploads are not persisted by the backend itself.** When the frontend stores a private copy for previews, the file lands in OCI and a file_card tool row is written to `chat_history`.

---

## Environment Variables

No new variables required. Uses the shared ones from `.env`:

| Variable | Used for |
|---|---|
| `COHERE_API_KEY` | Classification LLM call + General agent chat |
| `COHERE_MODEL`   | Model name (default: `command-a-03-2025`) |

The orchestrator does not access Oracle or OCI directly except to write to `chat_history`. No vector store, no object storage.

---

## Frontend Connection

The frontend hook `src/hooks/useOrchestratorChat.js` calls `/orchestrator/chat/stream` on every message and:

- Forwards the `attachments` array (extracted via `extractOrchestratorAttachment` in `src/services/api.js`).
- Reads `redirect_to` from the SSE `done` event and stores it on the assistant message as `redirectTo`.
- When rehydrating an old thread from `/chat-history/threads/{id}`, parses each message's `action_type` (`redirect:rag`, `redirect:scheduler`) back into `redirectTo` so the CTA button re-appears.

`MessageBubble` renders the redirect CTA — clicking it calls `navigate('/consultation-agent')` or `navigate('/calendar')`.

`Home.jsx` holds the per-session attachment list. Files stay in the upload bar across multiple turns (so the user can ask multiple questions about the same document) and are cleared automatically when the user starts a new chat.
