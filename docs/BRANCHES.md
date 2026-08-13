# Branch Map — AI Executive Office

A short reference describing every branch in the repository and the project phase
it represents. Generated for the `develop_v11` client-live-version cut.

> Dates are the last commit on each branch's `origin` ref. Authors reflect the
> primary contributor on that line of work.

---

## 1. Permanent / integration branches

| Branch | Last commit | Role |
|---|---|---|
| `main` | 2026-06-11 | Production baseline. Protected. PRs land here after stabilising on `develop`. |
| `develop` | 2026-06-11 | Long-lived integration line. Currently mirrors `main` at the sidebar account-button fix. |

---

## 2. `develop_vN` — sequential iteration snapshots (the project phases)

Each `develop_vN` is a numbered checkpoint of the integrated product. They are the
spine of the project's history — read top-to-bottom they tell the delivery story.

| Branch | Date | Theme / what it represents |
|---|---|---|
| `develop_v1` | 2026-04-15 | **Phase 1 — first integration.** All four modules wired into one app for the first time. |
| `develop_v2` | 2026-04-19 | Functional chat search added to the workspace. |
| `develop_v3` | 2026-05-03 | UX hardening — styled delete-document dialog for My Agents (replaces browser `confirm()`). |
| `develop_v4` | 2026-05-03 | **Phase 2 — RAG maturation.** Consultation Agent (Liyan) changes folded into the trunk. |
| `develop_v5` | 2026-05-05 | Upload pipeline hardening — nginx body limit raised to 100 MB, orchestrator 15 MB pre-warn. |
| `develop_v6` | 2026-05-07 | RAG upload schema fix (`UploadEventRequest.document_id` nullable). |
| `develop_v7` | 2026-05-12 | **Phase 3 — backend hardening.** Tasks input validation (Pydantic v2), pool autocommit/transactional split. |
| `develop_v8` | 2026-06-10 | CI/CD — container registry switched from OCIR to GitHub Container Registry. |
| `develop_v9` | 2026-06-14 | Tasks module enhancements (Joud). |
| `develop_v10` | 2026-06-21 | **Phase 4 — performance & polish.** LCP improvements, `/agents` bundle split, robots.txt, security headers. *Was the latest line before v11.* |
| `develop_v11` | 2026-06-21 | **Phase 5 — client live version.** Calendar & Scheduling module hidden (FE) and disabled (BE) for the first live client engagement. **See section 6.** |

> `develop_v4` exists on `origin` only (no local copy). All others are present locally and remote.

---

## 3. Module / owner feature branches

Branches where the individual capabilities were originally built before merging up.

### My Agents — *Mohammad Alkhatib (`khatib/*`)*
| Branch | Date | Represents |
|---|---|---|
| `khatib/my-interns-backend` | 2026-04-07 | **Phase 0 — scaffolding.** My Agents backend (FastAPI + Oracle). |
| `khatib/my-interns-frontend-backend` | 2026-04-09 | My Agents frontend wired to the FastAPI backend. |

### Infrastructure & platform — *Mohammad Alkhatib*
| Branch | Date | Represents |
|---|---|---|
| `khatib/OCI` | 2026-04-23 | OCI Object Storage migration; animated word-text + chat-thread title generation. |
| `khatib/ci-cd/oci` | 2026-05-05 | CI/CD automation via GitHub Actions; `DEPLOYMENT.md`. |
| `khatib/CMS` | 2026-05-06 | "My Documents" content management — inline document view. |
| `khatib/automated_test` | 2026-05-12 | Playwright e2e suite covering all four agents + auth + i18n. |

### Consultation Agent (RAG) — *Liyan Homsi*
| Branch | Date | Represents |
|---|---|---|
| `Liyan-Homsi/Rag_9April` | 2026-04-12 | Initial RAG assistant integration + consultation frontend wiring. |
| `RagTests` | 2026-05-06 | RAG file-type handling experiments. |
| `RagCard` | 2026-05-07 | RAG citation/result card UI. |
| `card_test` | 2026-04-29 | Chat-card rendering fix. |
| `LiyanTests_v7` | 2026-05-10 | Reranker threshold tuning. |
| `RAGchanges_v7` | 2026-05-11 | Memory / chit-chat handling. |
| `RAG_dev8` | 2026-05-14 | Citation bug fix. |
| `dev8_RAGchanges` | 2026-05-16 | `extract.py` extraction improvements. |
| `dev8_RAGCite` | 2026-05-17 | Citation rendering edits (most recent RAG work). |

