# Devoteam AI Executive Office

A multi-agent AI assistant for executives and their teams. The platform provides four AI-powered capabilities through an English-language interface.

---

## Agents

### AI Assistant
The main chat interface. Routes every message through an **Orchestrator** that classifies the intent and either answers in-chat or hands off to the right specialist via a one-click redirect.

- General work questions → General agent answers in chat (Cohere)
- **Quick chat with a document** → drag-drop a PDF/DOCX onto the AI Assistant; the file's text is injected into the LLM context for the current chat only. The file is **not stored** anywhere — it leaves the server as soon as the response is generated.
- Document-content questions **without** an attached file → orchestrator replies with a redirect button to the Consultation Agent (RAG, persistent + indexed)
- Calendar / scheduling requests → orchestrator replies with a redirect button to the Calendar & Scheduling agent

> **Two upload paths, two purposes.** Files dropped on the **AI Assistant** are ephemeral and used as in-chat context only — perfect for ad-hoc questions about a single document. Files uploaded through the **Consultation Agent** are persisted to OCI, indexed in Oracle's vector store, and become reusable knowledge with page-level citations and RBAC scoping.

### Consultation Agent
Ask questions about uploaded policy documents, reports, and other PDFs. Answers are grounded in the retrieved document chunks with page-level citations.

### Calendar & Scheduling
Natural-language calendar management connected to Microsoft Outlook / Microsoft 365 via the Graph API. The agent asks for confirmation before creating, updating, or deleting any event (Human-in-the-Loop). Runs in mock mode when Microsoft credentials are not configured.

### My Agents
Create custom AI agents with their own persona, knowledge base, and learned behavior. Each agent improves over time: after you rate a conversation, a Trainer runs immediately, synthesises a behavioral summary, and proposes it for your approval.

---

## Tech Stack

| Layer | Technology |
|---|---|
| Frontend | React 18 + Vite 7, CSS Modules, React Router |
| Backend | FastAPI (Python 3.12), python-oracledb (thin mode) |
| AI / LLM | Cohere — `command-a-03-2025` (chat/RAG/orchestrator), `embed-v4.0` (embeddings, 1536 dims) |
| Vector Store | Oracle 23ai native `VECTOR(1536, FLOAT32)` with HNSW index |
| Database | Oracle Autonomous Database 23ai (Always Free tier) |
| Object Storage | OCI Object Storage (bucket: `hrsd-ai-documents`, region: `me-jeddah-1`) |
| Orchestration | LangGraph ReAct agent (scheduling), Cohere intent classifier (orchestrator) |
| Auth | JWT HS256 (backend) + mock UI gate (frontend) |
| Calendar | Microsoft Graph API + MSAL OAuth |

> **Migration note:** This project was migrated from PostgreSQL + ChromaDB to Oracle 23ai + OCI Object Storage to match the production client environment. ChromaDB and asyncpg have been fully removed.

---

## Project Structure

```
hrsd-ai-executive-office/
├── backend/
│   ├── main.py                        # FastAPI app — registers all routers
│   ├── auth/                          # JWT dependency (get_current_user)
│   ├── db/                            # oracledb async pool + query helpers
│   ├── routers/                       # Auth router
│   ├── chunker/                       # Unified chunking / embedding service
│   │   ├── embed.py                   #   Cohere embed-v4.0 — single source of truth
│   │   ├── extract.py                 #   PDF + DOCX extraction (RAG and Agent strategies)
│   │   ├── chunk.py                   #   chunk_for_rag() + chunk_for_agent()
│   │   ├── ingest.py                  #   Full pipelines + OCI upload + async queue helpers
│   │   ├── worker.py                  #   Polls ingest_queue, processes pending jobs
│   │   └── main.py                    #   Docker entrypoint for chunker container
│   ├── orchestrator/                  # AI Assistant — intent classifier + routing
│   ├── rag_assistant/                 # Consultation Agent — RAG pipeline
│   ├── ai_scheduler/                  # Calendar & Scheduling — LangGraph + Graph API
│   └── my_agents/                     # My Agents — custom agents
│       └── trainer/
│           ├── worker.py              #   Behavioral synthesis (Cohere)
│           └── main.py                #   Docker entrypoint for trainer container
├── src/                               # Vite + React frontend
├── Dockerfile.frontend                # nginx + built Vite assets
├── Dockerfile.backend                 # FastAPI API server
├── Dockerfile.chunker                 # Document chunker/indexer worker
├── Dockerfile.trainer                 # Agent trainer worker
├── build_spec.yaml                    # OCI DevOps build pipeline — builds all 4 images
├── nginx.conf                         # nginx config for frontend container
├── schema_oracle.sql                  # Oracle 23ai schema (current)
├── scripts/
│   ├── generate_token.py              # Generate test JWT
│   └── cleanup_vectors_and_storage.py # Wipe Oracle chunks + OCI bucket for fresh testing
├── scripts/migrations/
│   ├── 2026-04-22_seed_test_users.sql
│   └── 2026-05-03_add_ingest_queue.sql  # Queue table for async chunker worker
├── vite.config.js                     # Dev proxy: /api → :8000
├── requirements.txt
├── .env                               # Backend secrets (never commit)
└── .env.local                         # Frontend dev token (never commit)
```

