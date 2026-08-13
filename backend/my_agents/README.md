# My Agents — Domain Guide

This document covers the **My Agents** module: its purpose, architecture, and the flow a request takes through the system.

---

## Purpose

My Agents lets a user create and manage **custom AI agents**, each with its own:

- **System prompt** — static instructions that define the agent's persona and role
- **Private knowledge base** — documents the agent can retrieve from (RAG via Oracle 23ai VECTOR search)
- **Learned behavior** — a compact behavioral profile that grows over time through the Trainer

Agents persist across conversations, remember feedback, and improve automatically as the user rates their responses.

---

## Module Layout

```
backend/my_agents/
├── router.py          # FastAPI route definitions (11 endpoints)
├── service.py         # All business logic — DB queries, Cohere calls, OCI uploads, vector search
├── schemas.py         # Pydantic request / response models
├── trainer/
│   └── worker.py      # Trainer: run_trainer_for_chat() (inline) + run_trainer() (batch)
└── utils/
    ├── chunker.py     # Text → overlapping chunks
    └── extractor.py   # PDF and DOCX text extraction
```

---

## API Endpoints

### Agent CRUD

| Method | Path | Description |
|---|---|---|
| `POST` | `/my-agents/` | Create a new agent |
| `GET` | `/my-agents/` | List all active agents (includes `learned_behavior`, `has_pending_proposal`) |
| `GET` | `/my-agents/{agent_id}` | Full detail (includes `pending_behavior`) |
| `PATCH` | `/my-agents/{agent_id}` | Update name, description, system prompt, or learned behavior |
| `DELETE` | `/my-agents/{agent_id}` | Soft-delete (sets `is_active=0`) |

### Chat (SSE Streaming)

| Method | Path | Description |
|---|---|---|
| `POST` | `/my-agents/{agent_id}/chat` | Stream a Cohere response as SSE |

### Documents (RAG Knowledge Base)

| Method | Path | Description |
|---|---|---|
| `POST` | `/my-agents/{agent_id}/documents` | Upload PDF or DOCX |
| `GET` | `/my-agents/{agent_id}/documents` | List all documents with chunk counts |

### Rating & Trainer

| Method | Path | Description |
|---|---|---|
| `POST` | `/my-agents/{agent_id}/chats/{chat_id}/rate` | Rate the conversation; triggers Trainer inline |
| `POST` | `/my-agents/{agent_id}/behavior/confirm` | Accept (and optionally edit) the Trainer's proposal |
| `POST` | `/my-agents/{agent_id}/behavior/reject` | Discard the Trainer's proposal |

All agents are scoped to the authenticated user via `user_id` from the JWT.

---

## Core Flows

### Chat (SSE Streaming)

```
POST /my-agents/{agent_id}/chat
Body: { "chat_id": null, "message": "your question" }
```

Pass `chat_id: null` to start a new conversation. The server generates a UUID and returns it in the final SSE event:

```
data: {"token": "Hello"}
data: {"token": " there"}
...
data: {"done": true, "chat_id": "...", "message_id": "..."}
```

**Internal flow:**
1. Agent record fetched from Oracle DB (includes `system_prompt`, `learned_behavior`)
2. User message embedded via Cohere (`search_query`, `embed-v4.0`, 1536 dims)
3. Oracle vector search: `VECTOR_DISTANCE(embedding, :qvec, COSINE)` against `agent_{id}` scoped rows in `knowledge_base_vectors`
4. Prior conversation loaded from `chat_history`
5. System prompt assembled: `system_prompt` + `learned_behavior` + retrieved chunks
6. If `is_new_chat=true` and `learned_behavior` exists, a greeting instruction is appended so the agent opens personalised
7. Cohere streams the response token-by-token
8. Both messages persisted to `chat_history`

### Document Upload (RAG Ingestion)

1. File uploaded to **OCI Object Storage** (`hrsd-ai-documents` bucket)
2. Text extracted from the local bytes (PDF page-by-page, DOCX paragraph-by-paragraph)
3. Split into overlapping chunks (`CHUNK_SIZE` / `CHUNK_OVERLAP` env vars)
4. All chunks embedded in a single Cohere batch call (`search_document`, `embed-v4.0`)
5. Each chunk inserted into `knowledge_base_vectors` with:
   - `scope = 'agent'`, `agent_id = agent_id`
   - `embedding VECTOR(1536, FLOAT32)` — stored natively in Oracle 23ai
   - `storage_path` — OCI object name for the source file

### Trainer — Inline Behavior Learning

When a user rates a conversation, the **Trainer runs immediately** as a FastAPI `BackgroundTask` after the rating response is returned. There is no timer or queue — the background task fires on the same request cycle.

#### What the Trainer reads

For each rated conversation it processes:

- **Conversation messages** — only `user` and `assistant` turns. Tool messages (JSON payloads from calendar lookups, etc.) are excluded at the SQL level to keep the context clean.
- **Conversation length cap** — if the conversation exceeds 16 messages, the Trainer receives the first 4 messages (opening intent) and the last 12 (most recent behavior), with a `[... N messages omitted ...]` marker in between. This keeps the context focused without losing the thread.
- **Rating** — `positive` or `negative`
- **User feedback text** — free-text note the user typed when rating (if any)
- **Existing `learned_behavior`** — the agent's current behavioral profile so the Trainer can merge and update rather than start from scratch

#### What the Trainer produces

