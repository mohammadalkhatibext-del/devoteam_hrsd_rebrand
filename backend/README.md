# Backend — FastAPI Application

The Devoteam AI Executive Office backend is a **FastAPI** application (Python 3.12) that powers all four AI capabilities. It exposes a single HTTP API consumed by the React frontend.

---

## Directory Layout

```
backend/
├── main.py                          # App entry — registers all routers, manages DB pool lifecycle
├── auth/
│   └── dependencies.py              # get_current_user — JWT Bearer dependency injected into all protected routes
├── core/
│   ├── config.py                    # Settings loaded from .env
│   └── security.py                  # JWT creation and verification (python-jose, HS256)
├── db/
│   └── pool.py                      # oracledb async pool — init_pool() / close_pool() / get_db() / fetchall / fetchone / execute
├── routers/
│   └── auth.py                      # Auth router stub (awaiting SSO integration)
├── orchestrator/                    # AI Assistant — intent classification + agent routing
│   ├── router.py                    # POST /orchestrator/chat
│   ├── service.py
│   └── README.md
├── rag_assistant/                   # Consultation Agent — RAG pipeline
│   ├── router.py                    # POST /rag-assistant/query
│   ├── documents_router.py          # POST/GET /rag-assistant/documents
│   ├── service.py
│   ├── config.py
│   ├── embeddings/
│   ├── preprocessing/
│   ├── rag/
│   ├── vector_db/
│   └── README.md
├── ai_scheduler/                    # Calendar & Scheduling — LangGraph + Microsoft Graph
│   ├── api.py                       # FastAPI router — mounted at /schedulingagent
│   ├── service.py
│   ├── router.py                    # LangGraph ReAct agent (NOT a FastAPI router)
│   ├── cohere_service_scheduler.py
│   ├── config.py                    # Azure credentials (gitignored — copy config.example.py)
│   ├── config.example.py
│   ├── memory/
│   └── README.md
└── my_agents/                       # My Agents — custom agents with learned behavior
    ├── router.py                    # 11 endpoints
    ├── service.py
    ├── schemas.py
    ├── trainer/worker.py            # Inline behavioral trainer (BackgroundTask)
    ├── utils/
    └── README.md
```

---

## Domains & Routers

| Domain | Router file | URL prefix | Docs |
|---|---|---|---|
| AI Assistant | `orchestrator/router.py` | `/orchestrator` | `orchestrator/README.md` |
| Consultation Agent | `rag_assistant/router.py` | `/rag-assistant` | `rag_assistant/README.md` |
| Consultation Agent (docs) | `rag_assistant/documents_router.py` | `/rag-assistant` | `rag_assistant/README.md` |
| Calendar & Scheduling | `ai_scheduler/api.py` | `/schedulingagent` | `ai_scheduler/README.md` |
| My Agents | `my_agents/router.py` | `/my-agents` | `my_agents/README.md` |
| Auth | `routers/auth.py` | `/auth` | stub — SSO pending |

All routes (except auth) are protected with JWT Bearer auth via the `get_current_user` dependency in `auth/dependencies.py`.

Full interactive API docs: `http://localhost:8000/docs`

---

## Shared Infrastructure

### `db/pool.py` — oracledb Connection Pool

```python
from db.pool import get_db             # FastAPI dependency — yields a connection
from db.pool import init_pool, close_pool  # called in main.py startup/shutdown
from db.pool import fetchall, fetchone, execute  # query helpers
```

**Critical import rule:** Always use `from db.pool import ...` — **never** `from backend.db.pool import ...`. The `backend.` prefix creates a second module object and breaks the singleton pool.

**Background task rule:** Never `from db.pool import db_pool` in background task code — it binds `None` at import time. Use `import db.pool as _db_pool_module` and access `_db_pool_module.db_pool.acquire()` at call time.

**Autocommit rule:** Pool connections acquired directly via `db_pool.acquire()` (outside of `get_db()`) default to `autocommit = False`. Set `conn.autocommit = True` immediately after acquiring or writes will be silently rolled back when the connection returns to the pool.

