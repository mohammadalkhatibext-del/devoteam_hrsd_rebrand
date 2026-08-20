import asyncio
import sys
from pathlib import Path

# oracledb thin mode async requires SelectorEventLoop on Windows.
# Python 3.8+ defaults to ProactorEventLoop on Windows, which breaks
# mTLS socket establishment in the async connection pool.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

# Windows consoles default to cp1252, which raises UnicodeEncodeError on any
# print() carrying non-Latin-1 text — an Arabic task title, an emoji in a log
# line. Inside a request handler that exception kills the response *after* the
# 200 has been sent, so the client sees a truncated stream with no useful error.
# Force UTF-8 with lossy fallback so logging can never take a request down.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass

# Ensure the backend/ directory is on sys.path so all module imports work
# regardless of which directory uvicorn is launched from or how PYTHONPATH is set.
_backend_dir = Path(__file__).resolve().parent
if str(_backend_dir) not in sys.path:
    sys.path.insert(0, str(_backend_dir))

from dotenv import load_dotenv  # noqa: E402

# Resolve .env from the project root regardless of where uvicorn is launched from
_env_path = _backend_dir.parent / ".env"
load_dotenv(dotenv_path=_env_path, override=True)

from fastapi import FastAPI  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402

# ── Routers ───────────────────────────────────────────────────────────────────
#
#  Domain              Router file                        Owner
#  ─────────────────── ────────────────────────────────── ──────────────
#  Auth (shared)       routers/auth.py                    Senior
#  RAG Assistant       rag_assistant/router.py            Engineer 2
#                      rag_assistant/documents_router.py  Engineer 2
#  AI Scheduler        ai_scheduler/router.py             Engineer 1
#  My Agents           my_agents/router.py                Engineer 3
#
# ── Services (one per domain) ─────────────────────────────────────────────────
#
#  Domain              Service file                       Description
#  ─────────────────── ────────────────────────────────── ──────────────────────────────
#  RAG Assistant       rag_assistant/service.py           RAG pipeline logic
#  RAG Assistant       rag_assistant/cohere_service.py    Cohere SDK wrapper
#  AI Scheduler        ai_scheduler/service.py            Scheduling and calendar AI
#  My Agents           my_agents/service.py               Orchestrator and agent logic
#
# ── Shared Infrastructure ─────────────────────────────────────────────────────
#
#  core/config.py          Settings loaded from .env
#  core/security.py        JWT creation and verification
#  db/database.py          OCI connection pool
#  db/models.py            ORM / data models
#  db/vector_store.py      Vector insert and search
#
# ─────────────────────────────────────────────────────────────────────────────

# All imports are resolved against the backend/ directory, which is forced
# onto sys.path above. Do NOT mix in `from backend.X import …` — that style
# only works when uvicorn is launched from the project root, while the
# sys.path-relative form works regardless of launch directory.
from routers import auth  # noqa: E402
from chat_history import chat_history as chat_history_router  # noqa: E402
from chat_history import title_generation as title_generation_router  # noqa: E402
from rag_assistant import router as rag_router, documents_router as rag_docs_router  # noqa: E402
# Calendar & Scheduling module disabled for the client live version (develop_v11).
# The /schedulingagent backend is not mounted; re-enable these imports + the
# include_router calls below to restore it. The ai_scheduler package is retained.
# from ai_scheduler.api import router as scheduler_router  # noqa: E402
# from ai_scheduler import api as scheduler_api  # noqa: E402
from tasks_manager.api import router as tasks_manager_router  # noqa: E402
from routers import tasks as tasks_router  # noqa: E402
from my_agents import router as agents_router  # noqa: E402
from orchestrator import router as orchestrator_router  # noqa: E402
from db.pool import init_pool, close_pool  # noqa: E402

app = FastAPI(title="AI Executive Office")


@app.on_event("startup")
async def startup() -> None:
    await init_pool()


@app.on_event("shutdown")
async def shutdown() -> None:
    await close_pool()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(chat_history_router.router)
app.include_router(title_generation_router.router)
app.include_router(rag_router.router)
app.include_router(rag_docs_router.router)
# Calendar & Scheduling endpoints disabled for the client live version (develop_v11).
# app.include_router(scheduler_router)
# app.include_router(scheduler_api.router)
app.include_router(tasks_manager_router)
app.include_router(tasks_router.router)
app.include_router(agents_router.router)
app.include_router(orchestrator_router.router)