A compact behavioral profile: **3 to 5 plain-text lines**, each a direct instruction to the agent (e.g. `"Always respond in bullet points."`). The output contains no bullet characters, no dashes, and no numbering — one instruction per line.

The Trainer uses `command-a-03-2025` for this synthesis step. It is explicitly told to:
- Focus only on preferences that transfer to **any future conversation** regardless of topic
- Exclude summaries of what was discussed in this specific chat
- Merge with existing learned behavior, dropping lines contradicted by new evidence
- Prioritise quality: 3 strong instructions beat 6 chat-specific ones

#### Proposal flow

```
rate_chat()
  └── BackgroundTask: run_trainer_for_chat()
        ├── fetch conversation (user + assistant only, capped at 16 messages)
        ├── fetch existing learned_behavior
        ├── call Cohere command-a-03-2025 with _TRAINER_PREAMBLE
        └── write proposal → custom_agents.pending_behavior
```

The user then sees the proposal in the UI and can edit it before accepting:

```
POST /my-agents/{agent_id}/behavior/confirm   → pending_behavior → learned_behavior
POST /my-agents/{agent_id}/behavior/reject    → pending_behavior cleared
```

Confirmed behavior is archived to `behavior_history` (JSON array) for audit.

> **Note on `autocommit`:** The background task acquires its own connection from the pool (the request connection closes when the response is returned). That connection must have `autocommit = True` set immediately after `acquire()` — otherwise the `UPDATE custom_agents SET pending_behavior = ...` write is silently rolled back when the connection returns to the pool.

---

## Storage Architecture

| What | Where |
|---|---|
| Agent metadata, chat history | Oracle Autonomous Database 23ai |
| Document chunk vectors | Oracle 23ai `VECTOR(1536, FLOAT32)` column with HNSW index |
| Raw document files (PDF/DOCX) | OCI Object Storage (`hrsd-ai-documents` bucket) |

Vector similarity search uses `VECTOR_DISTANCE(embedding, :qvec, COSINE)` — no ChromaDB required.

---

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `COHERE_API_KEY` | required | Cohere API key |
| `COHERE_MODEL` | `command-r-08-2024` | Model used for chat (SSE streaming) |
| `COHERE_EMBED_MODEL` | `embed-v4.0` | Embedding model (1536 dims) |
| `ORACLE_USER` | required | Oracle DB username |
| `ORACLE_PASSWORD` | required | Oracle DB password |
| `ORACLE_DSN` | required | TNS alias from wallet `tnsnames.ora` (e.g. `hrsdaidev_tp`) |
| `ORACLE_WALLET_DIR` | optional | Absolute path to wallet directory |
| `ORACLE_WALLET_PASSWORD` | optional | Wallet password |
| `OCI_NAMESPACE` | required | OCI tenancy object storage namespace |
| `OCI_BUCKET_NAME` | required | OCI bucket name (e.g. `hrsd-ai-documents`) |
| `OCI_CONFIG_FILE` | required | Path to `~/.oci/config` |
| `CHUNK_SIZE` | `400` | Tokens per document chunk |
| `CHUNK_OVERLAP` | `50` | Overlap between adjacent chunks |

> The Trainer (`worker.py`) uses `command-a-03-2025` regardless of `COHERE_MODEL`. This is intentional — the behavioral synthesis task benefits from a more capable model than the streaming chat.

---

## Database Schema

The module uses three Oracle tables (defined in `schema_oracle.sql`):

| Table | Purpose |
|---|---|
| `custom_agents` | One row per agent — stores `system_prompt`, `learned_behavior`, `pending_behavior`, `behavior_history` |
| `chat_history` | One row per message — role, content, sequence number, rating, `trainer_processed` flag |
| `knowledge_base_vectors` | One row per chunk — `VECTOR(1536, FLOAT32)` embedding, OCI storage path, chunk metadata |

Oracle SQL syntax notes:
- Booleans are `NUMBER(1,0)` (`0`/`1`), not PostgreSQL `BOOLEAN`
- `SYSTIMESTAMP` instead of `NOW()`
- `FETCH FIRST N ROWS ONLY` instead of `LIMIT N`
- Bind variables use `:name` or `:N` positional syntax

---

## Key Design Decisions

- **No ORM** — all DB access is raw `oracledb` for performance and transparency
- **UUID primary keys** — `agent_id`, `chat_id`, `message_id` are all UUID (stored as `VARCHAR2(36)`)
- **SSE over WebSocket** — simpler for unidirectional streaming; no server-side reconnect logic
- **Inline Trainer** — runs as a FastAPI `BackgroundTask` immediately after rating, not on a timer
- **Soft deletes** — `is_active = 0` preserves history; nothing is hard-deleted
- **Oracle 23ai VECTOR** — eliminates ChromaDB entirely; vectors and relational data in one DB
- **OCI Object Storage** — raw files stored in OCI; Oracle stores metadata + embeddings
- **`learned_behavior` separate from `system_prompt`** — the user's instructions are never auto-modified; only the Trainer's summary is appended at runtime
- **Tool messages excluded from Trainer** — `role = 'tool'` rows (calendar JSON, HR data) are filtered at SQL level before the conversation is sent to the Trainer, preventing noise from polluting the behavioral profile
- **Conversation capping** — Trainer receives at most 16 messages per session (first 4 + last 12) to keep context focused and cost predictable on long conversations
