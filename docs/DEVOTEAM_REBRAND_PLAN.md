# Devoteam Rebrand — Implementation Plan

**Goal:** Remove every trace of HRSD / Saudi public-sector identity and re-present this
product as a Devoteam-branded, domain-neutral AI Executive Office.

**Companion doc:** [DEVOTEAM_BRAND_DESIGN.md](DEVOTEAM_BRAND_DESIGN.md) — the visual
system (colour, type, components). This plan covers *what to change and in what order*;
that doc covers *what it should look like*. Phase 2 here executes that doc.

---

## 1. Locked decisions

Confirmed with the product owner. Do not relitigate these mid-implementation.

| # | Decision | Chosen | Consequence |
|---|---|---|---|
| D1 | `minister` → `ceo` | **Display layer only** | Internal role/scope values, DB, OCI paths and auth logic keep the string `minister`. Only user-visible text changes. |
| D2 | Localisation | **English only** | Arabic and RTL are removed entirely. |
| D3 | AI domain | **Generic executive assistant** | Strip all Saudi/HRSD domain expertise. No Devoteam consulting domain either — stay neutral. |
| D4 | Icons | **Self-hosted Lucide** | Replaces the Font Awesome CDN (86 glyphs to map). |
| D5 | Brandmark | **Extract from supplied SVG** | Poppy-only mark derived from `.st1`+`.st2` paths. |
| D6 | Hero imagery | **Dark surfaces + neon** | No Branding Zone photography; keep an image slot behind the glass layer. |

---

## 2. Scope boundary — read before touching anything

### 2.1 DO NOT TOUCH — these are live data and infrastructure

D1 means the word `minister` **stays** in all of the following. A well-meaning
find-and-replace here will lock users out of their documents.

