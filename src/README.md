# Frontend — React + Vite

The Devoteam AI Executive Office frontend is a English-language single-page application built with **React 18** and **Vite 5**. All backend communication goes through a central API client and a set of domain-specific hooks.

---

## Directory Layout

```
src/
├── main.jsx                         # App entry — AuthProvider, LanguageProvider, BrowserRouter
├── App.jsx                          # Route definitions + shared layout (Header, Sidebar)
│
├── pages/                           # One component per route
│   ├── Home.jsx                     # AI Assistant  → POST /orchestrator/chat
│   ├── ConsultationAgent.jsx        # Consultation  → POST /rag-assistant/query
│   ├── Calendar.jsx                 # Scheduling    → /schedulingagent/api/*
│   ├── Agents.jsx                   # My Agents     → /my-agents/*
│   ├── Login.jsx                    # Auth gate (mock)
│   └── Search.jsx                   # Search page (not yet wired to backend)
│
├── components/
│   ├── chat/
│   │   ├── ChatMessages.jsx         # Renders message list
│   │   ├── ChatInput.jsx            # Text input + send button
│   │   └── MessageBubble.jsx        # Single message — markdown, sources, streaming
│   ├── agents/
│   │   ├── AgentCard.jsx            # Card with name, learned behavior snippet, actions
│   │   ├── CreateAgentModal.jsx     # Create agent + queue document uploads
│   │   ├── EditAgentModal.jsx       # Edit metadata + manage knowledge documents
│   │   ├── AgentChatModal.jsx       # SSE chat, rating, behavior confirm/reject
│   │   ├── RatingBar.jsx            # Thumbs up/down after conversation ends
│   │   └── SuggestionPopup.jsx      # Trainer proposal — accept or reject
│   ├── calendar/
│   │   └── CalendarChatBubble.jsx   # Floating scheduler chat on Calendar page
│   ├── consultation/
│   │   └── ConsultationUploadModal.jsx  # Upload PDFs to RAG knowledge base
│   └── layout/
│       ├── Header.jsx               # Top bar — logo, language toggle
│       └── Sidebar.jsx              # Nav + chat history list
│
├── hooks/
│   ├── useOrchestratorChat.js       # AI Assistant chat (Home page)
│   ├── useSchedulerChat.js          # Scheduler chat (Calendar page bubble)
│   ├── useRagChat.js                # RAG chat (Consultation Agent page)
│   ├── useAgents.js                 # My Agents CRUD
│   ├── useAgentChat.js              # SSE streaming chat for a single agent
│   ├── useCalendar.js               # Calendar events — fetch, add, delete
│   ├── useChat.js                   # Legacy hook (not used by main pages)
│   └── useFeedback.js               # Feedback utilities
│
├── services/
│   ├── api.js                       # Central API client — all fetch calls
│   └── chatHistory.js               # localStorage persistence for sidebar history
│
├── context/
│   ├── AuthContext.jsx              # UI login gate (mock — test/12345)
│   └── LanguageContext.jsx          # AR/EN language + i18n strings
│
└── app/
    ├── globals.css                  # Design tokens, base styles, animations
    ├── page.module.css              # Home / AI Assistant page styles
    ├── consultation-agent/
    │   └── page.module.css          # Consultation Agent page styles
    └── agents/
        └── page.module.css          # My Agents page + modal styles
```

---

## Routes

| URL | Page | Backend |
|---|---|---|
| `/` | AI Assistant | `POST /orchestrator/chat` |
| `/consultation` | Consultation Agent | `POST /rag-assistant/query` |
| `/calendar` | Calendar & Scheduling | `/schedulingagent/api/*` |
| `/agents` | My Agents | `/my-agents/*` |
| `/search` | Search | (not yet wired) |
| `/login` | Login | (mock only) |

---

## Hooks

Each domain has its own hook that owns the interaction with the backend:

### `useOrchestratorChat`
Chat hook for the Home (AI Assistant) page. Sends messages to `POST /orchestrator/chat`, carries a stable `chatIdRef` for HitL continuity, and writes history to localStorage under the key `'assistant'`.

### `useSchedulerChat`
Chat hook for the Calendar page's floating bubble. Sends to `POST /schedulingagent/api/chat`, carries `chatIdRef`, persists under `'scheduler'`.

### `useRagChat`
Chat hook for the Consultation Agent page. Sends to `POST /rag-assistant/query`, maps citations to the `sources` shape `MessageBubble` expects, persists under `'consultation'`.

### `useAgents` + `useAgentChat`
- `useAgents` — CRUD for the agent list (create, list, delete via backend)
- `useAgentChat` — SSE streaming chat for a single agent session. Exposes `sendMessage`, `greet` (sends a silent "Hello" to trigger a personalized opening when `learned_behavior` exists), `chatId`, and `isLoading`

### `useCalendar`
Fetches calendar events from `GET /schedulingagent/api/events` for a 3-month window (previous + current + next month). Caches the fetched window to avoid redundant requests on month navigation. Optimistic updates for add/delete with backend sync.

---

## API Client (`services/api.js`)

All fetch calls live in one file. Auth token is read from `VITE_API_TOKEN` (set in `.env.local`) and sent as `Authorization: Bearer <token>` on every request.

The Vite dev proxy (`vite.config.js`) handles routing:
- `/api/*` → strips prefix → `http://localhost:8000/*`
- `/schedulingagent/*` → forwards as-is → `http://localhost:8000/schedulingagent/*`

---

## Chat History (`services/chatHistory.js`)

Conversations for the AI Assistant, Consultation Agent, and Scheduler are persisted to `localStorage` under the key `dvt_chat_threads`. The sidebar reads from this store to display history. Each hook writes to it via a `useEffect` on every message update.

Storage keys: `'assistant'` (AI Assistant), `'consultation'` (Consultation Agent), `'scheduler'` (Calendar & Scheduling).

---

## Auth

Two completely independent auth mechanisms:

| System | File | Purpose |
|---|---|---|
| UI gate | `AuthContext.jsx` | Blocks access behind a local login (`test` / `12345`). Mock only — never calls backend. |
| API token | `api.js` → `VITE_API_TOKEN` | Sends JWT on every backend call. Set in `.env.local`. |

Generate the API token:
```bash
venv\Scripts\python scripts\generate_token.py
# Copy output → .env.local as VITE_API_TOKEN=<token>
```

---

## Language Support

`LanguageContext.jsx` provides:
- `language` — `'ar'` or `'en'`
- `isArabic` — boolean
- `strings` — all UI text keyed by language

Toggle language via the language button in the Header. The layout automatically applies `dir="rtl"` for Arabic.

---

## Running

```bash
npm install
npm run dev
# App runs at http://localhost:3000
```

The `@/` path alias resolves to `src/` (configured in `jsconfig.json` and `vite.config.js`).