### Calendar/Scheduling & Tasks — *Joud Bani Issa*
| Branch | Date | Represents |
|---|---|---|
| `Joud/add_scheduler_files` | 2026-04-13 | Initial AI Scheduler files; CohereLLM api-key retrieval fix. |
| `Joud/Tasks` | 2026-05-06 | Tasks (to-do) module. |
| `Joud/Tasks-&-Scheduler` | 2026-05-06 | Combined Tasks + Scheduler; JSON tool-call leakage fix. |

### Other contributors
| Branch | Date | Represents |
|---|---|---|
| `omar` | 2026-05-05 | Omar Malkawi — merge-conflict resolution / integration fixes. |
| `SST-TTS` | 2026-05-15 | Omar Malkawi — speech-to-text / text-to-speech experiment (not in trunk). |
| `FE_Updates` | 2026-06-08 | Frontend polish merged from `develop_v8`. |

---

## 4. Stray / local-only branches

| Branch | Note |
|---|---|
| `remote` | Local-only working branch (no `origin` counterpart). Candidate for cleanup. |
| `remotes` | Local-only working branch (no `origin` counterpart). Candidate for cleanup. |

---

## 5. Project phase summary

- **Phase 0 — Module scaffolding** (Apr 7–13): each capability built on its own owner branch — My Agents, RAG, Scheduler.
- **Phase 1 — First integration** (`develop_v1`–`v3`, Apr 15–May 3): four modules unified, search, UX dialogs.
- **Phase 2 — RAG maturation & infra** (`develop_v4`–`v6` + RAG/OCI/CMS/CI-CD branches, May): citations, reranking, OCI storage, deployment automation.
- **Phase 3 — Hardening & Tasks** (`develop_v7`–`v9` + automated tests, May–Jun): input validation, pool semantics, e2e coverage, Tasks enhancements.
- **Phase 4 — Performance & polish** (`develop_v10`, Jun 21): LCP, bundle splitting, security headers.
- **Phase 5 — Client live version** (`develop_v11`, Jun 21): Calendar & Scheduling hidden for the first live client engagement.

---

## 6. `develop_v11` — Calendar & Scheduling hidden (client live version)

**Why:** The first live engagement with the client ships *without* the Calendar &
Scheduling capability. This branch is the deliverable for that engagement and keeps
the module fully recoverable (commented out, not deleted).

**Scope decision:** Only **Calendar & Scheduling** is hidden. The separate **Tasks**
(to-do) module remains fully functional — its sidebar workspace mode stays; only the
Calendar sub-link inside it is removed.

### Frontend — hidden
- `src/App.jsx` — `/calendar` route, its `lazy()` import, and the route warm-up `import('@/pages/Calendar')` removed/commented.
- `src/components/layout/Sidebar.jsx` — Calendar sub-link (shown under the Tasks mode) commented out; `/calendar` removed from the `startNewChat` valid-paths list.
- `src/components/common/CommandPalette.jsx` — `nav-calendar` quick-action command commented out.

### Backend — disabled
- `backend/main.py` — `ai_scheduler` router imports and `include_router(scheduler_router)` / `include_router(scheduler_api.router)` calls commented out. The `/schedulingagent` API is no longer mounted. The `ai_scheduler` package is retained on disk.
- `backend/orchestrator/service.py` — the AI Assistant's `scheduling` intent is downgraded to `general` (`_disable_scheduling`), so scheduling messages are answered in-chat instead of showing a redirect button to the now-hidden `/calendar` page.

### Retained (intentionally not deleted)
- All `src/pages/Calendar.jsx`, `src/components/calendar/*`, `src/hooks/useCalendar.js`, `src/hooks/useSchedulerChat.js` files.
- The entire `backend/ai_scheduler/` package.

### To re-enable
Reverse the commented blocks in the five files above (each is tagged with a
`develop_v11` comment) and remove the `_disable_scheduling` coercion in
`orchestrator/service.py`.

### Verification
- `npm run build` — passes; no Calendar chunk is emitted (module fully unreferenced).
- `python -m py_compile backend/main.py backend/orchestrator/service.py` — passes.
- No module outside `ai_scheduler/` imports it at startup, so the commented router registration is sufficient.

> **Note (pre-existing data):** historical `scheduler` chat threads in a user's
> history still link to `/calendar` via `agentRoute()` in the sidebar. New scheduler
> threads can no longer be created. For a fresh client demo this is a non-issue; if a
> seeded account has old scheduler threads, repoint that link or clear the history.
