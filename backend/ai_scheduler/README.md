# Calendar & Scheduling — AI Scheduler

Natural-language calendar management for Microsoft Outlook / Microsoft 365, powered by the Cohere LLM, LangGraph ReAct agent, and Microsoft Graph API.

---

## What It Does

The scheduling agent accepts plain-language requests — "Schedule a meeting with Ahmed tomorrow at 10am" — and executes calendar operations through the Microsoft Graph API. It asks for confirmation only before destructive delete operations (Human-in-the-Loop). Create and update operations execute immediately once required details are present.

When Microsoft credentials are not configured, the agent runs in **mock mode** and simulates calendar responses without touching any real calendar.

---

## Module Layout

```
backend/ai_scheduler/
├── api.py                      # FastAPI router — mounted at /schedulingagent prefix
├── service.py                  # run_agent(), ConversationMemory (Oracle-backed)
├── router.py                   # LangGraph ReAct loop, tool definitions, system prompt
├── cohere_service_scheduler.py # CohereLLM adapter + GraphCalendarClient (real + mock)
├── config.py                   # Azure credentials, user email, timezone, contacts
├── config.example.py           # Template — copy to config.py and fill in values
└── memory/
    └── memory.json             # Legacy file — no longer used; chat history is in Oracle
```

---

## Architecture

```
POST /schedulingagent/api/chat
        │
        ▼
   service.py  (run_agent)
        │
        ▼
   router.py  (LangGraph ReAct loop)
        │
        ├── CohereLLM         (command-r-08-2024 via cohere_service_scheduler.py)
        └── GraphCalendarClient
                ├── Real mode   → Microsoft Graph API (requires Azure App Registration)
                └── Mock mode   → local simulation (no credentials needed)
```

**Human-in-the-Loop:** Before any write operation (create / update / delete), the agent states what it intends to do and waits for explicit user confirmation. The `chat_id` in the request must be carried across turns so the confirmation is attributed to the right pending action.

---

## API

All routes are prefixed with `/schedulingagent`. The Vite dev proxy forwards `/schedulingagent` requests to `http://localhost:8000` with no path rewrite.

### Chat

| Method | Path | Description |
|---|---|---|
| `POST` | `/schedulingagent/api/chat` | Send a message — returns `{ status, data: { reply, chat_id } }` |
| `POST` | `/schedulingagent/api/clear-memory` | Clear the agent's conversation memory |

**Request:**
```json
{ "message": "What meetings do I have tomorrow?", "chat_id": null }
```

Pass `chat_id: null` on the first turn. Echo the returned `chat_id` on subsequent turns — this is required for the HitL confirmation flow.

**Response:**
```json
{
  "status": "success",
  "data": {
    "reply":   "You have two meetings tomorrow: ...",
    "chat_id": "uuid"
  }
}
```

### Calendar Events (Direct — bypasses LLM)

| Method | Path | Description |
|---|---|---|
| `GET` | `/schedulingagent/api/events` | List events (`?start=ISO&end=ISO`) |
| `POST` | `/schedulingagent/calendar/events` | Create an event |
| `PATCH` | `/schedulingagent/calendar/events/{id}` | Update an event |
| `DELETE` | `/schedulingagent/calendar/events/{id}` | Delete an event |

These are used by the Calendar page's `useCalendar` hook to display real calendar data without going through the chat agent.

---

## Configuration

### Mock mode (default — no setup needed)

The agent runs in mock mode automatically when `MS_CLIENT_ID` is not set in `config.py`. Mock responses look realistic but do not touch any real calendar.

### Real Microsoft Graph mode

1. Register an app in Azure Active Directory with `Calendars.ReadWrite` permission
2. Copy `config.example.py` to `config.py` and fill in:

```python
MS_CLIENT_ID     = "your-azure-app-client-id"
MS_TENANT_ID     = "your-tenant-id"
MS_CLIENT_SECRET = "your-client-secret"   # or use device code flow
USER_EMAIL       = "ceo@example.com"
USER_TIMEZONE    = "Asia/Riyadh"
```

3. On first run, authenticate via Device Code Flow — the agent prints a URL and code to paste in a browser. The token is cached in `ms_token_cache.json` (gitignored).

---

## Environment Variables

The scheduler reads credentials from `config.py` (not `.env`). The only shared env var it uses is:

| Variable | Description |
|---|---|
| `COHERE_API_KEY` | Read from `.env` via `os.getenv()` — falls back to `config.py` if set there |

The model is configurable via `COHERE_SCHEDULER_MODEL` env var (defaults to `command-r-08-2024`).

---

## Integration into Main App

`api.py` exposes a `router` (FastAPI `APIRouter`) with the `/schedulingagent` prefix. It is mounted in `backend/main.py`:

```python
from ai_scheduler.api import router as scheduler_router
app.include_router(scheduler_router)
```

**Note:** `router.py` in this module is the LangGraph agent, **not** a FastAPI router. The FastAPI router is in `api.py`.

---

## Frontend Connection

- `src/hooks/useSchedulerChat.js` — sends chat messages to `POST /schedulingagent/api/chat`, carries `chatIdRef` for HitL continuity; conversation history is persisted server-side in the `chat_history` table (`agent_type = 'scheduler'`)
- `src/hooks/useCalendar.js` — fetches events via `GET /schedulingagent/api/events` and manages add/delete with optimistic updates
- `src/components/calendar/CalendarChatBubble.jsx` — floating chat bubble on the Calendar page

---

## Security Notes

- `ms_token_cache.json` is gitignored — never commit it
- `config.py` contains credentials — never commit it (only `config.example.py` is committed)
- In production, credentials should come from environment variables or a secret manager, not a config file