---

## Getting Started

The database (Oracle 23ai) and object storage (OCI) are **shared and already running in the cloud**. Everyone on the team connects to the same instance — this is intentional for a PoC so you can test the full collaborative flow together (shared agents, shared knowledge base, shared calendar data).

There are two paths depending on your role:

---

### Path A — Joining the team (existing infrastructure)

This is the path for every developer after the first setup. The database already exists and the schema is already applied. You just need the credentials and wallet.

**What to get from the team lead (shared privately — never via the repo):**
- The Oracle wallet zip file
- The `.env` file with all credentials pre-filled

**Step 1 — Clone and install**

```bash
# Backend
python -m venv venv
venv\Scripts\pip install -r requirements.txt   # Windows
# source venv/bin/activate && pip install -r requirements.txt  # macOS/Linux

# Frontend
npm install
```

**Step 2 — Set up the Oracle wallet**

1. Extract the wallet zip to a stable directory on your machine (e.g., `C:/Oracle/Wallet_hrsdaidev/`)
2. Open `sqlnet.ora` inside that directory and update the `DIRECTORY` path to match **your** machine's absolute path:
   ```
   WALLET_LOCATION = (SOURCE = (METHOD = file) (METHOD_DATA = (DIRECTORY="C:/Oracle/Wallet_hrsdaidev")))
   SSL_SERVER_DN_MATCH=yes
   ```
3. In the `.env` file you received, update `ORACLE_WALLET_DIR` to point to the same directory:
   ```
   ORACLE_WALLET_DIR=C:/Oracle/Wallet_hrsdaidev
   ```

> The wallet path in `sqlnet.ora` and `ORACLE_WALLET_DIR` in `.env` must both point to the same folder on your machine. Everything else in `.env` stays as-is.

**Step 3 — Set up OCI access**

The team shares one OCI tenancy and bucket. Each developer needs their own API key (OCI does not allow sharing private keys).

Ask the team lead to add you as an OCI user, or have them generate an API key on your behalf:

1. In OCI Console → **Identity → Users → your user → API Keys → Add API Key**
2. Download the private key `.pem` file, save it to `C:/Users/<you>/.oci/oci_api_key.pem`
3. Create `C:/Users/<you>/.oci/config`:
   ```ini
   [DEFAULT]
   user=ocid1.user.oc1..<your-user-ocid>
   fingerprint=<shown after key upload>
   tenancy=ocid1.tenancy.oc1..<tenancy-ocid>
   region=me-jeddah-1
   key_file=C:/Users/<you>/.oci/oci_api_key.pem
   ```
4. In `.env`, update `OCI_CONFIG_FILE` to point to this file:
   ```
   OCI_CONFIG_FILE=C:/Users/<you>/.oci/config
   ```

> The `user`, `fingerprint`, `tenancy` values come from the key dialog in OCI Console after uploading the key. The `tenancy` OCID is shared across the team — ask the team lead for it.

**Step 4 — Generate your frontend token**

```bash
venv\Scripts\python scripts\generate_token.py
```

Copy the output into `.env.local` (create this file at the project root):
```
VITE_API_TOKEN=<token>
```

**Step 5 — Run**

```bash
# Terminal 1 — backend
venv\Scripts\uvicorn backend.main:app --reload

# Terminal 2 — frontend
npm run dev
# Opens at http://localhost:3000
```

Log in with any seeded user — e.g. `user1` / `Password1!` (or click **Sign in with SSO** for one-click login). Full API docs at `http://localhost:8000/docs`.

> **Windows note:** `backend/main.py` switches asyncio to `WindowsSelectorEventLoopPolicy` on startup. The default `ProactorEventLoop` on Python 3.8+ breaks `python-oracledb` thin-mode mTLS in async pools — symptom is `DPY-6000: Listener refused connection`. The fix is already in `main.py`; just don't remove it.

---

### Path B — First-time infrastructure setup (team lead only)

This section is only relevant if you are setting up the Oracle Cloud environment from scratch. If the database already exists, skip to Path A.

**Prerequisites:** Oracle Cloud account (Always Free tier), OCI tenancy created.

**1. Create the Oracle Autonomous Database**

