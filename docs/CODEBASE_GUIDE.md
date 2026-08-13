# Codebase Guide — AI Executive Office

This document is the complete technical reference for anyone editing this codebase manually.
It covers every file, every function, how they connect to each other, and where to make changes to enhance the system.

The scope is: **Database → My Agents backend → My Agents frontend**.
Other modules (RAG Assistant, AI Scheduler) are stubs and not documented here.

---

## ⚠ `minister` is a legacy enum value meaning "CEO"

Before you "fix" it: the string `minister` throughout the backend, the database
and OCI object paths is an **enum value**, not a job title. The UI renamed it to
**CEO** during the Devoteam rebrand, but the stored value was deliberately left
alone. Treat it exactly like `'admin'` — never translate it.

It appears as:

| Surface | Where |
|---|---|
| User role | `schema.sql` — `CHECK (role IN ('user','minister','admin'))`, and the JWT `role` claim |
| RAG scope | `CHECK (scope IN ('public','personal','minister','intern'))` |
| Object storage | OCI key prefix `rag/minister/…` in the `hrsd-ai-documents` bucket |
| Auth logic | `rag_assistant/rag/rag_pipeline.py`, `rag_assistant/service.py`, `rag_assistant/documents_router.py`, `chunker/ingest.py` |
| Seeds & tests | `scripts/migrations/*.sql`, `scripts/generate_token.py`, `rag_assistant/tests/` |

Renaming it requires a coordinated database migration **and** re-keying every
stored object. Doing it piecemeal locks users out of their documents. The same
applies to the `hrsd-*` docker images, the `/opt/hrsd` server path and the
`hrsd-ai-documents` bucket — all still deployed under those names.

See `docs/DEVOTEAM_REBRAND_PLAN.md` §2 for the full boundary.

---

## Table of Contents