### `auth/dependencies.py` — JWT Guard

```python
from auth.dependencies import get_current_user

@router.post("/endpoint")
async def my_endpoint(current_user: dict = Depends(get_current_user)):
    user_id = current_user["user_id"]
```

The dependency verifies the `Authorization: Bearer <token>` header, decodes the JWT (HS256, secret from `JWT_SECRET_KEY` env var), and returns the user dict. Raises HTTP 401 on failure.

### `core/security.py` — Token Utilities

JWT creation and verification used by both the auth router and the `get_current_user` dependency.

---

## Environment Variables

All loaded from `.env` at the project root via `python-dotenv` in `main.py`.

| Variable | Required | Description |
|---|---|---|
| `ORACLE_USER` | Yes | Oracle DB username (e.g. `hrsdapp`) |
| `ORACLE_PASSWORD` | Yes | Oracle DB password — always single-quote in `.env` |
| `ORACLE_DSN` | Yes | Oracle DSN alias (e.g. `hrsdaidev_tp`) |
| `ORACLE_WALLET_DIR` | Yes | Absolute path to the extracted wallet directory |
| `ORACLE_WALLET_PASSWORD` | Yes | Wallet password — always single-quote in `.env` |
| `OCI_NAMESPACE` | Yes | OCI tenancy object-storage namespace |
| `OCI_BUCKET_NAME` | Yes | OCI bucket name (e.g. `hrsd-ai-documents`) |
| `OCI_CONFIG_FILE` | Yes | Absolute path to `~/.oci/config` |
| `COHERE_API_KEY` | Yes | Cohere API key |
| `COHERE_MODEL` | No | Chat model (default: `command-r-08-2024`) |
| `COHERE_EMBED_MODEL` | No | Embedding model (default: `embed-v4.0`) |
| `JWT_SECRET_KEY` | Yes | HS256 signing secret |
| `JWT_ALGORITHM` | No | JWT algorithm (default: `HS256`) |
| `CHUNK_SIZE` | No | Chunk size for document ingestion (default: `400`) |
| `CHUNK_OVERLAP` | No | Chunk overlap (default: `50`) |

---

## Starting the Backend

```bash
# From project root
venv\Scripts\uvicorn backend.main:app --reload
```

`main.py` inserts `backend/` into `sys.path` at startup — no `PYTHONPATH` configuration needed.

The server starts at `http://localhost:8000`. The frontend Vite dev proxy routes all API traffic here.

---

## Database

Oracle 23ai schema is defined in `schema_oracle.sql` at the project root. Apply it once in **Database Actions → SQL** logged in as the app user (`hrsdapp`).

| Table | Used by |
|---|---|
| `users` | All modules — JWT resolves to `user_id` |
| `custom_agents` | My Agents — one row per agent |
| `chat_history` | All agents — one row per message (AI Assistant, Scheduler, My Agents) |
| `knowledge_base_vectors` | My Agents + Consultation Agent — one row per document chunk with `VECTOR(1536, FLOAT32)` embedding |

Vector similarity search uses Oracle 23ai's native `VECTOR_DISTANCE(embedding, :query_vec, COSINE)` — no separate vector database required. ChromaDB has been fully removed.

---

## Key Design Decisions

- **No ORM** — all DB access is raw oracledb (python-oracledb thin mode) for performance and transparency
- **Oracle 23ai for everything** — relational tables and vector embeddings in one DB; `VECTOR_DISTANCE()` replaces ChromaDB
- **OCI Object Storage for documents** — PDF/DOCX files in OCI bucket; Oracle stores metadata and vectors
- **Soft deletes** — `is_active = 0` preserves history; `NUMBER(1,0)` for booleans (`0`/`1`)
- **SSE over WebSocket** — unidirectional streaming; no server-side reconnect logic
- **Inline Trainer** — runs as a `BackgroundTask` immediately after rating, not on a timer
- **DB-backed chat history** — AI Assistant and Scheduler threads are persisted to `chat_history` (agent_type `general` / `scheduler`); Consultation still uses localStorage