| Surface | Location | Why it stays |
|---|---|---|
| User role value | `schema.sql:25` — `CHECK (role IN ('user','minister','admin'))` | Persisted rows; JWT `role` claim depends on it |
| RAG scope value | `CHECK (scope IN ('public','personal','minister','intern'))` | Persisted rows |
| OCI path prefix | `rag/minister/…` | Object keys already written to the bucket |
| OCI bucket name | `hrsd-ai-documents` | Live infrastructure resource |
| Auth logic | [rag_pipeline.py:82-83](../backend/rag_assistant/rag/rag_pipeline.py#L82-L83), [service.py:140-192](../backend/rag_assistant/service.py#L140-L192), [documents_router.py:74,203](../backend/rag_assistant/documents_router.py#L74), [ingest.py:31,86,119,140](../backend/chunker/ingest.py#L31) | Compares against persisted values |
| JWT issuance | [scripts/generate_token.py](../scripts/generate_token.py) `SEEDED_ROLES` | Must match DB |
| Seed / migration SQL | `scripts/migrations/*.sql` | Historical migrations are immutable |

**Rule for the implementing agent:** in backend Python, SQL, and OCI paths, the literal
`'minister'` is an *enum value*, not a word. Treat it like `'admin'` — never translate it.
You may freely rename **comments and docstrings** that explain it, and you should, to say
"CEO (internal value: `minister`)".

### 2.2 DEFERRED — infrastructure identifiers (separate change, own approval)

These are real deployed resources. Renaming requires a coordinated deploy and is **out of
scope for this plan**:

- Docker image names `hrsd-frontend|backend|chunker|trainer` — [docker-compose.yml](../docker-compose.yml), [build_spec.yaml](../build_spec.yaml), [.github/workflows/deploy.yml](../.github/workflows/deploy.yml)
- Server paths `/opt/hrsd`, `/opt/hrsd/ms_token_cache` — [deployment_spec.yaml](../deployment_spec.yaml), [scripts/deploy.sh](../scripts/deploy.sh)
- OCI bucket `hrsd-ai-documents`
- `package.json` `"name": "hrsd-ai-executive-office"` — safe to rename (private package, not published), but touching it invalidates lockfile tooling assumptions; batch it with the infra pass

Track these as a follow-up ticket. Everything else in this plan ships without them.

### 2.3 IN SCOPE

Everything users see or the model reads: UI copy, i18n, system prompts, page metadata,
assets, visual design, and internal documentation.

---

## 3. Terminology map

Apply consistently across UI copy, prompts, and docs.

| Old | New | Notes |
|---|---|---|
| HRSD | Devoteam | |
| Ministry of Human Resources & Social Development | Devoteam | |
| the ministry / ministry documents | the organisation / company documents | |
| Minister *(UI label)* | CEO | Internal value stays `minister` — see §2.1 |
| Minister Documents | CEO Documents | |
| ministerial circulars | executive memos | |
| Your Excellency | Welcome back *(or the user's name)* | Honorific has no Devoteam equivalent |
| Ministry HQ | Head Office | |
| Kingdom of Saudi Arabia / KSA | *(remove — no replacement)* | |
| Saudization / Nitaqat / Vision 2030 | *(remove)* | D3: no domain substitute |
| Musaned, Qiwa, Absher, Hafiz, GOSI, Citizen Account | *(remove)* | |
| Saudi Labor Law | *(remove)* | |
| hrsd.gov.sa | *(remove citation instruction)* | |
| AI Executive Office \| HRSD | Devoteam \| AI Executive Office | Devoteam first — brand policy |

**Spelling:** switch to **British English** throughout (brand requirement). `organize` →
`organise`, `center` → `centre`, `color` → `colour` **in copy only** — never in CSS
properties or code identifiers.

---

## 4. Phases

Sequenced so each phase leaves the app in a working state. Phases 1–3 are independent and
can be parallelised; 4 depends on 3.

### Phase 0 — Preparation

1. `git init` is already done; cut a branch `rebrand/devoteam`.
2. `npm install` — **`node_modules` is currently absent**, so nothing builds or tests yet.
3. Capture a baseline: `npm run build`, run the Playwright e2e suite, save the output.
   Several tests will legitimately break in later phases; you need the "before" to tell
   real regressions from expected churn.
4. Screenshot the current UI (`.shot.mjs` exists for this) for visual comparison.

**Acceptance:** clean build + recorded baseline test results.

---

### Phase 1 — De-localisation (English only) · D2

**This is the highest-risk phase. Split it in two — the frontend and backend halves are
completely different problems.**

#### 1a. Frontend — mechanical string removal

Pure copy. Safe to do in bulk.

- [src/context/LanguageContext.jsx](../src/context/LanguageContext.jsx) — delete the
  entire `ar:` block (**lines 317–631**), keep `en:`. Then collapse the provider: drop
  `isArabic`, `toggleLanguage`, `language` state and `STORAGE_KEY` (`'hrsd_language'`).
  Keep `useLanguage()` and the `strings` export so **no consumer needs rewriting** — this
  is what keeps the blast radius small.
- Remove every `isArabic ? … : …` ternary, keeping the English branch. Affected:
  `AgentChatModal.jsx`, `CreateAgentModal.jsx`, `EditAgentModal.jsx`,
  `ConsultationUploadModal.jsx`, `DocumentViewer.jsx`, `CommandPalette.jsx`,
  `MessageBubble.jsx`, `CalendarChatBubble.jsx`, `TasksChatBubble.jsx`, `TaskCreateModal.jsx`,
  `BoardView.jsx`, `Sidebar.jsx`, `SpeechErrorBanner.jsx`, `TimePicker.jsx`,
  `Home.jsx`, `Search.jsx`, `Tasks.jsx`, `Calendar.jsx`, `ConsultationAgent.jsx`,
  `NotFound.jsx`, `Login.jsx`
- Hooks/services with Arabic literals: `useSpeech.js`, `useOrchestratorChat.js`,
  `useSchedulerChat.js`, `useTaskManagerChat.js`, `useAgentChat.js`, `useRagChat.js`,
  `errorMessages.js`, `api.js`, `chatTitleGenerator.js`
- Remove the language-toggle control from the UI.
- `useSpeech.js` — check for an `ar-SA` speech-recognition locale and set `en-GB`.
- Keep `dir="auto"` attributes on user-generated content (`page.jsx:25`,
  `AgentCard.jsx:34`). They cost nothing and still render pasted RTL text correctly.
- [src/app/layout.jsx:11](../src/app/layout.jsx#L11) already `lang="en" dir="ltr"` — verify
  nothing overrides it.

#### 1b. Backend — this is logic, not copy ⚠️

**Do not delete Arabic from backend files by pattern-matching.** Investigation shows the
Arabic there is *behavioural code*:

| File | What the Arabic actually is | Correct action |
|---|---|---|
| [rag_pipeline.py:49](../backend/rag_assistant/rag/rag_pipeline.py#L49) | `_ARABIC_RE` language detector | Remove detector + the Arabic branch it gates |
| [rag_pipeline.py:322-393](../backend/rag_assistant/rag/rag_pipeline.py#L322-L393) | A complete **parallel Arabic RAG prompt** with its own citation rules | Delete the Arabic prompt; keep the English one as the single path |
| [rag_pipeline.py:440-489](../backend/rag_assistant/rag/rag_pipeline.py#L440-L489) | Arabic fallback/refusal messages | Replace with English equivalents |
| [tasks_manager/service.py:254-330, 418-426](../backend/tasks_manager/service.py#L254-L330) | **Hallucination guardrails** — regexes detecting Arabic past-passive claims ("the task was created") | Remove Arabic patterns only; **English guards must survive intact** |
| [tasks_manager/service.py:1136-1156](../backend/tasks_manager/service.py#L1136-L1156) | Arabic keyword lists + alef/hamza normalisation | Remove; keep English keyword path |
| [tasks_manager/service.py:1197-1216](../backend/tasks_manager/service.py#L1197-L1216) | Yes/no **affirmation parsing** for confirmation flows | Remove Arabic tokens; keep `yes/ok/sure/proceed` |
| [tasks_manager/service.py:1020](../backend/tasks_manager/service.py#L1020) | `"Language rule: if the user wrote in Arabic, respond ONLY in… Arabic"` | Delete the rule |
| `orchestrator/service.py`, `ai_scheduler/{service,router,config}.py`, `rag_assistant/memory.py`, `chunker/chunk.py`, `my_agents/trainer/worker.py` | Mixed prompts + language branching | Case-by-case |

**Guardrail:** `backend/tasks_manager/tests/test_output_safety.py` and
`test_create_intent_conflict.py` exist precisely to cover this logic. Run them before and
after. If output-safety coverage drops, you have deleted a guard, not a translation.

- `tests/e2e/08-i18n.spec.js` — delete or rewrite; its premise is gone.

**Acceptance:** zero Arabic characters outside `.git`; output-safety and intent-conflict
tests pass; a task-creation confirmation flow works end to end in English.

---

### Phase 2 — Visual rebrand · D4/D5/D6

Execute [DEVOTEAM_BRAND_DESIGN.md](DEVOTEAM_BRAND_DESIGN.md) §12 in full. Summary:

- Montserrat replaces `saud`; delete `public/fonts/saud.woff2`
- Apply the §10 token migration map to [globals.css](../src/app/globals.css)
- Replace the `--text-*` scale (`--text-xs: 11px` breaks the 12px floor)
- Delete `.pattern-bg`; normalise radii to 12/15/24/25; remove circular backings
- Font Awesome CDN → self-hosted Lucide, 86 glyphs mapped
- Logo SVGs → `public/images/logo/`, viewBoxes tightened, brandmark extracted
- `:focus-visible` teal → `var(--dv-poppy-ink)`
- Glass on hero/featured only; 1–2 neon focal points max

**Acceptance:** no HRSD teal/gold remains; contrast audit passes; reduced-motion still works.

---

### Phase 3 — UI copy and terminology · D1

Apply §3's map to all user-visible text. Now that Phase 1a has collapsed i18n to a single
`en` object, **most UI copy lives in one file**.

- [LanguageContext.jsx](../src/context/LanguageContext.jsx) — the `en` block is the main
  surface. Known keys: `myDocsSectionMinister`, `myDocsEmptyMinister`, `homeGreetingTitle`
  ("Your Excellency"), `consultationSub`, `consultationBadge`, `consultationPlaceholder`,
  `loginBrandSub`, `scopeMinister`, `scopeMinisterDesc`, `calPlaceholderLocation`,
  `welcomeChip4`, `consultChip2`, `sourcesEmptyHint`, and the suggestion-chip arrays.
- **Rename the i18n *keys* too** (`scopeMinister` → `scopeCeo`) so the code reads
  coherently. This is frontend-only and touches no persisted value.
- Sweep remaining hardcoded strings in `src/pages/`, `src/components/`.
- Apply the Devoteam tone-of-voice rules (design doc §11): British English, active voice,
  you-centric, and the banned-word list (`unlock`, `empower`, `seamless`, `leverage`…).
  Empty states and error messages are where corporate fluff hides.

**Acceptance:** no `minister`/`ministry`/`HRSD`/`Excellency` in rendered output;
`grep -ri "hrsd\|ministry\|excellency" src/` returns only the intentional enum comments.

---

### Phase 4 — AI system prompts · D3

The largest *judgement* task. [general.py](../backend/orchestrator/agents/general.py) is
the anchor — its `SYSTEM_PROMPT` (line 25) currently defines a Saudi-government persona.

Rewrite to a **generic executive assistant**:

- Identity: "You are an AI Executive Assistant supporting executives and staff in their
  daily work." No nationality, no ministry, no sector.
- **Delete** the domain-expertise list (lines 45–58): HRSD programs, Saudi Labor Law,
  Saudization/Nitaqat/Vision 2030, Saudi economy, social welfare.
- **Delete** the Saudi-politics guardrail (line 69) — with no Saudi framing it is
  incoherent. **Re-verify what other guardrails that block was carrying** before removing;
  keep general safety rules.
- **Delete** the `hrsd.gov.sa` verification instruction (line 86).
- Replace with neutral capability framing: drafting, research, summarisation, scheduling,
  document Q&A, decision support, general professional support.
- Preserve **structural** instructions untouched: tool-routing (lines 106–109), the
  multi-agent handoff description (line 32), citation rules, output formatting.

Also sweep prompts in: `ai_scheduler/{router,service}.py`,
`tasks_manager/{router,service}.py`, `chat_history/title_generation.py`,
`my_agents/{router,service,schemas}.py`, `my_agents/trainer/worker.py`,
`rag_assistant/rag/rag_pipeline.py`.

> **Sequencing:** do Phase 4 *after* Phase 1b. Both edit the same prompt strings, and
> doing them together avoids editing `rag_pipeline.py` prompts twice.

**Acceptance:** a fresh chat asking "who are you?" returns a Devoteam-neutral answer with
no Saudi/HRSD reference; tool-routing still works (RAG, scheduler, tasks all reachable).

---

### Phase 5 — Metadata and assets

[index.html](../index.html) — every line needs attention:

```
description  "HRSD AI Executive Office — Sovereign AI Assistant Platform for the
              Minister of Human Resources and Social Development"   → rewrite
theme-color  #0E412A                                                 → brand colour
title        "AI Executive Office | HRSD"        → "Devoteam | AI Executive Office"
icon         /images/logo.svg                    → Devoteam brandmark
preload      /images/NewLogo.png                 → new logo asset
preload      /fonts/saud.woff2                   → Montserrat
preconnect + stylesheet → cdnjs Font Awesome     → remove (Phase 2 kills these)
```

Also: `public/images/logo.svg`, `logo.jpg`, `NewLogo.png` → replace/remove.
Audit `agent2.png`, `agent3.png`, `agent4.jpg`, `ai-voice-agent.png`, `userimage.png`
against the brand's people-photography rules (full colour, authentic, **never circular
crops** — the "no background circles" rule likely affects avatar components).

**Acceptance:** browser tab, favicon and social preview all read Devoteam.

---

### Phase 6 — Documentation and repo hygiene

`README.md` (24 hits), `DEPLOYMENT.md` (88), `docs/CODEBASE_GUIDE.md`, `docs/GIT_WORKFLOW.md`,
`docs/OCI_SIZING.md`, `backend/*/README.md`, `src/README.md`, `tests/e2e/REPORT.md`,
`docs/generate_rag_docs*.py` (26 + 25 hits).

**Nuance:** `DEPLOYMENT.md`'s 88 hits are mostly infrastructure identifiers that §2.2
defers. Rewrite the *prose* to say Devoteam; leave documented image names and paths
matching the still-deployed reality. A deployment doc that lies is worse than one that
says HRSD.

Add a short note to `CODEBASE_GUIDE.md` recording D1 — that `minister` is a legacy
internal enum meaning CEO. Without it, the next developer "fixes" it.

---

### Phase 7 — Verification

- `npm run build` clean
- Full Playwright e2e run; diff against the Phase 0 baseline. Expect churn in
  `01-auth.spec.js` (4 hits), `03-consultation.spec.js`, `07-chat-history.spec.js`,
  `08-i18n.spec.js` (deleted), `support/fixtures.js` (5 hits)
- Backend: `test_output_safety.py`, `test_create_intent_conflict.py`, `test_my_documents.py`
  (18 domain hits — mostly fixture paths that must **keep** `rag/minister/`)
- Manual: login → upload a CEO-scope document → query it → confirm RBAC still gates it
  correctly. **This is the single most important manual check** — it proves D1 held.
- Contrast audit; keyboard-only pass; `prefers-reduced-motion` pass
- `grep -ri "hrsd\|minister\|ministry\|saudi\|excellency" src/` → expect **zero**
- Same grep over `backend/` → expect **only** enum values, SQL, OCI paths and their comments

---

## 5. Risk register

| # | Risk | Severity | Mitigation |
|---|---|---|---|
| R1 | Agent renames `'minister'` in DB/OCI/auth → users lose document access | **Critical** | §2.1 do-not-touch list; manual RBAC check in Phase 7 |
| R2 | Bulk Arabic deletion removes hallucination guards in `tasks_manager` | **High** | Phase 1b file-by-file table; output-safety tests before/after |
| R3 | Removing the Saudi-politics guardrail also drops general safety rules | **High** | Read the whole guardrail block before editing (Phase 4) |
| R4 | Confirmation flows break when Arabic affirmation tokens are stripped | Medium | Test a full create-task confirmation in Phase 1b |
| R5 | 86-glyph Lucide mapping introduces wrong-meaning icons | Medium | Review the mapping table, not just that it compiles |
| R6 | Prose/infra drift in `DEPLOYMENT.md` | Medium | Phase 6 nuance: prose changes, identifiers don't |
| R7 | Brandmark crop is not Devoteam's official export | Low | Visual check before shipping as favicon |

---

## 6. Rollback

Each phase is a separate commit on `rebrand/devoteam`. Phases 1b and 4 touch runtime
behaviour and should be individually revertable. **No database migration and no OCI
mutation happens anywhere in this plan** (that is the point of D1), so rollback is a pure
`git revert` + redeploy — there is no data state to restore.

---

## 7. Sequencing summary

```
Phase 0  Prep ─────────────────────────────────────► baseline
           │
           ├── Phase 1a  Frontend de-localisation ──┐
           ├── Phase 2   Visual rebrand ────────────┤  (parallel)
           └── Phase 1b  Backend de-localisation ───┘
                            │
                       Phase 3  UI copy + terminology
                            │
                       Phase 4  System prompts
                            │
                       Phase 5  Metadata + assets
                            │
                       Phase 6  Docs
                            │
                       Phase 7  Verification
```

Deferred, separate approval: infrastructure identifiers (§2.2).