1. [Architecture Overview](#1-architecture-overview)
2. [Database — schema.sql](#2-database--schemasql)
3. [Backend Entry Point — main.py](#3-backend-entry-point--mainpy)
4. [Shared Infrastructure](#4-shared-infrastructure)
5. [My Agents Backend](#5-my-agents-backend)
6. [Frontend Entry Points](#6-frontend-entry-points)
7. [Frontend Services](#7-frontend-services)
8. [Frontend Hooks](#8-frontend-hooks)
9. [Frontend Components — My Agents](#9-frontend-components--my-agents)
10. [Full Data Flow Walkthroughs](#10-full-data-flow-walkthroughs)
11. [Enhancement Roadmap](#11-enhancement-roadmap)

---

## 1. Architecture Overview

```
Browser
  └── Vite dev server (port 3000)
        └── /api/* → proxy → FastAPI (port 8000)
                              ├── PostgreSQL  (agent data, chat history, docs metadata)
                              ├── ChromaDB    (vector embeddings for RAG)
                              └── Cohere API  (embeddings + chat + Trainer)
```

**Request path for a chat message:**
1. User types in `AgentChatModal` → `sendMessage()` in `useAgentChat`
2. `streamAgentChat()` in `api.js` → `POST /api/my-agents/{id}/chat`
3. Vite proxy strips `/api` → FastAPI receives `POST /my-agents/{id}/chat`
4. `router.py` validates JWT → calls `service.stream_chat_response()`
5. Service embeds the message (Cohere), queries ChromaDB, loads history from PostgreSQL
6. Service streams Cohere tokens back as SSE → router returns `StreamingResponse`
7. `streamAgentChat()` reads the `ReadableStream` → fires `onToken` callbacks
8. `useAgentChat` appends each token to the assistant bubble in state → React re-renders

---

## 2. Database — `schema.sql`

**File:** `schema.sql` (project root)
**Apply:** `psql -U postgres -d hrsd_ai -f schema.sql`
Safe to re-run — all statements use `IF NOT EXISTS` / `ON CONFLICT DO NOTHING`.

### Table: `users`

Stores all platform users. My Agents uses `user_id` as a foreign key on every agent and chat message to enforce ownership.

| Column | Type | Notes |
|---|---|---|
| `user_id` | UUID PK | Used as `sub` claim in JWT |
| `sso_subject_id` | TEXT UNIQUE | The SSO identity (not used in JWT for PoC) |
| `display_name` | TEXT | Shown in the UI |
| `email` | TEXT UNIQUE | |
| `department` | TEXT | |
| `job_title` | TEXT | |
| `role` | TEXT | `'user'` / `'minister'` / `'admin'` |
| `is_active` | BOOLEAN | Soft account disable |
| `preferences` | JSONB | Future: per-user UI settings |

**Seeded test user** (pre-inserted, safe to re-run):
```
user_id = 'a0000000-0000-0000-0000-000000000001'
```
The JWT token from `scripts/generate_token.py` encodes this UUID as `sub`. Every backend route that calls `get_current_user` gets back `{"user_id": "a0000000-..."}`.

---

### Table: `custom_agents`

One row per agent. This is the core of the My Agents feature.

| Column | Type | Notes |
|---|---|---|
| `agent_id` | UUID PK | The agent's identity; returned to FE as string |
| `user_id` | UUID FK → users | Owner; all queries filter by this |
| `name` | TEXT | Display name |
| `description` | TEXT | Short descriptor (shown on card) |
| `system_prompt` | TEXT | The static instructions written by the user |
| `learned_behavior` | TEXT | Active Trainer-approved behavioral guidance; injected into every chat |
| `pending_behavior` | TEXT | Trainer's latest draft proposal; `NULL` when none pending |
| `pending_behavior_chat_id` | UUID | Which conversation triggered this proposal |
| `behavior_history` | JSONB | Array of past snapshots: `[{snapshot, confirmed_at, triggered_by_chat_id, rating_was_positive}]` |
| `trainer_last_run_at` | TIMESTAMPTZ | When the Trainer last processed this agent |
| `is_active` | BOOLEAN | Soft delete — FE never sees `is_active = false` rows |
| `created_at` / `updated_at` | TIMESTAMPTZ | Standard timestamps |

**What `has_pending_proposal` is:** Not a column — it's computed in `list_agents()` SQL as `(pending_behavior IS NOT NULL) AS has_pending_proposal`. The FE uses it to show the teal badge on AgentCard.

**Enhancing:** To add agent tags, color, or avatar — add a JSONB `metadata` column. To add a per-agent language preference — add a `language` TEXT column.

---

### Table: `chat_history`

Every message (user and assistant) in every conversation is a row here.

| Column | Type | Notes |
|---|---|---|
| `message_id` | UUID PK | |
| `chat_id` | UUID | Groups messages into conversations; generated by router on first message |
| `user_id` | UUID FK | Owner |
| `agent_type` | TEXT | `'agent'` for My Agents (DB enum kept); other values for future modules |
| `agent_id` | UUID FK → custom_agents | Which agent this belongs to |
| `sequence_number` | INTEGER | Message order within a conversation |
| `role` | TEXT | `'user'` or `'assistant'` |
| `content` | TEXT | The full message text |
| `token_count` | INTEGER | Output tokens from Cohere (for cost tracking) |
| `rating` | TEXT | `'positive'` or `'negative'`; NULL until rated |
| `rating_feedback` | TEXT | Optional free-text from RatingBar |
| `trainer_processed` | BOOLEAN | `false` = Trainer has not yet processed this; `true` = done |
| `chat_title` | TEXT | Set on the first user message (first 60 chars) |
| `is_deleted` | BOOLEAN | Soft delete for individual messages |

**How rating triggers the Trainer:**
`rate_chat()` sets `rating = 'positive'/'negative'` and resets `trainer_processed = false` on the last assistant message. The Trainer's SQL work queue picks up any row where `rating IS NOT NULL AND trainer_processed = false AND agent_type = 'agent'`.

**Index for Trainer:** `idx_chat_history_trainer` — partial index on `(agent_type, trainer_processed, rating) WHERE rating IS NOT NULL AND trainer_processed = false AND agent_type = 'agent'`. This makes the Trainer's queue query fast even with millions of rows.

---

### Table: `knowledge_base_vectors`

One row per text chunk from an uploaded document. Each document produces multiple rows (one per chunk).

| Column | Type | Notes |
|---|---|---|
| `chunk_id` | UUID PK | |
| `original_filename` | TEXT | The uploaded filename |
| `storage_path` | TEXT | `agents/{agent_id}/{upload_uuid}/{filename}` — groups chunks from the same upload |
| `mime_type` | TEXT | `application/pdf` or DOCX |
| `file_size_bytes` | BIGINT | Original file size |
| `scope` | TEXT | `'agent'` for My Agents (DB enum kept) |
| `uploaded_by` | UUID FK | Who uploaded |
| `agent_id` | UUID FK | Which agent owns this |
| `chunk_index` | INTEGER | Position within the document |
| `page_number` | INTEGER | PDF page; NULL for DOCX |
| `content` | TEXT | The actual text chunk |
| `token_count` | INTEGER | Approximate word count |
| `chroma_id` | TEXT UNIQUE | The ID of this chunk in ChromaDB |
| `chroma_collection` | TEXT | `agent_{agent_id}` |
| `status` | TEXT | `'ready'` once ingested; `'failed'` on error |

**`list_documents()` uses `DISTINCT ON (storage_path)`** — this gives one row per file (not per chunk), using `COUNT(*) OVER (PARTITION BY storage_path)` to include the chunk count. This is a PostgreSQL window function trick.

**`storage_path` uniqueness:** The `UNIQUE` constraint on `storage_path` was removed in v6. Multiple chunks share the same `storage_path` — it's just an identifier for the upload batch. Uniqueness is enforced by `chunk_id` PK.

---

### Indexes

| Index | Purpose |
|---|---|
| `idx_chat_history_chat_id` | Fast message loading per conversation |
| `idx_chat_history_trainer` | Partial index — Trainer work queue (see above) |
| `idx_custom_agents_user` | Fast agent listing per user |
| `idx_kbv_agent` | Fast document listing per agent |

---

## 3. Backend Entry Point — `backend/main.py`

**What it does:**
- Adds `backend/` to `sys.path` so all domain modules can be imported without the `backend.` prefix
- Loads `.env` from the project root using `dotenv_path` (handles any working directory)
- Creates the FastAPI app
- Wires up 5 routers
- Registers the Trainer APScheduler job
- Manages the asyncpg pool lifecycle

**Startup sequence:**
```
uvicorn starts
  → startup()
      → init_pool()       # creates asyncpg pool (min 2, max 10 connections)
      → scheduler.start() # registers run_trainer every 5 minutes
  → app serves requests
→ shutdown()
      → scheduler.shutdown()
      → close_pool()
```

**CORS:** Configured to allow all origins (`*`) for PoC. In production, restrict this to the real frontend domain.

**Critical: `sys.path` manipulation**
```python
_backend_dir = Path(__file__).resolve().parent
sys.path.insert(0, str(_backend_dir))
```
This means all imports inside `backend/` must use `from db.pool import ...` not `from backend.db.pool import ...`. If you accidentally use the `backend.` prefix anywhere, Python creates a second module object and the pool singleton breaks silently.

---

## 4. Shared Infrastructure

### `backend/db/pool.py`

**Module-level variable:** `db_pool: asyncpg.Pool | None = None`

This is a singleton. It is `None` at import time and populated by `init_pool()` at startup.

| Function | Purpose |
|---|---|
| `init_pool()` | Reads `DATABASE_URL` from env, calls `asyncpg.create_pool(min_size=2, max_size=10)` |
| `close_pool()` | Closes the pool on shutdown |
| `get_db()` | FastAPI dependency — acquires a connection from the pool, yields it, releases it |

**How routes use it:**
```python
async def my_route(conn: asyncpg.Connection = Depends(get_db)):
    rows = await conn.fetch("SELECT ...")
```
The `async with db_pool.acquire()` pattern is used directly in `trainer/worker.py` because it is not a route (it runs outside of FastAPI's request context).

---

### `backend/auth/dependencies.py`

**One function:** `get_current_user(credentials)`

FastAPI dependency injected into every My Agents route via `current_user: dict = Depends(get_current_user)`.

**What it does:**
1. Extracts the `Authorization: Bearer <token>` header via FastAPI's `HTTPBearer`
2. Decodes the JWT using `JWT_SECRET_KEY` and `JWT_ALGORITHM` from env
3. Extracts the `sub` claim as `user_id`
4. Returns `{"user_id": str, ...rest of payload}`

**What happens on failure:** Raises HTTP 401. The FE's `handleResponse()` in `api.js` will throw an `Error` with the detail message.

**For production:** Replace with real SSO validation (e.g. Azure AD, Okta). The function signature and return shape (`{"user_id": str}`) should stay the same so all routes remain compatible.

---

### `backend/core/security.py`

Currently a stub (empty file). Intended for JWT creation helpers (signing tokens). The `generate_token.py` script uses `python-jose` directly.

---

## 5. My Agents Backend

The domain is self-contained in `backend/my_agents/`. It has four layers:

```
router.py     ← HTTP boundary: validates input, calls service, returns HTTP response
service.py    ← Business logic: all DB + AI operations
schemas.py    ← Pydantic models for request/response validation
trainer/
  worker.py   ← APScheduler job: background behavior learning
utils/
  extractor.py ← PDF/DOCX text extraction
  chunker.py   ← Sliding-window word chunker
```

---

### `backend/my_agents/schemas.py`

Pydantic models that FastAPI uses for request body parsing and response serialization.

**Request schemas (what the FE sends):**

| Schema | Fields | Used by |
|---|---|---|
| `CreateAgentRequest` | `name: str`, `description: str?`, `system_prompt: str` | POST /my-agents/ |
| `ChatRequest` | `chat_id: str?`, `message: str` | POST /{id}/chat |
| `RateRequest` | `rating: str`, `feedback: str?` | POST /{id}/chats/{chat_id}/rate |

**Response schemas (what the FE receives):**

| Schema | Key fields | Notes |
|---|---|---|
| `CreateAgentResponse` | `agent_id: UUID`, `name: str` | UUID auto-serialized to string by FastAPI |
| `AgentListItem` | `agent_id`, `name`, `description`, `has_pending_proposal: bool`, `trainer_last_run_at` | Used in the grid list |
| `AgentDetail` | All of the above + `system_prompt`, `learned_behavior`, `pending_behavior`, `is_active`, timestamps | Used when opening EditModal or checking proposals |
| `DeleteAgentResponse` | `status: "deleted"`, `agent_id` | |
| `DocumentUploadResponse` | `filename`, `chunks_created`, `collection` | |
| `DocumentListItem` | `original_filename`, `storage_path`, `status`, `chunk_count`, `created_at` | |
| `RateResponse` | `status: "rated"`, `chat_id`, `rating` | |
| `BehaviorResponse` | `status: "confirmed"/"rejected"`, `agent_id` | |

**Critical detail — UUID fields:**
All `UUID` fields use `uuid.UUID` type (not `str`). This is intentional: asyncpg returns Python `uuid.UUID` objects from the DB. Pydantic accepts them; FastAPI serializes them as strings in JSON. If you ever change these to `str`, asyncpg UUID objects will fail validation.

---

### `backend/my_agents/router.py`

FastAPI `APIRouter` with prefix `/my-agents`.

Each route function follows the same pattern:
1. Receive validated request body (Pydantic)
2. Call `get_current_user` dependency to get `user_id`
3. Call `get_db` dependency to get a DB connection
4. Call a service function
5. Return a Pydantic response schema

**Helper: `_get_agent_or_404(conn, agent_id, user_id)`**
Used by most routes. Calls `service.get_agent()` and raises HTTP 404 if `None`. This is the ownership check — routes can only access agents belonging to the authenticated user.

**Chat route is special** — it returns `StreamingResponse` instead of a Pydantic model:
```python
return StreamingResponse(
    generator,              # the async generator from service.stream_chat_response()
    media_type="text/event-stream",
    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
)
```
`X-Accel-Buffering: no` tells nginx (if present) not to buffer the SSE stream.

**MIME type validation** happens in the route (not the service) for documents:
```python
_ALLOWED_MIME_TYPES = {"application/pdf", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "application/msword"}
```

---

### `backend/my_agents/service.py`

All business logic. Every function takes an `asyncpg.Connection` as its first argument.

#### Client factories

**`get_cohere_client() → cohere.AsyncClient`**
Creates a new Cohere client each call (stateless — Cohere SDK handles connection pooling internally). Reads `COHERE_API_KEY` from env. Handles `COHERE_BASE_URL` being empty string (converts to `None`) — empty string breaks the Cohere SDK.

**`get_chroma_client() → chromadb.AsyncHttpClient`**
Creates a ChromaDB HTTP client. Parses `CHROMA_HOST` (e.g. `http://localhost:8001`) into host + port. Called per-request (ChromaDB has its own connection management).

**`_agent_collection(agent_id) → str`**
Returns `f"agent_{agent_id}"`. Always use this function — never hardcode the collection name string.

---

#### Embedding helpers

**`_embed_texts(co, texts, input_type) → list[list[float]]`**
Wraps Cohere's embed API. `input_type` must be `"search_query"` for user messages (retrieval queries) and `"search_document"` for text being indexed. Handles both Cohere SDK v1 (plain list response) and v2+ (typed object with `.float_`).

**`_to_cohere_history(messages) → list[dict]`**
Converts DB rows to Cohere's `chat_history` format. Maps `role = 'user'` → `"USER"` and `role = 'assistant'` → `"CHATBOT"`. System/tool messages are excluded (Cohere doesn't use them in `chat_history`).

**`_build_system_prompt(agent, retrieved_chunks) → str`**
Assembles the final preamble sent to Cohere:
1. The agent's `system_prompt` (always present)
2. The agent's `learned_behavior` (if any — injected as "## Learned behavior" section)
3. Retrieved document chunks (if any — injected as "## Relevant documents" section)

This is the only place `learned_behavior` is used at runtime. Enhancing this function changes what context the agent sees.

---

#### Agent CRUD

**`create_agent(conn, *, user_id, name, description, system_prompt) → dict`**
- Generates a UUID for `agent_id`
- Inserts into `custom_agents` with `is_active=true`, `behavior_history='[]'`
- Returns `{"agent_id": agent_id, "name": name}`

**`list_agents(conn, user_id) → list[dict]`**
SQL: `SELECT agent_id, name, description, (pending_behavior IS NOT NULL) AS has_pending_proposal, trainer_last_run_at FROM custom_agents WHERE user_id=$1 AND is_active=true ORDER BY created_at DESC`

**`get_agent(conn, agent_id, user_id) → dict | None`**
Fetches all columns for one agent. Returns `None` if not found or not owned by `user_id`.

**`hard_delete_agent(conn, agent_id, user_id) → bool`**
Sets `is_active=false`. Returns `True` if a row was actually updated (i.e., the agent existed and was active). Note: ChromaDB collection and document chunks are **not** deleted — only the DB row is soft-deleted.

---

#### Chat

**`load_chat_history(conn, chat_id) → list[dict]`**
Loads all messages for `chat_id` in sequence order. Used to rebuild conversation context for Cohere's `chat_history` parameter.

**`get_next_sequence_number(conn, chat_id) → int`**
`SELECT COALESCE(MAX(sequence_number), 0) + 1`. Returns `1` for a brand-new chat.

**`insert_message(conn, *, chat_id, user_id, agent_id, sequence_number, role, content, ...) → str`**
Inserts one message row. Returns the new `message_id` UUID. Called twice per turn: once for the user message (before streaming) and once for the assistant message (after streaming).

**`query_chroma_for_agent(agent_id, query_embedding, n_results=5) → list[dict]`**
Queries the agent's ChromaDB collection for the top 5 chunks. If ChromaDB is down or the collection doesn't exist, it **silently returns `[]`** and logs a warning. Chat still works — the system prompt just won't have document context.

**`stream_chat_response(conn, *, agent, chat_id, user_id, message, is_new_chat) → AsyncGenerator[str, None]`**

This is the most complex function. Step by step:

```
1. Embed the user message          → _embed_texts(co, [message], "search_query")
2. Query ChromaDB for context      → query_chroma_for_agent(agent_id, embedding)
3. Load chat history from DB       → load_chat_history(conn, chat_id)
4. Compute next sequence number    → get_next_sequence_number(conn, chat_id)
5. Insert user message into DB     → insert_message(..., role='user')
6. Build system prompt             → _build_system_prompt(agent, chunks)
7. Convert history to Cohere fmt   → _to_cohere_history(history_rows)
8. Stream from Cohere              → co.chat_stream(message, preamble, chat_history)
   For each text-generation event:
     → accumulate full_text
     → yield SSE: data: {"token": "..."}
9. After stream ends:
   → insert assistant message into DB → insert_message(..., role='assistant')
   → yield SSE: data: {"done": true, "chat_id": "...", "message_id": "..."}
```

The `chat_id` is generated by the router (not the service). If `body.chat_id` is `None` (new conversation), the router creates a UUID: `chat_id = str(uuid.uuid4())`. The service receives it already resolved.

---

#### Document ingestion

**`ingest_document(conn, *, agent_id, user_id, filename, mime_type, file_bytes) → dict`**

Step by step:
```
1. Extract text
   PDF  → extract_pdf_pages(file_bytes)  → [{page_number, text}, ...]
   DOCX → extract_docx_text(file_bytes)  → [{page_number: None, text}]

2. Chunk text
   → chunk_text(pages, chunk_size=400, overlap=50)
   → [{chunk_index, page_number, content, token_count}, ...]

3. Embed all chunks in one batch API call
   → _embed_texts(co, [chunk.content for chunk in chunks], "search_document")
   → [[float, ...], ...]  # one vector per chunk

4. Get or create ChromaDB collection: "agent_{agent_id}"

5. Build per-chunk data
   → generate a UUID for storage_path (upload batch identifier)
   → for each chunk: create chroma_id, DB row tuple

6. Add to ChromaDB
   → collection.add(ids, documents, embeddings, metadatas)

7. Batch insert into PostgreSQL (knowledge_base_vectors)
   → conn.executemany(INSERT, db_rows)

Return: {filename, chunks_created, collection}
```

**Enhancing document ingestion:**
- To support `.txt` files: add MIME type `text/plain` to the router allowlist, add an extractor for plain text
- To support larger files: increase `CHUNK_SIZE` in `.env` or implement semantic chunking
- To add reranking: after `query_chroma_for_agent`, call Cohere's rerank API on the returned chunks before building the system prompt

---

#### Rating and Behavior

**`rate_chat(conn, *, agent_id, chat_id, user_id, rating, feedback) → bool`**
- First verifies ownership: checks that `chat_id` belongs to this `user_id` and `agent_id`
- Updates the last assistant message in the conversation (`MAX(sequence_number)` for `role='assistant'`)
- Sets `rating`, `rating_feedback`, and resets `trainer_processed = false`
- The `trainer_processed = false` reset is what triggers the Trainer on its next run

**`confirm_behavior(conn, agent_id, user_id) → bool`**
- Fetches `pending_behavior`, `learned_behavior`, and `behavior_history`
- Archives the current `learned_behavior` into `behavior_history` JSONB array
- Promotes `pending_behavior` → `learned_behavior`
- Clears `pending_behavior` and `pending_behavior_chat_id`
- The promoted `learned_behavior` will appear in all future chat prompts via `_build_system_prompt`

**`reject_behavior(conn, agent_id, user_id) → bool`**
- Simply clears `pending_behavior` and `pending_behavior_chat_id`
- `learned_behavior` is unchanged

---

### `backend/my_agents/trainer/worker.py`

APScheduler job. Runs every 5 minutes, driven by `AsyncIOScheduler` registered in `main.py`.

**`run_trainer()`** — the entry point:
1. Acquires a DB connection
2. Runs `_WORK_QUEUE_SQL`: finds all chat sessions where `rating IS NOT NULL AND trainer_processed = false AND agent_type = 'agent'`, one row per `chat_id`
3. For each session, calls `_process_session()` in a fresh connection
4. Marks each session `trainer_processed = true` — even on failure (prevents infinite retry)

**`_process_session(conn, co, session)`**:
1. Loads the full conversation from `chat_history`
2. Formats as `USER: ... \nASSISTANT: ...` text
3. Loads the agent's current `learned_behavior`
4. Sends to Cohere with `_TRAINER_PREAMBLE` — a strict system prompt that instructs Cohere to write behavioral guidelines
5. Writes the result to `custom_agents.pending_behavior`

**`_TRAINER_PREAMBLE`** — key to Trainer quality:
```
You are a behavioral learning assistant...
Write a concise behavioral summary (3 to 6 sentences)...
MUST: Direct instructions, communication style, tone, corrections...
Output ONLY the summary — no preamble, no headings
```

**Enhancing the Trainer:**
- Change the interval: edit `minutes=5` in `main.py`
- Improve proposal quality: refine `_TRAINER_PREAMBLE`
- Add rating-weighted logic: give more weight to negative ratings (currently treats all the same)
- Notify the user in real-time when a proposal is staged: add a WebSocket push or polling endpoint

---

### `backend/my_agents/utils/extractor.py`

**`extract_pdf_pages(file_bytes) → list[{page_number, text}]`**
- Uses `pypdf.PdfReader`
- Skips pages with no extractable text (e.g. image-only scans)
- Returns one dict per page with real page numbers

**`extract_docx_text(file_bytes) → list[{page_number: None, text}]`**
- Uses `python-docx`
- Concatenates all non-empty paragraphs with newlines
- Returns a single "page" entry (DOCX has no page concept)
- Note: doesn't extract text from tables or text boxes — only body paragraphs

**Enhancing:**
- To extract table text from DOCX: iterate `doc.tables` in addition to `doc.paragraphs`
- To support scanned PDFs: add OCR via `pytesseract` or `easyocr` as a fallback when `extract_pdf_pages` returns empty
- To support `.txt` files: add a new `extract_txt(file_bytes)` function and wire it in `service.ingest_document`

---

### `backend/my_agents/utils/chunker.py`

**`chunk_text(pages, chunk_size, overlap) → list[{chunk_index, page_number, content, token_count}]`**

Sliding window, word-based:
- Splits each page's text into words
- Advances by `chunk_size - overlap` words per step
- Each chunk is `chunk_size` words (except possibly the last)
- Defaults: `chunk_size=400`, `overlap=50` (configurable via `.env`)

**What `token_count` means here:** It's actually the word count, not a real token count (word count ≈ 75% of real token count for English). It's used only for informational storage in the DB.

**Enhancing:**
- Sentence-aware chunking: don't split mid-sentence — use `nltk.sent_tokenize` to find sentence boundaries, then build chunks that respect them
- Semantic chunking: embed each sentence and group by semantic similarity — produces better RAG results but is more expensive
- Per-language chunking: Arabic tokenization differs from English; `chunk_size=400 words` may not be appropriate for Arabic documents

---

## 6. Frontend Entry Points

### `src/main.jsx`

The React root. Renders a provider stack and conditionally shows Login or the App:

```jsx
<AuthProvider>          // provides isAuthenticated, login(), logout()
  <LanguageProvider>    // provides strings, isArabic, toggleLanguage()
    <Root />
  </LanguageProvider>
</AuthProvider>
```

`Root` checks `isAuthenticated`. If `false`, renders `<LoginPage>` (no router, no routes). If `true`, wraps `<App>` in `<BrowserRouter>`.

**Why BrowserRouter is inside Root:** The auth gate must work without routing. If `BrowserRouter` wrapped `AuthProvider`, the Login page would need to be a route, which creates a chicken-and-egg problem.

---

### `src/App.jsx`

Defines the route tree. Currently empty (stub) — routes need to be wired here for navigation to work. When adding new pages, add them here as `<Route path="..." element={<PageComponent />} />`.

---

## 7. Frontend Services

### `src/services/api.js`

The central HTTP client for all backend calls. **My Agents functions only** — other functions are legacy stubs.

**Auth token:**
```js
function getToken() {
  return import.meta.env.VITE_API_TOKEN  // from .env.local
}
function authHeaders(extra = {}) {
  return { Authorization: `Bearer ${getToken()}`, ...extra }
}
```

`import.meta.env` is Vite's env system — only variables prefixed with `VITE_` are exposed to the browser.

**`handleResponse(res) → Promise<any>`**
Shared error handler: if `!res.ok`, parses the JSON error body (FastAPI's `{"detail": "..."}`) and throws it as an `Error`. All non-streaming functions use this.

**`streamAgentChat(agentId, chatId, message, onToken, onDone, onError)`**

The most complex function in the frontend. Uses `fetch` + `ReadableStream` (not `EventSource` — because `EventSource` only supports GET and can't send a body):

```
fetch POST /api/my-agents/{id}/chat
  → res.body.getReader()        // ReadableStream reader
  → loop:
      reader.read() → {done, value}  // Uint8Array chunks
      TextDecoder.decode(value, {stream: true})  // decode bytes
      split on '\n' → SSE lines
      for each 'data: ...' line:
        JSON.parse(line.slice(5))
        if .token → onToken(token)
        if .done  → onDone({chat_id, message_id})
        if .error → onError(message)
```

Buffer logic: `buffer = lines.pop()` keeps the last (potentially incomplete) line for the next iteration. This handles the case where a chunk boundary falls in the middle of a `data: {...}` line.

**`uploadAgentDocument(agentId, file)`**
Uses `FormData` — no `Content-Type` header (let the browser set the multipart boundary automatically; setting it manually breaks the boundary).

---

### `src/services/chatHistory.js`

localStorage-based chat thread persistence for the **non-Agents chat** (used by `useChat.js` for the general AI assistant). My Agents does NOT use this — chat state is managed per-session in `useAgentChat.js`.

Key exports: `readChatThread`, `writeChatThread`, `readAllChatThreads`, `updateChatThreadMeta`, `deleteChatThread`, `subscribeChatHistory`.

The data structure in localStorage (`dvt_chat_threads`):
```json
{
  "agentId": {
    "messages": [...],
    "title": "...",
    "pinned": false,
    "updatedAt": "ISO timestamp"
  }
}
```

---

## 8. Frontend Hooks

### `src/hooks/useAgents.js`

State management for the agent list. Calls the backend on every operation.

```
State:
  agents: []           ← backend list response (AgentListItem[])
  isLoading: true/false
  error: null | string

fetchAgents()          ← GET /my-agents/ → setAgents(data)
addAgent({name, description, system_prompt, pendingFiles})
  → createAgent()      ← POST /my-agents/
  → for each file: uploadAgentDocument()
  → fetchAgents()      ← refresh list from backend
deleteAgent(agentId)
  → apiDelete()         ← DELETE /my-agents/{id}
  → setAgents(prev.filter(...))  ← optimistic UI update
```

**Why `fetchAgents()` is called after `addAgent` but not after `deleteAgent`:** Delete uses optimistic UI (removes from state immediately) while add needs the backend-generated `agent_id` to display correctly.

---

### `src/hooks/useAgentChat.js`

SSE streaming chat state for a single agent session. Instantiated fresh each time `AgentChatModal` opens.

```
State:
  messages: []    ← [{id, role, content, streaming, messageId}]
  isLoading: bool
  chatId: null | string   ← null = new conversation; set from SSE done event

Ref:
  inFlightRef    ← blocks double-sends during streaming

sendMessage(text):
  1. Add user message + empty assistant bubble to messages
  2. Call streamAgentChat(agentId, chatId, text, onToken, onDone, onError)
  3. onToken: append token to assistant bubble content
  4. onDone: set chatId, mark bubble streaming=false, set isLoading=false
  5. onError: replace bubble content with error text
```

**`chatId` is state (not a ref)** so `sendMessage` is recreated (via `useCallback`) when `chatId` changes — ensuring the second message is sent to the existing conversation, not a new one.

**`inFlightRef`** is a ref (not state) so toggling it doesn't cause re-renders. It purely blocks concurrent sends.

---

### `src/hooks/useChat.js`

Legacy hook for the general AI assistant (not used by My Agents). Uses `sendChatMessage` (stubbed) and `chatHistory.js` for persistence. Not connected to the backend yet.

---

### `src/hooks/useFeedback.js`

localStorage helpers for the legacy client-side rating/suggestion system. Not used by the current My Agents backend integration (rating and behavior proposals now go through the backend). Can be removed in a future cleanup.

---

### `src/context/AuthContext.jsx`

Local-only UI gate. Does **not** call the backend.

```
State: isAuthenticated (from sessionStorage)

login(username, password):
  → checks against hardcoded {username: 'test', password: '12345'}
  → sets sessionStorage 'hrsd_auth' = 'true'
  → setIsAuthenticated(true)

loginSSO():
  → immediately sets authenticated (placeholder for real SSO)

logout():
  → clears sessionStorage
  → setIsAuthenticated(false)
```

**To integrate real SSO:** Replace `login()` with an OAuth/SAML flow. After receiving the real JWT, store it here (not in `.env.local`) and update `api.js` to read the token from `AuthContext` instead of `import.meta.env`.

---

### `src/context/LanguageContext.jsx`

Provides Arabic/English strings to the entire component tree.

```
State: language ('ar' | 'en'), persisted in localStorage

value:
  language       ← current language code
  isArabic       ← boolean shorthand
  strings        ← STRINGS[language] object with all UI text
  toggleLanguage ← flips between ar/en
  setLanguage    ← set explicitly
```

The `STRINGS` object is a large hardcoded dictionary with keys like `agentsTitle`, `createAgent`, etc. When adding new UI text, add the key to **both** the `en` and `ar` objects. The component tree accesses strings as `strings.myKey`.

**`dir` attribute:** The `useEffect` in `LanguageProvider` sets `document.documentElement.dir = 'rtl'/'ltr'` and `document.body.dir` to match. All components use `dir={isArabic ? 'rtl' : 'ltr'}` on their root elements for local RTL control.

---

## 9. Frontend Components — My Agents

### `src/pages/Agents.jsx`

The page component. Manages open/close state for all three modals and URL synchronization.

**State:**
- `showCreate` — CreateAgentModal open/closed
- `editingAgent` — which agent is in EditAgentModal (null = closed)
- `chattingWith` — which agent is in AgentChatModal (null = closed)
- `chatAgentId` — from URL `?chat=<uuid>` (for deep linking / refresh preservation)

**URL sync:** The `?chat=<agent_id>` URL param is set when opening a chat and cleared when closing. On mount, if the param exists, the effect finds the matching agent in the list and restores the chat modal. This means browser back/forward works and refreshing preserves the open chat.

**`handleSaveNew(data)`** — called by CreateAgentModal's `onSave`:
```
await addAgent(data)   ← creates agent + uploads files
setShowCreate(false)
```
If creation fails, the error bubbles up and CreateAgentModal shows it via its own `saveError` state.

**`handleDelete(agent)`:**
1. `window.confirm()` prompt
2. If the deleted agent is currently in the chat modal, close the chat first
3. `await deleteAgent(agent.agent_id)`
4. Alert on failure

**Loading and error states:** Shown while `isLoading` is true or `error` is set, with a Retry button that calls `refetch()`.

---

### `src/components/agents/AgentCard.jsx`

Displays one agent in the grid.

**`hashColor(str)`** — deterministic color from the agent's UUID:
```js
const palette = ['#158285', '#C5A059', ...]  // 6 teal/gold shades
let h = 0
for (char of str) h = (h * 31 + charCode) & 0xffff
return palette[h % 6]
```
Same UUID always maps to the same color. Changing the palette changes all colors.

**Data shown:**
- Avatar: first 2 initials of `agent.name` on colored background
- Name: `agent.name`
- Subtitle: `agent.description` (the short role text)
- Body: `agent.description` again (full text)
- Badge: shown if `agent.has_pending_proposal === true`

**To add more data to the card** (e.g. document count): add a field to the `AgentListItem` Pydantic schema, add it to the SQL in `service.list_agents()`, and read it here.

---

### `src/components/agents/CreateAgentModal.jsx`

Form for creating a new agent.

**Field mapping:**
| UI field | `data` key sent to `onSave` | Backend param |
|---|---|---|
| Name input | `name` | `name` |
| Role input | `description` | `description` |
| Instructions textarea | `system_prompt` | `system_prompt` |
| Files | `pendingFiles: File[]` | uploaded after creation |

**File handling:** Files are collected in `pendingFiles` state (no upload happens until save). On save, the parent's `handleSaveNew → addAgent()` creates the agent first, then iterates `pendingFiles` and calls `uploadAgentDocument` for each.

**Why deferred upload:** The backend's document upload endpoint requires a valid `agent_id`. The agent doesn't exist until the create API call succeeds. Previously, the code tried to upload to a temp ID — this is now fixed.

**`isSaving` state** disables the button and shows a spinner while the async `onSave` completes (which includes both creation and uploads).

---

### `src/components/agents/EditAgentModal.jsx`

Repurposed as a **document manager** (no PATCH endpoint exists for agent metadata).

**On open:** Calls `listAgentDocuments(agentId)` to fetch the current document list from the backend. Shows a loading spinner while fetching.

**File upload:** When files are selected, immediately calls `uploadAgentDocument` for each. Then refreshes the doc list by calling `listAgentDocuments` again. Progress is shown via the `uploading` state.

**Docs display:** Shows `original_filename`, `chunk_count`, and `status` from the backend. A spinner icon is shown for docs with `status !== 'ready'`.

**Name/instructions fields:** Read-only with 60% opacity and `cursor: not-allowed`. A note explains editing is not available.

**To add a PATCH endpoint** in the future:
1. Add `PATCH /my-agents/{agent_id}` to `router.py`
2. Add `update_agent()` to `service.py`
3. Add `UpdateAgentRequest` to `schemas.py`
4. Remove the read-only restriction in this modal
5. Add `updateAgent()` to `api.js` and `useAgents.js`

---

### `src/components/agents/AgentChatModal.jsx`

The most complex component. Manages a full chat session with rating and behavior proposal UI.

**Key state:**
- `isDone` — whether "End Conversation" was clicked (shows RatingBar)
- `rating` — `null` / `'positive'` / `'negative'`
- `isRating` — spinner while rating API call + getAgent check runs
- `pendingBehavior` — string from `agent.pending_behavior`; drives SuggestionPopup visibility

**On open:** If `agent.has_pending_proposal` is true (from the list response), immediately calls `getAgent(agentId)` to fetch `pending_behavior` text and shows SuggestionPopup.

**Chat flow uses `useAgentChat(agentId)`** which provides `{messages, sendMessage, isLoading, chatId}`.

**"End Conversation" button** only appears when `chatId !== null` — meaning at least one full exchange has completed and a real `chat_id` exists to rate against.

**`handleRate(value)`:**
```
setRating(value)
setIsRating(true)
→ rateAgentChat(agentId, chatId, value)   ← POST /chats/{chat_id}/rate
→ getAgent(agentId)                       ← GET /{id} — check pending_behavior
→ if detail.pending_behavior: setPendingBehavior(...)
setIsRating(false)
```
`isRating` is passed to `RatingBar` as `isGenerating` — this reuses the spinner/thank-you UI that was originally for client-side generation.

**Behavior proposal flow:**
```
SuggestionPopup shown with pendingBehavior text
User clicks Accept → confirmAgentBehavior() → setPendingBehavior(null)
User clicks Reject → rejectAgentBehavior() → setPendingBehavior(null)
```

**Fullscreen mode:** Toggles CSS that makes the modal fill the viewport. Body scroll is locked while fullscreen (cleaned up on unmount via `useEffect` return).

---

### `src/components/agents/RatingBar.jsx`

Three visual states driven by props:
- `isGenerating=true` → spinner + text
- `rating !== null` → checkmark + thank you
- `rating === null && !isGenerating` → thumbs up / thumbs down buttons

No internal state. Purely controlled by parent (`AgentChatModal`).

---

### `src/components/agents/SuggestionPopup.jsx`

Modal overlay showing the Trainer's proposed behavior text in a `<textarea readOnly>`. Two buttons: Accept and Reject. Clicking the overlay background calls `onReject`. No internal state.

**`suggestion` prop** is the raw `pending_behavior` string from the backend (3–6 sentence behavioral summary written by Cohere).

---

## 10. Full Data Flow Walkthroughs

### Creating an agent with a document

```
User fills form → clicks Create
  ↓
CreateAgentModal.handleSave()
  → onSave({name, description, system_prompt, pendingFiles})
    ↓
Agents.handleSaveNew(data)
  → useAgents.addAgent(data)
      ↓
    api.createAgent(name, description, systemPrompt)
      → POST /api/my-agents/
        → router.create_agent()
          → service.create_agent()
            → INSERT INTO custom_agents
            ← {agent_id, name}
      ↓
    api.uploadAgentDocument(agent_id, file)  [for each pending file]
      → POST /api/my-agents/{id}/documents (multipart)
        → router.upload_document()
          → service.ingest_document()
            → extract_pdf_pages() or extract_docx_text()
            → chunk_text()
            → co.embed() [one batch]
            → chroma.get_or_create_collection()
            → collection.add()
            → conn.executemany(INSERT INTO knowledge_base_vectors)
            ← {filename, chunks_created, collection}
      ↓
    fetchAgents()  → GET /my-agents/ → update state
  ↓
setShowCreate(false)  → modal closes, grid shows new agent
```

---

### Sending a chat message (SSE)

```
User types → clicks Send
  ↓
ChatInput.onSend(text)
  → useAgentChat.sendMessage(text)
      ↓
    1. Append {role:'user'} + {role:'agent', streaming:true} to messages
    2. setIsLoading(true)
    3. api.streamAgentChat(agentId, chatId, text, onToken, onDone, onError)
          ↓
        fetch POST /api/my-agents/{id}/chat  body:{chat_id, message}
          → router.chat_with_agent()
            → service.stream_chat_response()
                ↓
              1. co.embed(message, "search_query")
              2. chroma.query(query_embedding, n_results=5)
              3. load_chat_history(conn, chat_id)
              4. get_next_sequence_number(conn, chat_id)
              5. insert_message(..., role='user')
              6. _build_system_prompt(agent, chunks)
              7. _to_cohere_history(history_rows)
              8. co.chat_stream(message, preamble, chat_history)
                 → for each text token:
                      yield SSE: data: {"token": "word"}
                      ↑ reader.read() ← fetch ReadableStream
                      ↑ onToken("word") called
                      ↑ messages state updated → React re-renders bubble
              9. insert_message(..., role='assistant')
              10. yield SSE: data: {"done": true, "chat_id": "...", "message_id": "..."}
                      ↑ onDone({chat_id, message_id}) called
                      ↑ setChatId(chat_id) — stored for next message
                      ↑ mark bubble streaming=false
                      ↑ setIsLoading(false)
```

---

### Rating a conversation + Trainer cycle

```
User clicks "End Conversation"
  → isDone = true → RatingBar shown

User clicks thumbs up/down
  → AgentChatModal.handleRate('positive')
      ↓
    api.rateAgentChat(agentId, chatId, 'positive')
      → POST /api/my-agents/{id}/chats/{chat_id}/rate
        → service.rate_chat()
          → UPDATE chat_history SET rating='positive', trainer_processed=false
            WHERE chat_id=... AND role='assistant' AND sequence_number=MAX(...)
    ↓
    api.getAgent(agentId)  [check for existing proposal]
      → GET /api/my-agents/{id}
        → service.get_agent() → {pending_behavior: null or "..."}
    ↓
    if pending_behavior: setPendingBehavior(text) → SuggestionPopup shown
    setIsRating(false)  → RatingBar shows "Thank you"

--- 5 minutes later ---

APScheduler fires run_trainer()
  → SELECT rated, unprocessed sessions FROM chat_history
  → _process_session(conn, co, session)
      ↓
    Load conversation messages
    Load agent.learned_behavior
    Build trainer_message:
      "User rating: positive
       User feedback: None
       Current learned behavior: None
       Conversation: USER: ... ASSISTANT: ..."
    co.chat(trainer_message, preamble=_TRAINER_PREAMBLE)
      ← "The user prefers concise responses. Avoid repetition..."
    UPDATE custom_agents SET pending_behavior='...', trainer_last_run_at=NOW()
  ↓
  UPDATE chat_history SET trainer_processed=true

--- User next opens AgentChatModal ---

AgentChatModal useEffect:
  if agent.has_pending_proposal:
    api.getAgent(agentId) → {pending_behavior: "The user prefers..."}
    setPendingBehavior("The user prefers...")
    → SuggestionPopup shown

User clicks Accept
  → api.confirmAgentBehavior(agentId)
    → service.confirm_behavior()
      → UPDATE custom_agents SET learned_behavior=pending_behavior, pending_behavior=NULL
  → setPendingBehavior(null) → popup closed

--- Next chat ---

service.stream_chat_response()
  → _build_system_prompt(agent, chunks)
    → agent.system_prompt + "\n\n## Learned behavior\nThe user prefers..."
    → this preamble is sent to Cohere on every future message
```

---

## 11. Enhancement Roadmap

### High priority (missing features)

**1. PATCH /my-agents/{agent_id} — Edit agent metadata**
- Add `UpdateAgentRequest(name?, description?, system_prompt?)` to `schemas.py`
- Add `update_agent()` to `service.py`
- Add `PATCH /{agent_id}` route to `router.py`
- Add `updateAgent()` to `api.js`
- Re-enable name/instructions fields in `EditAgentModal.jsx`

**2. Real authentication (SSO)**
- Replace `AuthContext.jsx` mock with a real OAuth/SAML flow
- After receiving the real JWT, store it in `AuthContext` state
- Update `api.js` to read the token from `AuthContext` (via a shared ref or module import) instead of `import.meta.env`
- Remove `VITE_API_TOKEN` dependency
- Remove `scripts/generate_token.py` and the test seed user from production

**3. App routing — wire all pages**
- `src/App.jsx` currently has no routes defined
- Add `<Routes>` with paths for `/`, `/agents`, `/calendar`, `/search`, `/consultation`
- Update `Sidebar.jsx` / `Header.jsx` navigation links to use `<Link>` from `react-router-dom`

**4. Conversation history persistence**
- `useAgentChat` currently resets on every modal open (no memory across sessions)
- Options: store `chat_id` in localStorage keyed by `agent_id` to resume the last conversation, OR add a `GET /my-agents/{id}/chats` endpoint to list past conversations

### Medium priority (quality improvements)

**5. Real-time Trainer notification**
- Currently: user must re-open the modal to see if a proposal appeared
- Add a polling endpoint `GET /my-agents/{id}/proposal-status` that returns just `{has_pending: bool}`
- Poll every 30 seconds in `AgentChatModal` after a rating is submitted
- Or: use WebSockets for real-time push

**6. Delete documents**
- Add `DELETE /my-agents/{agent_id}/documents/{storage_path}` to backend
- Delete the corresponding rows from `knowledge_base_vectors`
- Delete the chunks from ChromaDB collection
- Add a delete button to the doc list in `EditAgentModal`

**7. Conversation history in chat modal**
- Show a list of past conversations per agent
- Add `GET /my-agents/{agent_id}/chats` endpoint returning `[{chat_id, chat_title, created_at, rating}]`
- Let user select a past conversation to resume or read

**8. Improved chunking for Arabic**
- The current word-based chunker treats Arabic identically to English
- Arabic words are shorter on average; consider increasing `CHUNK_SIZE` for Arabic documents
- Add language detection (e.g. `langdetect`) in `ingest_document` and select chunking parameters accordingly

**9. ChromaDB graceful degradation**
- Currently: if ChromaDB is down, document upload throws a `RuntimeError` (502)
- Enhancement: when ChromaDB is unavailable, mark the document `status='pending'` and queue it for re-processing (via APScheduler or a retry endpoint)

### Lower priority (future scale)

**10. Multi-user agents (shared agents)**
- Currently: each agent is owned by one user (`user_id` FK)
- Add a `shared_with` JSONB array or a separate `agent_shares` table
- Filter `list_agents` to include both owned and shared agents

**11. Streaming from other models**
- The service hard-codes Cohere's `chat_stream` API
- Refactor `stream_chat_response` to accept a `model_provider` parameter
- Add an OpenAI-compatible streaming adapter

**12. Token cost tracking**
- `token_count` is already stored in `chat_history` for assistant messages
- Add a `GET /my-agents/{id}/stats` endpoint that aggregates token usage and conversation counts
- Display a usage dashboard in EditAgentModal

**13. Document re-indexing**
- When `learned_behavior` grows significantly, old document embeddings may no longer match the agent's evolved context
- Add a `POST /my-agents/{id}/reindex` endpoint that re-embeds all existing chunks
- Trigger automatically when `learned_behavior` is confirmed

---

*End of Codebase Guide*