Oracle Cloud Console → Autonomous Database → Create → choose:
- Workload: Transaction Processing (OLTP)
- Always Free: enabled
- DB name: e.g. `hrsdaidev`
- DB username / password: e.g. `hrsdapp` / your password

**2. Download the wallet**

Autonomous Database → your DB → Database connection → Download wallet. Set a wallet password, save the zip.

Extract to `C:/Oracle/Wallet_hrsdaidev/`. Edit `sqlnet.ora` to set the absolute `DIRECTORY` path (see Path A, Step 2).

**3. Apply the schema**

Log in to **Database Actions → SQL** as `hrsdapp` and run the full contents of `schema_oracle.sql`. This creates all tables, the `VECTOR(1536, FLOAT32)` column, and the HNSW index. Run it only once — re-running will fail on existing objects.

Seeded test users (from `scripts/migrations/2026-04-22_seed_test_users.sql`):

| Username | Password | Role |
|---|---|---|
| `user1` | `Password1!` | user |
| `user2` | `Password2!` | user |
| … | … | … |
| `user10` | `Password10!` | user |

Run the seed migration once after the schema to create these users.

**4. Create the OCI Object Storage bucket**

OCI Console → Object Storage → Create Bucket → name it `hrsd-ai-documents`, region `me-jeddah-1`.

**5. Set up your OCI API key**

Identity → Users → your user → API Keys → Add API Key. Follow Path A Step 3 for your own machine.

**6. Fill in `.env`**

```env
# Oracle Autonomous Database
ORACLE_USER=hrsdapp
ORACLE_PASSWORD='<db-password>'              # always single-quote — see note below
ORACLE_DSN=hrsdaidev_tp                      # use _tp for OLTP apps; _medium can hit session limits on Always Free
ORACLE_WALLET_DIR=C:/Oracle/Wallet_hrsdaidev
ORACLE_WALLET_PASSWORD='<wallet-password>'   # always single-quote — see note below

# OCI Object Storage
OCI_NAMESPACE=<tenancy-object-storage-namespace>   # found in OCI Console → Tenancy details
OCI_BUCKET_NAME=hrsd-ai-documents
OCI_CONFIG_FILE=C:/Users/<you>/.oci/config

# Cohere
COHERE_API_KEY=<key>
COHERE_MODEL=command-a-03-2025
COHERE_EMBED_MODEL=embed-v4.0

# Auth
JWT_SECRET_KEY=dev-secret-change-in-production
JWT_ALGORITHM=HS256
```

> **Always wrap passwords in single quotes.** `python-dotenv` interprets `$` as variable interpolation (`$$` → `$`) and may treat `#` as a comment. A password like `Devo_2026$$##` written unquoted gets silently mangled into `Devo_2026$`, and Oracle then rejects the connection with a misleading `DPY-6000: Listener refused connection` error. Single quotes disable both behaviours and pass the password through literally.

> **If you previously exported any `ORACLE_*` variable in your shell or as a Windows user env var, clear it.** The backend now calls `load_dotenv(override=True)`, so the `.env` always wins — but only inside the Python process. A stale `ORACLE_DSN=hrsdaidev_medium` left in your shell will still confuse standalone scripts. On Windows: `setx ORACLE_DSN ""` (takes effect in new terminals).

Share the wallet zip and this `.env` file with the team privately (Slack DM, shared drive). Each person updates the two machine-specific paths (`ORACLE_WALLET_DIR`, `OCI_CONFIG_FILE`) for their own machine.

---

## API Endpoints

| Domain | Prefix | Docs |
|---|---|---|
| AI Assistant | `/orchestrator/` | `backend/orchestrator/README.md` |
| Consultation Agent | `/rag-assistant/` | `backend/rag_assistant/README.md` |
| Calendar & Scheduling | `/schedulingagent/` | `backend/ai_scheduler/README.md` |
| My Agents | `/my-agents/` | `backend/my_agents/README.md` |
| Chat History | `/chat-history/` | GET/DELETE threads — per-user, DB-backed |
| Auth | `/auth/` | `POST /auth/login`, `GET /auth/me` |

---

## Database Schema

Five active tables (defined in `schema_oracle.sql` + migrations):

| Table | Used by |
|---|---|
| `users` | All modules — JWT auth resolves to a `user_id` |
| `custom_agents` | My Agents — one row per agent |
| `chat_history` | All agents — one row per message (AI Assistant, Scheduler, My Agents) |
| `knowledge_base_vectors` | My Agents + Consultation Agent — one row per document chunk, includes `VECTOR(1536, FLOAT32)` embedding |
| `ingest_queue` | Chunker worker — pending document ingestion jobs (created by `2026-05-03_add_ingest_queue.sql`) |

