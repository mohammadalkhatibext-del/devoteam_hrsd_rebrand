# E2E Test Report

**Stack:** Playwright (Chromium) → frontend `http://localhost:3000` → FastAPI `http://localhost:8000` → Oracle 23ai, OCI, Cohere (live).
**Run date:** 2026-05-12.
**Suite size:** 37 tests across 10 spec files.

## How to run

```bash
npx playwright test                    # whole suite
npx playwright test tests/e2e/05-agents.spec.js   # one file
npx playwright show-report tests/e2e/report        # HTML report
```

A failed run writes screenshots, video, and a Playwright trace under
`tests/e2e/artifacts/<test-name>/`. Open the trace with `npx playwright show-trace <path>`
for a step-by-step replay.

## What the suite covers

| Spec | Area | Tests |
|---|---|---|
| `01-auth.spec.js` | Login form, bad creds, success, SSO shortcut, JWT persistence, logout | 6 |
| `02-assistant.spec.js` | /assistant rendering, "/" redirect, send + streamed reply, title from prompt, paperclip | 5 |
| `03-consultation.spec.js` | RAG welcome, /knowledge-based alias, send query, upload modal | 4 |
| `04-calendar.spec.js` | Today/Week/Month toggle, switching views, chat bubble reachable | 3 |
| `05-agents.spec.js` | Header + Create Agent button, modal open, create-then-delete flow | 3 |
| `06-tasks.spec.js` | Calendar header w/ Board, Board view renders | 2 |
| `07-chat-history.spec.js` | Sidebar opens, sent message persisted to backend | 2 |
| `08-i18n.spec.js` | Default Arabic, toggle on login, persistence across reload | 3 |
| `09-routing.spec.js` | 404 page, `/search` placeholder | 2 |
| `10-api-health.spec.js` | Direct backend probes for auth, chat-history, agents, RAG docs | 7 |

## Findings

### 🐛 BUG-1 (backend) — `GET /rag-assistant/documents` returns 500

**Severity:** High — blocks the My Documents listing for the shared knowledge base.

**Reproduce:**
```bash
TOKEN=$(curl -s -X POST localhost:8000/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"user1","password":"Password1!"}' | jq -r .access_token)
curl -i -H "Authorization: Bearer $TOKEN" localhost:8000/rag-assistant/documents
# HTTP/1.1 500 Internal Server Error
```

**Root cause:** `backend/rag_assistant/rag/rag_pipeline.py::_build_scope_clause` returns
SQL clauses with the table alias `kbv.` (e.g. `kbv.scope = 'public' AND kbv.user_id = :user_id`),
but `backend/rag_assistant/service.py::list_documents` calls it inside a query
whose `FROM knowledge_base_vectors` is **unaliased**. Oracle responds with `ORA-00904
invalid identifier` on the `kbv.*` references.

Note that the sibling `GET /rag-assistant/my-documents` builds its scope SQL inline
without the `kbv.` prefix and works fine — so the breakage is isolated to this
one endpoint.

**Suggested fix (one of):**
- Add the alias to the inner query: `FROM knowledge_base_vectors kbv`, OR
- Make `_build_scope_clause` accept an `alias` parameter (default `""`) and only emit
  the prefix when called from the retrieval pipeline.

### ✅ All other surfaces — pass

- Auth (login, SSO, JWT lifecycle, logout) — 6/6
- AI Assistant (orchestrator) — including a streamed reply round-trip — 5/5
- Consultation Agent (RAG) — welcome, alias route, send, modal — 4/4
- Calendar — view toggle, navigation — 3/3
- My Agents — CRUD round-trip (create then delete) — 3/3
- Tasks page — header + Board column — 2/2
- Chat history — backend persists the sent message — 2/2
- i18n — Arabic default, toggle on login, persists across reload — 3/3
- Routing — unknown route + `/search` placeholder — 2/2
- API health — 6/7 (only `/rag-assistant/documents` fails)

### ⚠️ Things the suite intentionally does **not** assert (call-outs, not bugs)

These came up while writing the tests; flagging in case they're news to you.

1. **`AuthContext` has no API base prefix** — `await fetch('/api/auth/login', ...)` works
   only because Vite's `/api` proxy is configured. In a built `dist/` deployment behind a
   non-Vite proxy this would 404. `services/api.js` likely has the same assumption.
2. **`Consultation Agent` chat history is localStorage-only** by design per CLAUDE.md,
   but the sidebar can show the AI Assistant threads from the backend — easy gotcha
   when users wonder why deleting a thread from the sidebar doesn't always free space.
3. **Logout UX** — there's no testable "logout" surface I could find via role/text;
   the test exercises logout by clearing localStorage directly. If a visible "Sign out"
   button is expected, it isn't wired with an aria-label.
4. **`Test ID gap`** — no `data-testid` attributes anywhere in `src/`. Every selector in
   this suite keys off visible text or icon classes. That's fine for now but fragile when
   labels are translated; consider adding a small set of stable test IDs to high-traffic
   targets (Sign In button, Send button, agent nav links, modal headings).
5. **Arabic-default** — the LanguageProvider defaults to `ar` even on first load with a
   browser whose `Accept-Language` is `en-US`. Acceptable for most users; surprising for
   external reviewers and the QA harness (the app is English-only, which keeps
   selectors stable).

## Test infrastructure notes

- `tests/e2e/support/fixtures.js` exposes two custom fixtures:
  - `anonPage` — wipes auth keys once, forces English UI.
  - `authedPage` — same English UI but seeds `dvt_auth_token` / `dvt_auth_user`
    by calling `POST /auth/login` directly (faster + more reliable than UI login).
- Workers are pinned to 1 (`fullyParallel: false`) because the backend writes
  chat history, agent rows, and uploads to a single Oracle schema — parallel
  test runs would interleave state. If you want speed back, give each worker a
  unique seeded user (user1…user10 are already in `2026-04-22_seed_test_users.sql`).
- Trace + video are kept on failure only to keep the artifact directory small.
- Total wall-clock run: ~13 minutes for the full suite (dominated by the SSE
  round-trips in the orchestrator and RAG tests).
