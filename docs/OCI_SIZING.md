# OCI Private Cloud Sizing — Devoteam AI Executive Office

> Prepared: 2026-04-27
> Based on: DevOps team proposal reviewed against actual codebase

---

## Overall Architecture — What You Need to Know First

The proposal splits the system into 4 containers. **Two of those containers (Vectorization Pipeline, Agent Performance Framework) do not exist as standalone services in the current codebase.** They currently run inline inside the API tier. Before handing this sizing to the client, the team needs to decide whether to build that separation — because it changes both the sizing AND the engineering scope.

---

## Container 1 — Frontend Tier

**Proposed: 4 CPU / 8–12 GB RAM**

| Item | Detail |
|---|---|
| **Assessment** | Oversized |
| **What it actually does** | Nginx serves the compiled Vite/React static bundle. HTML + JS + CSS. Zero compute. |
| **What it needs** | 1 CPU / 1–2 GB RAM is the correct size |
| **Why the proposal is off** | 4 CPU / 8–12 GB makes sense only if this tier also runs an SSO proxy (e.g. Nginx + Node.js BFF, or a SAML gateway). SSO is pending — right now it is pure static file serving. |
| **Recommendation** | Keep 1 CPU / 2 GB now. If SSO proxy is added later (SAML/OAuth reverse-proxy like Keycloak or APIM), revisit to 2 CPU / 4 GB. |

---

## Container 2 — Multi-Agent / API Tier

**Proposed: 4–8 CPU / 8–12 GB RAM**

| Item | Detail |
|---|---|
| **Assessment** | Correct range — with one important caveat |
| **What it runs** | FastAPI + uvicorn, Orchestrator (Cohere intent classification), RAG query pipeline (Cohere embed + generate), Calendar Scheduler (LangGraph ReAct agent with MSAL), My Agents SSE chat |
| **CPU driver** | LangGraph ReAct loop does multiple Cohere API round-trips; heavy async I/O, not CPU-bound. 4 CPU is correct for moderate load. |
| **RAM driver** | SSE holds connections open (each streaming response is an open file descriptor + in-memory buffer). With 50 concurrent users streaming: safe at 8 GB. With 200: need 16 GB. |
| **The caveat** | Right now, document ingestion (`POST /rag-assistant/documents`, `POST /my-agents/{id}/documents`) runs **inline in this container** via `ingest_document()`. PyMuPDF loads the entire PDF into RAM and can spike 3–5× the file size. A 20 MB PDF can temporarily use 100 MB RAM. If vectorization is NOT moved to Container 3 yet, this tier needs 16 GB, not 8–12 GB. |
| **Recommendation** | 4 CPU / 16 GB RAM if ingestion stays inline. 4 CPU / 8 GB RAM only after Container 3 is built and ingestion is decoupled. |

---

## Container 3 — Vectorization Pipeline

**Proposed: 8 CPU / 16–24 GB RAM**

| Item | Detail |
|---|---|
| **Assessment** | Sizing is reasonable BUT this container does not exist yet |
| **What the proposal assumes** | A standalone service that accepts ingestion jobs, runs PyMuPDF/python-docx → chunking → Cohere embed API → Oracle insert |
| **What the code actually does** | `ingest_document()` in `rag_assistant/service.py` is called synchronously inside the API endpoint handler. Same for My Agents documents. There is no queue, no worker, no separate service. |
| **What needs to be built** | A job queue (Oracle AQ, or a simple polling loop on a `jobs` DB table) so the API tier submits a job and returns immediately, and Container 3 picks it up and processes it |
| **CPU sizing** | 8 CPU is generous since embedding is done by Cohere API (external I/O, not local compute). The CPU work is PyMuPDF parsing and chunking — CPU-bound but completes in seconds. 4 CPU is enough unless you expect many simultaneous large document uploads. |
| **RAM sizing** | 16–24 GB is appropriate. PyMuPDF holds the entire PDF in RAM during processing and can spike 3–5× the file size. For Arabic government policy PDFs (can be 50–100 MB scanned), you need buffer. 16 GB is the minimum, 24 GB is safe. |
| **Recommendation** | Either: (a) build the job queue and this container — correct sizing is **4 CPU / 16 GB**, or (b) keep ingestion inline in Container 2 and eliminate Container 3 entirely for the initial go-live. Do not promise a separate vectorization tier to the client unless the engineering work is scoped. |

---

## Container 4 — Agent Performance Framework (Trainer)

**Proposed: 4 CPU / 8 GB RAM**

| Item | Detail |
|---|---|
| **Assessment** | Oversized AND does not exist as a standalone container yet |
| **What the proposal assumes** | A standalone service running the Trainer independently |
| **What the code actually does** | `run_trainer_for_chat()` runs as a FastAPI `BackgroundTask` inside Container 2 immediately after a rating is saved. It reads the chat from DB → calls one Cohere API → writes `pending_behavior` to DB. That is it. |
| **What needs to be built** | Either a polling loop that calls the existing `run_trainer()` batch function on a schedule, or a lightweight daemon that consumes rating events from a queue |
| **CPU/RAM sizing** | The trainer does one Cohere API call per rated conversation. It is almost entirely I/O-bound (DB read + Cohere HTTP + DB write). 1 CPU / 2 GB RAM is the correct size. 4 CPU / 8 GB is ~4× oversized. |
| **Recommendation** | Either: (a) extract the trainer into a small container using the existing `run_trainer()` batch function that polls every N minutes — size it at **1 CPU / 2 GB**, or (b) keep it as a BackgroundTask in Container 2 for the initial go-live and eliminate Container 4. The trainer is not a heavy workload. |