Vector similarity search uses Oracle 23ai's native `VECTOR_DISTANCE(embedding, :query_vec, COSINE)` — no separate vector database required.

---

## Key Design Decisions

- **Oracle 23ai for everything** — relational tables and vector embeddings live in the same database; `VECTOR_DISTANCE()` queries replace ChromaDB entirely
- **OCI Object Storage for documents** — PDF/DOCX files are stored under `rag/{scope}/{uploader_id}/{uuid}/{filename}` and `agents/{uploader_id}/{agent_id}/{uuid}/{filename}`; Oracle stores metadata and vectors
- **Unified chunker package** — all document extraction, chunking, and embedding lives in `backend/chunker/`. RAG uses a character-based recursive chunker (500 chars, Arabic-aware); Agents use a word-based sliding-window chunker (400 words). Both share Cohere `embed-v4.0`
- **Async ingest mode** — set `ASYNC_INGEST=true` to have uploads enqueue into `ingest_queue` (returns 202 immediately) and have the chunker worker container process them. Default `false` processes synchronously — no worker needed for development
- **Four Docker images** — frontend (nginx), backend (FastAPI), chunker (worker), trainer (worker). Built and pushed by OCI DevOps via `build_spec.yaml`
- **Single embedding model** — Cohere `embed-v4.0` (1536 dimensions) across all modules
- **Trainer worker** — behavioral learning runs as a polling worker (`my_agents/trainer/main.py`) in its own container in production; in development it runs inline as a FastAPI `BackgroundTask`
- **HitL confirmation** — the scheduler always confirms with the user before any calendar write
- **Orchestrator: in-chat answer or redirect, never silent dispatch** — the AI Assistant Orchestrator answers from the LLM directly (with optional in-chat document attachments) or returns a `redirect_to` payload that the frontend uses to navigate to the Consultation Agent or Scheduler. Quick-chat document uploads (`POST /orchestrator/extract`) return extracted text only and are **never persisted** server-side; the frontend echoes the text back as `attachments` on every turn until the user starts a new chat. Redirect bubbles re-render correctly when an old thread is reopened because each message's `action_type` (`redirect:rag` / `redirect:scheduler`) is round-tripped from `chat_history`
- **Soft deletes** — `is_active = 0` preserves all history (Oracle uses `NUMBER(1,0)` for boolean)
- **Raw oracledb** — no ORM; all SQL is explicit for performance and transparency
- **python-oracledb thin mode** — no Oracle Instant Client or native libraries required
- **JWT from env** — `VITE_API_TOKEN` in `.env.local` for frontend dev; production will use real SSO
- **Resumable chat across navigation** — every streaming endpoint runs generation in a detached `asyncio` task with its own pool connection (`bg_conn.autocommit=True`), so the assistant message is persisted to Oracle even when the SSE client disconnects mid-stream. The frontend hooks then poll `/chat-history/threads/{id}` after navigating back to a thread whose localStorage copy has only the user message, and hydrate as soon as the assistant row lands

---

## Docker & CI/CD

> **Full deployment guide:** See [`DEPLOYMENT.md`](DEPLOYMENT.md) for the complete step-by-step OCI DevOps setup, VM configuration, and troubleshooting reference.

The project builds four Docker images via OCI DevOps (`build_spec.yaml`).

| Image | Dockerfile | What it runs |
|---|---|---|
| `hrsd-frontend` | `Dockerfile.frontend` | nginx serving the built Vite app |
| `hrsd-backend` | `Dockerfile.backend` | FastAPI API server (`uvicorn`) |
| `hrsd-chunker` | `Dockerfile.chunker` | Document chunker/indexer worker |
| `hrsd-trainer` | `Dockerfile.trainer` | Agent trainer worker |

**Environment variable for async ingest:**

| Variable | Default | Description |
|---|---|---|
| `ASYNC_INGEST` | `false` | Set to `true` in production — uploads enqueue into `ingest_queue`; chunker container processes them asynchronously |

**Building locally (one image):**
```bash
docker build -f Dockerfile.backend -t hrsd-backend .
docker run --env-file .env hrsd-backend
```

**Reset vectors and storage for fresh testing:**
```bash
venv/Scripts/python scripts/cleanup_vectors_and_storage.py
# Options: --db-only  (Oracle only) / --oci-only  (bucket only)
```

---

## Microsoft Calendar Setup (Optional)

The scheduler works in mock mode by default. To connect to a real Outlook calendar:

1. Register an Azure AD app with `Calendars.ReadWrite` permission
2. Copy `backend/ai_scheduler/config.example.py` to `config.py` and fill in credentials

See `backend/ai_scheduler/README.md` for full instructions.