---

## Oracle Autonomous Database

**Proposed: 2 ECPUs**

| Item | Detail |
|---|---|
| **Assessment** | Minimum viable — needs auto-scaling enabled |
| **The HNSW risk** | The schema uses `ORGANIZATION INMEMORY NEIGHBOR GRAPH` — Oracle loads the vector index into memory for fast ANN search. With 2 ECPUs, the SGA memory budget is limited. If the index does not fit in memory, Oracle falls back to disk-based ANN and query latency goes from ~50 ms to several seconds. |
| **Auto-scaling** | Oracle ADB can auto-scale up to 3× the base (6 ECPUs). This must be **explicitly enabled** — it is off by default in some configurations. With auto-scaling enabled, 2 ECPUs base is acceptable for PoC-to-production scale. Without it, it will bottleneck under concurrent vector queries. |
| **Connection limits** | ADB OLTP service (`_tp`) = OCPUs × 300 connections. 2 ECPUs ≈ 1 OCPU → ~300 connections. The backend pool default is small, so this is fine initially. |
| **ADB on private cloud** | Confirm with the client's OCI team that Oracle Autonomous Database is available on their specific private cloud configuration (Dedicated Region / Cloud@Customer). If not, the fallback is an Oracle DB System on a Flex VM — size it as 4 OCPU / 32 GB RAM with a 500 GB block volume. |
| **Recommendation** | 2 ECPUs is acceptable **only if** auto-scaling is enabled. For production, recommend starting at **4 ECPUs base** to give the HNSW index enough SGA memory. Also specify the ADB **storage size** (not covered in the proposal) — recommend **500 GB** to match 3+ years of growth. |

---

## OCI Object Storage

**Proposed: 500 GB Standard Tier**

| Item | Detail |
|---|---|
| **Assessment** | Correct |
| **What is stored** | Raw PDF/DOCX uploads under `rag/public/`, `rag/personal/`, `rag/minister/`, `agents/{agent_id}/` |
| **Growth rate** | Depends on upload volume. 500 GB covers thousands of policy documents. |
| **Recommendation** | 500 GB Standard tier is fine. OCI Object Storage is elastic so you only pay for what you use — no need to overprovision. |

---

## What Is Missing From the Proposal

| Gap | Impact |
|---|---|
| **No ingress / load balancer specified** | Containers need an entry point. OCI Load Balancer or API Gateway should be in the sizing. Recommend 100 Mbps flexible LB. |
| **No container orchestration specified** | Docker Compose (single node) vs OKE (Kubernetes) changes the compute footprint significantly. Clarify with DevOps. |
| **No networking between containers** | Containers 3 and 4 need to reach the Oracle DB — they need the wallet files mounted and DB credentials configured. |
| **Cohere API — outbound internet** | All AI inference is external Cohere. The private cloud needs reliable outbound internet with at least **50 Mbps dedicated**. If the client's private cloud is air-gapped or has egress restrictions, the entire AI stack stops working. Confirm this with the client immediately. |
| **Microsoft Graph API** | The Calendar/Scheduling agent calls `graph.microsoft.com` via MSAL. Same outbound internet requirement. |
| **Oracle Wallet on all containers** | Containers 2, 3, and 4 all need the Oracle wallet directory mounted at the same path specified in `ORACLE_WALLET_DIR`. This is a deployment detail that must be in the architecture diagram. |

---

## Corrected Sizing Summary

| Component | DevOps Proposed | Recommended | Notes |
|---|---|---|---|
| Frontend | 4 CPU / 8–12 GB | **1 CPU / 2 GB** | Static Nginx; revisit only when SSO proxy is added |
| Multi-Agent / API | 4–8 CPU / 8–12 GB | **4 CPU / 16 GB** | 16 GB needed while ingestion is still inline |
| Vectorization Pipeline | 8 CPU / 16–24 GB | **4 CPU / 16 GB** | If built; requires job queue engineering first |
| Agent Trainer | 4 CPU / 8 GB | **1 CPU / 2 GB** | Pure I/O — one Cohere call per rated chat |
| Oracle ADB | 2 ECPUs | **4 ECPUs + auto-scaling ON** | HNSW index needs SGA memory; confirm ADB availability on private cloud |
| Object Storage | 500 GB | **500 GB** | Correct |
| Load Balancer | Not specified | **100 Mbps OCI LB** | Required for production |

---

## Vector Index Memory Reference

The HNSW index (`ORGANIZATION INMEMORY NEIGHBOR GRAPH`) must fit in DB RAM for fast ANN search.
`embed-v4.0` = 1536 dims × 4 bytes = **6,144 bytes per vector**.

| Document Volume | Raw vectors | HNSW index overhead (~3×) | Total DB RAM needed |
|---|---|---|---|
| 5,000 chunks | ~30 MB | ~90 MB | ~120 MB |
| 50,000 chunks | ~300 MB | ~900 MB | ~1.2 GB |
| 200,000 chunks | ~1.2 GB | ~3.6 GB | ~5 GB |

---

## Oracle DB Storage Growth Projections

| Table | Estimate | Annual growth |
|---|---|---|
| `chat_history` | ~2 KB/message avg | 50 users × 50 msgs/day × 365 ≈ **1.8 GB/year** |
| `knowledge_base_vectors` | ~6 KB/chunk | 50,000 chunks ≈ **300 MB** |
| `custom_agents` + metadata | negligible | ~100 MB |
| **Safe headroom** | — | 500 GB covers ~5 years at scale |
