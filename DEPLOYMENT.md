# Devoteam AI Executive Office — Deployment Guide

> ## ⚠️ NOT AUTHORITATIVE IN THIS REPO — see [`DEPLOYMENT_DEMO.md`](DEPLOYMENT_DEMO.md)
>
> This file is inherited from the upstream HRSD project and describes a **different
> deployment** (144.24.221.58, `/opt/hrsd/`, image tag `:latest`). Do not act on it here.
> This repo deploys the Devoteam demo to **79.72.13.12** with tag `:rebrand`.
> Where the two files disagree, `DEPLOYMENT_DEMO.md` wins.

> **Purpose:** Complete reference for containerising the application, setting up CI/CD,
> and hosting on an OCI Compute VM. Written so any team member can pick up from any point.
>
> **Author:** Mohammad Al-Khatib  
> **Last updated:** 2026-06-10  
> **Status:** Fully automated. Push to `main` → builds 4 images → deploys to VM. Site live at **http://144.24.221.58** (E2.1.Micro, Always Free).  
> **Container Registry:** Migrated from OCI Container Registry (OCIR) to **GitHub Container Registry (ghcr.io)** on 2026-06-10 — OCI Free Tier accounts cannot push to OCIR.

---

## Quick Reference — How the Pipeline Works

This section answers three questions every developer needs to know before touching the code.

### 1. How does code get to production?

```
You push code to main
        │
        ▼
GitHub Actions runs automatically (.github/workflows/deploy.yml)
  - Builds all 4 Docker images on GitHub's managed runners
  - Pushes them to GitHub Container Registry (ghcr.io)
  Takes ~10–15 minutes
        │
        ▼
GitHub Actions SSHs into the VM and runs scripts/deploy.sh
  - Pulls the new images from OCIR
  - Restarts all 4 containers via docker compose
  Takes ~2 minutes
        │
        ▼
Site is live at http://144.24.221.58
```

The entire pipeline is automated — no manual steps after `git push`.

---

### 2. How do I develop locally (offline)?

You do not need OCI, OCIR, or the VM to work on features. Everything runs on your machine:

```powershell
# Step 1 — start the backend (Python, connects to Oracle cloud DB)
venv\Scripts\uvicorn backend.main:app --reload
# API at http://localhost:8000

# Step 2 — start the frontend (Vite dev server, hot reload)
npm run dev
# UI at http://localhost:3000
```

The Vite dev server proxies `/api/*` to `localhost:8000` automatically (configured in
`vite.config.js`). Docker is not needed during local development.

If you want to test the full Docker stack locally:
```powershell
$env:WALLET_HOST_DIR = "C:\Users\ThinkPad\Desktop\Work\Oracle\Wallet_hrsdaidev"
$env:OCI_CONFIG_HOST_DIR = "C:\Users\ThinkPad\.oci"
docker compose build    # build all 4 images locally
docker compose up       # run the full stack
# Site at http://localhost  (port 80, served by Nginx)
```

---

### 3. How does my code go online?

Just push to `main`. The rest is fully automatic:

```
git add .
git commit -m "your message"
git push origin main
        │
        ▼
GitHub Actions starts within ~30 seconds
Watch it at: github.com/mohammadalkhatibext-del/HRSD-AI-Executive-Office → Actions tab
        │
        ▼
Build (~10–15 min) + Deploy (~2 min) run automatically
        │
        ▼
http://144.24.221.58 is updated — no SSH needed
```

**Required GitHub Secrets** (already configured — for reference if repo is re-created):

| Secret | What it is |
|---|---|
| `GHCR_TOKEN` | GitHub PAT with `repo` + `read:packages` scopes — used by the VM to `docker pull` from ghcr.io |
| `VM_SSH_PRIVATE_KEY` | SSH private key for `ubuntu@144.24.221.58` |

> **Note:** The workflow uses the built-in `GITHUB_TOKEN` (no secret needed) to push images to ghcr.io during the build step. `GHCR_TOKEN` is only needed on the VM side for pulling.

---

### Current VM Status

| Field | Value |
|---|---|
| Public IP | **144.24.221.58** |
| Shape | VM.Standard.E2.1.Micro (Always Free, x86, 1 OCPU, 1 GB RAM + 4 GB swap) |
| OS | Ubuntu 22.04 |
| App directory | `/opt/hrsd/` |
| Site URL | `http://144.24.221.58` |
| SSH | `ssh -i "C:\Users\ThinkPad\.ssh\hrsd_vm.key" ubuntu@144.24.221.58` |

> **Note on shape:** We are using E2.1.Micro because A1.Flex (Ampere ARM, 4 OCPU / 24 GB free)
> has no available capacity in `me-jeddah-1` right now. The E2.1.Micro only has 1 GB RAM —
> we added 4 GB of swap to compensate. When A1.Flex becomes available, migrate to it for
> better performance (no swap tricks needed, Docker builds run faster too).

---

## Table of Contents

1. [Architecture Overview](#1-architecture-overview)
2. [Local File Changes Made](#2-local-file-changes-made)
3. [How Docker Images Work (Mental Model)](#3-how-docker-images-work-mental-model)
4. [OCI Prerequisites — Dynamic Group & Policies](#4-oci-prerequisites--dynamic-group--policies)
5. [Step 1 — OCI Notification Topic](#5-step-1--oci-notification-topic) ✅
6. [Step 2 — OCI DevOps Project](#6-step-2--oci-devops-project) ✅
7. [Step 3 — OCIR Auth Token + Vault Secret](#7-step-3--ocir-auth-token--vault-secret) ✅
8. [Step 4 — OCI Container Registry Repositories](#8-step-4--oci-container-registry-repositories) ✅
9. [Step 5 — GitHub External Connection](#9-step-5--github-external-connection) ✅
10. [Step 6 — Build Pipeline](#10-step-6--build-pipeline) ✅
11. [Step 7 — OCI Compute VM Setup](#11-step-7--oci-compute-vm-setup) ✅
12. [Step 8 — GitHub Actions Deploy Workflow](#12-step-8--github-actions-deploy-workflow) ✅
13. [Step 9 — Secrets Configuration](#13-step-9--secrets-configuration) ✅
14. [Key Paths & Credentials Reference](#14-key-paths--credentials-reference)
15. [Troubleshooting](#15-troubleshooting)

---

## 1. Architecture Overview

The application runs as **4 Docker containers** behind an Nginx reverse proxy.

```
Internet
   │
   ▼ port 80
┌──────────────────────────────────────┐
│  hrsd-frontend  (Nginx + React SPA)  │
│  - Serves the built React app        │
│  - Proxies /api/* → backend:8000     │
│  - Proxies /schedulingagent/* → backend:8000  │
└──────────────┬───────────────────────┘
               │ internal Docker network
               ▼
┌──────────────────────────────────────┐
│  hrsd-backend  (FastAPI, port 8000)  │
│  - All API routes                    │
│  - Auth, RAG, Orchestrator,          │
│    Calendar, My Agents               │
└──────────────────────────────────────┘

┌──────────────────────────────────────┐
│  hrsd-chunker  (background worker)   │
│  - Polls Oracle DB for pending docs  │
│  - Extracts text from PDF/DOCX       │
│  - Chunks + embeds via Cohere        │
│  - Stores vectors in Oracle 23ai     │
└──────────────────────────────────────┘

┌──────────────────────────────────────┐
│  hrsd-trainer  (background worker)   │
│  - Polls for rated agent chats       │
│  - Synthesises behavioral updates    │
│    via Cohere command-a-03-2025      │
│  - Proposes learned behavior updates │
└──────────────────────────────────────┘
```

**Why 4 containers?**
- The backend (FastAPI) handles real-time HTTP/SSE requests — it must stay responsive.
- The chunker does heavy CPU/IO work (PDF parsing, embedding). Running it inside the backend
  would block API responses. Separating it lets both scale independently.
- The trainer also runs long Cohere calls on a polling loop — same reason for separation.
- The frontend is Nginx-served static files — zero Python, tiny image, fast startup.

**Services used:**
| Service | Purpose |
|---|---|
| GitHub Container Registry (ghcr.io) | Stores the 4 Docker images — replaced OCIR (OCI Free Tier cannot push to OCIR) |
| GitHub Actions | Full CI/CD — builds images, pushes to ghcr.io, SSHs into VM to deploy |
| OCI Compute (Always Free VM) | Runs docker compose with all 4 containers |
| Oracle Autonomous Database 23ai | Main database (external, already running) |
| OCI Object Storage | Document storage bucket (external, already running) |

---

## 2. Local File Changes Made

All files below were created or modified as part of this deployment setup.

### `Dockerfile.frontend`
```dockerfile
FROM node:22-alpine AS builder
WORKDIR /app
COPY package*.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM nginx:alpine
COPY --from=builder /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
EXPOSE 80
```
**Why:** Multi-stage build — stage 1 compiles React with Node.js, stage 2 copies only
the built `dist/` into a tiny Nginx image. The final image has no Node.js in it,
keeping it small and secure.  
**Why Node 22:** Vite 7 requires Node ≥ 20.19 (uses `crypto.hash` API not available
in Node 18). Using Node 22 avoids `crypto.hash is not a function` at build time.

---

### `Dockerfile.backend`
```dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ ./backend/
ENV PYTHONPATH=/app/backend
EXPOSE 8000
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
```
**Why `PYTHONPATH=/app/backend`:** All internal imports use `from db.pool import ...`
(not `from backend.db.pool import ...`). Setting PYTHONPATH to `/app/backend` makes
Python resolve those imports correctly without any code changes.  
**Why `backend.main:app` in CMD:** The working directory is `/app`, so Python finds
`backend/main.py` as the `backend.main` module. `backend/main.py` then adds itself
to `sys.path` on startup, enabling all subsequent internal imports.

---

### `Dockerfile.chunker`
```dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ ./backend/
ENV PYTHONPATH=/app/backend
CMD ["python", "-m", "chunker.main"]
```
**Why:** Runs `backend/chunker/main.py` as a standalone async worker. It connects
to the same Oracle DB as the backend and polls the `ingest_queue` table for pending
documents to process. Uses the same `requirements.txt` as the backend because it
shares the same libraries (oracledb, cohere, pymupdf, etc.).

---

### `Dockerfile.trainer`
```dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ ./backend/
ENV PYTHONPATH=/app/backend
CMD ["python", "-m", "my_agents.trainer.main"]
```
**Why:** Runs `backend/my_agents/trainer/main.py` on a 60-second polling loop.
Checks for agent conversations that have been rated, synthesises behavioral
summaries via Cohere, and writes proposals back to the DB for user approval.

---

### `nginx.conf`
```nginx
server {
    listen 80;
    root /usr/share/nginx/html;
    index index.html;

    location / {
        try_files $uri $uri/ /index.html;
    }

    location /api/ {
        proxy_pass http://backend:8000/;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header Connection "";
        proxy_buffering off;
        proxy_read_timeout 1800s;
    }

    location /schedulingagent/ {
        proxy_pass http://backend:8000/schedulingagent/;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header Connection "";
        proxy_buffering off;
        proxy_read_timeout 1800s;
    }
}
```
**Why `proxy_buffering off`:** The RAG assistant, Orchestrator, and My Agents all
stream responses using Server-Sent Events (SSE). By default Nginx buffers proxy
responses, which means the browser receives nothing until the entire response is
complete — SSE tokens appear all at once instead of word by word. Disabling buffering
lets each token pass through immediately.  
**Why `proxy_read_timeout 1800s`:** The default Nginx timeout is 60 seconds. Long
RAG or scheduling responses can take longer than that, causing the connection to drop
mid-stream. 1800s (30 minutes) gives ample headroom.  
**Why `proxy_http_version 1.1` + `Connection ""`:** HTTP/1.0 (Nginx default for
proxying) closes the connection after each response. HTTP/1.1 with an empty
`Connection` header enables keep-alive, which is required for SSE to work correctly.

---

### `.dockerignore`
Excludes from all Docker build contexts:
- `venv/`, `node_modules/` — not needed inside images
- `.env`, `.oci/`, `wallet/`, `*.pem` — secrets must never be baked into images
- `dist/`, `.vite/` — each image builds its own frontend assets
- `__pycache__/`, `*.pyc` — Python cache files
- `docs/`, `scripts/`, `README.md` — not needed at runtime

---

### `docker-compose.yml`
Defines all 4 services with:
- `build:` context pointing to each Dockerfile (for local builds)
- `image:` pointing to OCIR (for pulling on the VM)
- `env_file: .env` for credentials
- Volume mounts for the Oracle wallet and OCI config (injected at runtime, never baked in)
- `environment:` block overrides `ORACLE_WALLET_DIR` and `OCI_CONFIG_FILE` to use
  container-internal paths (`/oracle/wallet` and `/root/.oci/config`) regardless of
  what the `.env` file says

**Why mount wallet and OCI config as volumes?**  
These contain cryptographic keys and certificates. Baking them into the Docker image
would expose them in the image layer history and in OCIR. Mounting them from the host
at runtime means they never leave the VM.

---

### `.github/workflows/deploy.yml`

GitHub Actions workflow that replaces OCI's Deployment Pipeline for the CD step.

**Trigger:** Push to `main`

**Jobs:** Single job `build-and-deploy` running on `ubuntu-latest`:
1. Checks out the repo
2. Logs in to OCIR using the `OCIR_AUTH_TOKEN` secret
3. Builds and pushes each of the 4 images sequentially
4. Uses `appleboy/ssh-action` to SSH into the VM and run `deploy.sh`

**Why not OCI Deployment Pipeline?**  
`VM.Standard.E2.1.Micro` does not support the Oracle Cloud Agent DevOps plugin,
which OCI's Deployment Pipeline requires to execute commands on the instance.
GitHub Actions SSH is the direct equivalent with no shape restrictions.

---

### `build_spec.yaml`
OCI DevOps build specification. Runs on OCI's managed build agent when triggered.

**What it does:**
1. Logs in to OCIR using the auth token from Vault
2. Builds each Docker image using its Dockerfile
3. Tags each image as `latest`
4. Pushes to OCIR

**Key fix — vaultVariables must use the secret OCID, not the secret name:**
```yaml
vaultVariables:
  OCIR_AUTH_TOKEN: ocid1.vaultsecret.oc1.me-jeddah-1.amaaaaaa...   # OCID, not name
```
OCI documentation shows the name but the build agent requires the OCID. Using the
name causes `OCID doesn't match expected pattern` at runtime.

---

### `scripts/deploy.sh`
Shell script that runs on the VM to pull and restart containers.

```bash
#!/usr/bin/env bash
# Usage: ./scripts/deploy.sh [image-tag]   (default: latest)
# Required env var: OCIR_AUTH_TOKEN
```

**What it does:**
1. Logs in to OCIR with the auth token
2. Pulls all 4 images
3. Runs `docker compose down` (graceful 30s shutdown)
4. Runs `docker compose up -d` (detached — runs in background)
5. Prints `docker compose ps` to confirm all containers are running

**Why `docker compose down` before `up`?**  
`docker compose up -d` on its own will only restart containers whose image changed.
`down` first ensures a clean state — old containers are removed, volumes are not
affected, and the new containers start fresh.

---

## 3. How Docker Images Work (Mental Model)

```
Your local machine
      │
      │  git push → main
      ▼
GitHub repository
      │
      │  webhook triggers OCI DevOps
      ▼
OCI Build Pipeline (managed build agent)
      │  runs build_spec.yaml:
      │  - docker build Dockerfile.frontend → push to OCIR
      │  - docker build Dockerfile.backend  → push to OCIR
      │  - docker build Dockerfile.chunker  → push to OCIR
      │  - docker build Dockerfile.trainer  → push to OCIR
      ▼
OCI Container Registry (OCIR)
      me-jeddah-1.ocir.io/ax17m47hnal7/
      ├── hrsd-frontend:latest
      ├── hrsd-backend:latest
      ├── hrsd-chunker:latest
      └── hrsd-trainer:latest
      │
      │  SSH into VM → run scripts/deploy.sh
      │  (automated via Deployment Pipeline once Step 8 is done)
      ▼
OCI Compute VM (hrsd-production-vm, 144.24.221.58)
      docker compose pull → gets latest images
      docker compose up -d → 4 containers running
      │
      ▼
Site live at http://144.24.221.58
```

**For local testing (without CI/CD):**
```powershell
# Build all 4 images locally
docker compose build

# Run the full stack
$env:WALLET_HOST_DIR = "C:\Users\ThinkPad\Desktop\Work\Oracle\Wallet_hrsdaidev"
$env:OCI_CONFIG_HOST_DIR = "C:\Users\ThinkPad\.oci"
docker compose up

# Site at http://localhost, API at http://localhost/api
```

---

## 4. OCI Prerequisites — Dynamic Group & Policies

> **Status:** ✅ Completed before this guide was written.

**What:** A Dynamic Group is an OCI IAM concept that lets you grant permissions to
OCI resources (like build agents) the same way you grant permissions to users.

**Why needed:** The OCI DevOps build agent needs permission to:
- Push images to OCIR
- Read secrets from Vault
- Trigger deployments

**Where in OCI Console:**  
`Identity & Security → Identity → Dynamic Groups → Create Dynamic Group`

**Rule used:**
```
All {resource.type = 'devopsdeploypipeline', resource.compartment.id = '<compartment-ocid>'}
All {resource.type = 'devopsbuildpipeline', resource.compartment.id = '<compartment-ocid>'}
```

**Policy created:**  
`Identity & Security → Identity → Policies → Create Policy`
```
Allow dynamic-group <group-name> to manage repos in compartment <compartment>
Allow dynamic-group <group-name> to read secret-bundles in compartment <compartment>
Allow dynamic-group <group-name> to manage devops-family in compartment <compartment>
```

---

## 5. Step 1 — OCI Notification Topic

> **Status:** ✅ Complete

**Why:** OCI DevOps Projects require a Notification Topic to be created first.
The topic is where OCI sends build/deploy status messages (success, failure, etc.).
You cannot create a DevOps Project without one.

**Where in OCI Console:**  
`Developer Services → Application Integration → Notifications → Topics → Create Topic`

**Settings used:**
| Field | Value |
|---|---|
| Name | `hrsd-cicd-notifications` |
| Compartment | `danazakarneh9 (root)` |
| Region | `me-jeddah-1` |

Save the **Topic OCID** — needed when creating the DevOps Project.

---

## 6. Step 2 — OCI DevOps Project

> **Status:** ✅ Complete

**Why:** The DevOps Project is the container for all CI/CD resources — build pipelines,
deployment pipelines, connections, triggers, and artifacts all live inside one project.

**Where in OCI Console:**  
`Developer Services → DevOps → Projects → Create Project`

**Settings used:**
| Field | Value |
|---|---|
| Name | `hrsd-ai-executive-office` |
| Notification Topic | `hrsd-cicd-notifications` |
| Compartment | `danazakarneh9 (root)` |

---

## 7. Step 3 — OCIR Auth Token + Vault Secret

> **Status:** ✅ Complete

**Why:** `docker login` to OCIR requires a username and password. For OCI, the
password is not your account password — it is a dedicated **Auth Token** generated
from your user settings. Storing it in OCI Vault means the build pipeline can
retrieve it without hardcoding it anywhere in the codebase.

**Part A — Generate the Auth Token:**  
`Identity & Security → Identity → Users → <your user> → Auth Tokens → Generate Token`
- Description: `hrsd-ocir-push`
- **Copy the token immediately — it is shown only once.**

**Part B — Store in Vault:**  
`Identity & Security → Vault → <your vault> → Secrets → Create Secret`
| Field | Value |
|---|---|
| Name | `hrsd-ocir-auth-token` |
| Vault | your existing vault |
| Encryption key | your existing key |
| Secret contents | paste the auth token |

> **Critical:** In `build_spec.yaml`, `vaultVariables` must reference the secret by its
> **OCID** (not its name). Get the OCID from the secret detail page after creating it:
> ```yaml
> vaultVariables:
>   OCIR_AUTH_TOKEN: ocid1.vaultsecret.oc1.me-jeddah-1.amaaaaaa737iviyaggcuqps5pq3a5m2xzd3c2py55crki5wrpjm67x4tqnoq
> ```

---

## 8. Step 4 — OCI Container Registry Repositories

> **Status:** ✅ Complete

**Why:** Before you can push a Docker image to OCIR, the repository (the named slot
for that image) must exist. If it doesn't exist, `docker push` fails with a 404.

**Where in OCI Console:**  
`Developer Services → Container Registry → Create Repository` (repeat 4 times)

**Repositories created:**
| Repository name | Visibility | Full path |
|---|---|---|
| `hrsd-frontend` | Private | `me-jeddah-1.ocir.io/ax17m47hnal7/hrsd-frontend` |
| `hrsd-backend` | Private | `me-jeddah-1.ocir.io/ax17m47hnal7/hrsd-backend` |
| `hrsd-chunker` | Private | `me-jeddah-1.ocir.io/ax17m47hnal7/hrsd-chunker` |
| `hrsd-trainer` | Private | `me-jeddah-1.ocir.io/ax17m47hnal7/hrsd-trainer` |

**Why Private?** These images contain your application code. Public repositories
would expose your code to anyone on the internet.

---

## 9. Step 5 — GitHub External Connection

> **Status:** ✅ Complete

**Why:** OCI DevOps needs to access your GitHub repository to read `build_spec.yaml`
and clone the source code for building. The External Connection stores the GitHub
Personal Access Token (PAT) securely so OCI can authenticate with GitHub.

**Pre-requisite — GitHub PAT:**  
In GitHub: `Settings → Developer settings → Personal access tokens → Generate new token`
- Scopes needed: `repo` (full repository access)
- Store the token in OCI Vault as `hrsd-github-pat`

**Where in OCI Console:**  
`Developer Services → DevOps → <your project> → Connections → Create Connection`

**Settings used:**
| Field | Value |
|---|---|
| Name | `hrsd-github-connection` |
| Type | GitHub |
| Personal Access Token | select `hrsd-github-pat` from Vault |

---

## 10. Step 6 — Build Pipeline

> **Status:** ✅ Complete — all 4 images are in OCIR

**Why:** The Build Pipeline is the CI part of CI/CD. Every time code is pushed to
`main`, this pipeline runs `build_spec.yaml`, which builds all 4 Docker images and
pushes them to OCIR. This ensures OCIR always has an up-to-date image matching the
latest code.

**Where in OCI Console:**  
`Developer Services → DevOps → <your project> → Build Pipelines → Create Build Pipeline`

**Settings used:**
| Field | Value |
|---|---|
| Name | `hrsd-build-pipeline` |
| Compartment | `danazakarneh9 (root)` |

**Stage added — Managed Build:**
| Field | Value |
|---|---|
| Stage type | Managed Build |
| Build source connection | `hrsd-github-connection` |
| Repository | `hrsd-ai-executive-office` |
| Branch | `main` |
| Build spec file path | `build_spec.yaml` |

> **Note on Deliver Artifacts stage:** This stage is optional for our setup.
> `build_spec.yaml` already runs `docker push` directly in the build steps, so
> images are in OCIR without needing a Deliver Artifacts stage.

**To run the pipeline manually (first time or to test):**  
`Build Pipelines → hrsd-build-pipeline → Run now`  
After ~10 minutes all 4 images appear in Container Registry with the `latest` tag.

---

## 11. Step 7 — OCI Compute VM Setup

> **Status:** ✅ Complete — VM running at 144.24.221.58

### 11a — Create the Compute Instance

**Shape used:** VM.Standard.E2.1.Micro (Always Free, x86, 1 OCPU, 1 GB RAM)

> **Why not A1.Flex?** A1.Flex (Ampere ARM) is the preferred Always Free shape —
> 4 OCPU / 24 GB RAM at no cost. However, `me-jeddah-1` has no available A1.Flex
> capacity right now. We used E2.1.Micro as a working fallback and added 4 GB swap
> to compensate for the 1 GB RAM limit. When A1.Flex capacity opens up (try
> late-night Saudi time), create a new instance with that shape.

**Where in OCI Console:**  
`Compute → Instances → Create Instance`

> **Important — create VCN first:** Before creating the instance, create the VCN
> separately using the wizard. Do NOT create it inline during instance creation —
> the inline option skips the Internet Gateway and the Public IPv4 field will be
> greyed out (instance gets no public IP).
>
> `Networking → Virtual Cloud Networks → Start VCN Wizard → Create VCN with Internet Connectivity`  
> VCN name: `hrsd-vcn`, accept default CIDRs.

**Settings:**
| Field | Value |
|---|---|
| Name | `hrsd-production-vm` |
| Compartment | `danazakarneh9 (root)` |
| Availability domain | AD-1 |
| Image | Canonical Ubuntu 22.04 |
| Shape | `VM.Standard.E2.1.Micro` |
| VCN | `hrsd-vcn` (select existing — created by wizard above) |
| Subnet | `Public Subnet-hrsd-vcn` |
| Public IPv4 | ✅ Automatically assign |
| SSH keys | Download generated key pair → save as `C:\Users\ThinkPad\.ssh\hrsd_vm.key` |

**After instance launches — open port 80:**  
On the instance page → click the **Subnet** link → **Security Lists** →
**Default Security List for hrsd-vcn** → **Add Ingress Rules:**
| Source CIDR | Protocol | Port |
|---|---|---|
| `0.0.0.0/0` | TCP | `80` |
| `0.0.0.0/0` | TCP | `443` |

Port 22 (SSH) is open by default.

**SSH:**
```powershell
ssh -i "C:\Users\ThinkPad\.ssh\hrsd_vm.key" ubuntu@144.24.221.58
```

---

### 11b — Add Swap (Required for E2.1.Micro)

The 1 GB RAM on E2.1.Micro is not enough to run 4 Docker containers. Without swap,
containers get OOM-killed. Add 4 GB swap on the VM:

```bash
sudo fallocate -l 4G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile

# Make swap permanent across reboots
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab

# Verify
free -h   # should show ~4G under Swap
```

---

### 11c — Upload Oracle Wallet

**Why:** The Oracle Autonomous Database uses mTLS (mutual TLS) authentication.
The wallet contains the certificates, private keys, and connection strings
(`tnsnames.ora`, `sqlnet.ora`, `cwallet.sso`, etc.) that `oracledb` needs to
establish a secure connection. Without this, the backend and workers cannot
connect to the database.

**Local wallet path:** `C:\Users\ThinkPad\Desktop\Work\Oracle\Wallet_hrsdaidev\`  
**VM destination:** `/opt/oracle/wallet/`

```powershell
# Create the staging directory on the VM first
ssh -i "C:\Users\ThinkPad\.ssh\hrsd_vm.key" ubuntu@144.24.221.58 "mkdir -p /tmp/wallet"

# Upload all wallet files
scp -r -i "C:\Users\ThinkPad\.ssh\hrsd_vm.key" `
    "C:\Users\ThinkPad\Desktop\Work\Oracle\Wallet_hrsdaidev\." `
    ubuntu@144.24.221.58:/tmp/wallet/
```

On the VM:
```bash
sudo mkdir -p /opt/oracle/wallet

# Note: scp copies files directly into /tmp/wallet/ (no subdirectory)
sudo mv /tmp/wallet/* /opt/oracle/wallet/
sudo chmod 600 /opt/oracle/wallet/*
ls /opt/oracle/wallet/   # should list ~9 files (cwallet.sso, tnsnames.ora, etc.)
```

> **Why `mv /tmp/wallet/*` (not `mv /tmp/wallet/Wallet_hrsdaidev/*`):**  
> `scp -r source/.` copies the files directly into the target directory.
> There is no `Wallet_hrsdaidev/` subdirectory created inside `/tmp/wallet/`.
> Using the subdirectory path would cause `mv: no such file or directory`.

---

### 11d — Upload OCI Config + API Key

**Why:** The OCI Python SDK (used by the backend for Object Storage operations)
authenticates using a config file and an RSA private key. The config tells the SDK
your tenancy OCID, user OCID, fingerprint, and region. The key file is used to sign
API requests.

**Local paths:**
- Config: `C:\Users\ThinkPad\.oci\config`
- API key: `C:\Users\ThinkPad\.oci\oci_api_key.pem`

```powershell
# Create staging directory
ssh -i "C:\Users\ThinkPad\.ssh\hrsd_vm.key" ubuntu@144.24.221.58 "mkdir -p /tmp/oci"

# Upload config and key
scp -i "C:\Users\ThinkPad\.ssh\hrsd_vm.key" `
    "C:\Users\ThinkPad\.oci\config" `
    ubuntu@144.24.221.58:/tmp/oci/config

scp -i "C:\Users\ThinkPad\.ssh\hrsd_vm.key" `
    "C:\Users\ThinkPad\.oci\oci_api_key.pem" `
    ubuntu@144.24.221.58:/tmp/oci/oci_api_key.pem
```

On the VM:
```bash
sudo mkdir -p /root/.oci
sudo mv /tmp/oci/config /root/.oci/config
sudo mv /tmp/oci/oci_api_key.pem /root/.oci/oci_api_key.pem

# Explicit chmod — glob fails as ubuntu user reading /root/.oci/
sudo chmod 600 /root/.oci/config /root/.oci/oci_api_key.pem

# Fix the key_file path — it points to your Windows path, must become the Linux path
sudo sed -i 's|key_file=.*|key_file=/root/.oci/oci_api_key.pem|' /root/.oci/config

# Verify the fix
cat /root/.oci/config
# Should show: key_file=/root/.oci/oci_api_key.pem
```

---

### 11e — Install Docker and Clone Repo

```bash
# Install Docker on Ubuntu 22.04 (from official Docker repo, not Ubuntu's outdated package)
sudo apt-get update
sudo apt-get install -y ca-certificates curl gnupg
sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | \
    sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
sudo chmod a+r /etc/apt/keyrings/docker.gpg

echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] \
https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | \
sudo tee /etc/apt/sources.list.d/docker.list > /dev/null

sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin

sudo systemctl enable --now docker
sudo usermod -aG docker ubuntu   # allow ubuntu user to run docker without sudo
newgrp docker

# Clone the repository
sudo git clone https://github.com/mohammadalkhatibext-del/hrsd-ai-executive-office.git /opt/hrsd
sudo chown -R ubuntu:ubuntu /opt/hrsd
cd /opt/hrsd
```

> **Why not `sudo apt install docker.io`?** Ubuntu's default `docker.io` package is
> outdated. It does not include `docker-compose-plugin` (the `docker compose` subcommand),
> only the old standalone `docker-compose`. Always add the official Docker apt repo first.

---

### 11f — Create `.env` on the VM

```bash
sudo nano /opt/hrsd/.env
```

Paste the following (fill in your values):

```env
ORACLE_USER=hrsdapp
ORACLE_PASSWORD='<your-db-password>'
ORACLE_DSN=hrsdaidev_tp
ORACLE_WALLET_PASSWORD='<your-wallet-password>'
OCI_NAMESPACE=ax17m47hnal7
OCI_BUCKET_NAME=hrsd-ai-documents
COHERE_API_KEY=<your-key>
COHERE_MODEL=command-a-03-2025
COHERE_EMBED_MODEL=embed-v4.0
JWT_SECRET_KEY=<long-random-string>
JWT_ALGORITHM=HS256
ASYNC_INGEST=true
```

> **Do NOT include** `ORACLE_WALLET_DIR` or `OCI_CONFIG_FILE` in this file.
> `docker-compose.yml` overrides those with the container-internal paths
> `/oracle/wallet` and `/root/.oci/config` automatically via the `environment:` block,
> which takes priority over `env_file:`.

> **Always single-quote passwords** — `python-dotenv` treats `$` as variable
> interpolation and `#` as a comment. A password like `Dev_2026$$##` without quotes
> silently becomes `Dev_2026$`, causing Oracle to reject the connection.

Save: `Ctrl+O` → `Enter` → `Ctrl+X`

---

### 11g — First-Time Oracle Schema Check

Before deploying, verify that all required tables exist in the Oracle DB.
Log in to **Oracle Database Actions → SQL** (as `hrsdapp`) and run:

```sql
SELECT table_name FROM user_tables ORDER BY table_name;
```

Expected tables:
- `CHAT_HISTORY`
- `CUSTOM_AGENTS`
- `INGEST_QUEUE`
- `KNOWLEDGE_BASE_VECTORS`
- `USERS`

If `INGEST_QUEUE` is missing, run the migration:
```
scripts/migrations/2026-05-03_add_ingest_queue.sql
```

> **Why a separate table for the queue?** The chunker worker needs an async job queue
> so document uploads return immediately (202 status) instead of making the user wait
> for the full PDF parsing + embedding pipeline. `ingest_queue` holds pending jobs;
> the chunker polls it every 10 seconds, processes them one at a time, and marks
> them `done` or `failed`. The alternative (doing this in the `knowledge_base_vectors`
> table via status columns) would require locking and polling on the same table that
> serves live vector queries — a bad mix.

---

### 11h — Deploy (Smoke Test)

```bash
cd /opt/hrsd
export OCIR_AUTH_TOKEN="<your-ocir-auth-token>"
bash scripts/deploy.sh
```

Expected output:
```
==> Logging in to OCI Container Registry...
Login Succeeded
==> Pulling images...
==> Restarting services...
==> Deployment complete.
NAME       STATUS
frontend   running
backend    running
chunker    running
trainer    running
```

Site live at: `http://144.24.221.58`  
Login with: `user1` / `Password1!`

**Useful commands on the VM:**
```bash
# See all container logs
docker compose -f /opt/hrsd/docker-compose.yml logs -f

# See one container
docker compose -f /opt/hrsd/docker-compose.yml logs backend --tail=50

# Restart everything after a code push
cd /opt/hrsd && sudo git pull origin main
export OCIR_AUTH_TOKEN="..."
bash scripts/deploy.sh

# Check container status
docker compose -f /opt/hrsd/docker-compose.yml ps
```

---

## 12. Step 8 — GitHub Actions Deploy Workflow

> **Status:** ✅ Complete — `.github/workflows/deploy.yml` live and verified

**Why GitHub Actions instead of OCI Deployment Pipeline:**  
The OCI Cloud Agent **DevOps plugin** is not supported on `VM.Standard.E2.1.Micro`
(the Always Free shape). Without the plugin, OCI's Deployment Pipeline cannot reach
the VM. GitHub Actions with SSH is the equivalent and works on any shape.

**File:** `.github/workflows/deploy.yml`

**What it does on every push to `main`:**
1. Logs in to OCIR using `OCIR_AUTH_TOKEN` secret
2. Builds and pushes all 4 images (`hrsd-frontend`, `hrsd-backend`, `hrsd-chunker`, `hrsd-trainer`) tagged `:latest`
3. SSHes into `ubuntu@144.24.221.58` using `VM_SSH_PRIVATE_KEY` secret
4. Runs `bash /opt/hrsd/scripts/deploy.sh` on the VM

**To watch a run:**  
`github.com/mohammadalkhatibext-del/HRSD-AI-Executive-Office → Actions → Build & Deploy`

> **Note on OCI DevOps Build Pipeline:** The OCI build pipeline (`hrsd-build-pipeline`,
> `build_spec.yaml`) still exists in OCI DevOps but is no longer the primary CI path.
> GitHub Actions now handles both build and deploy. The OCI pipeline can be used as a
> manual fallback if needed.

---

## 13. Step 9 — Secrets Configuration

> **Status:** ✅ Complete

**Why:** GitHub Actions needs credentials to push to OCIR and SSH into the VM.
These are stored as encrypted GitHub repository secrets — never in the codebase.

**Where in GitHub:**  
`Repository → Settings → Secrets and variables → Actions`

**Secrets configured:**

| Secret name | What it holds |
|---|---|
| `GHCR_TOKEN` | GitHub PAT with `repo` + `read:packages` scopes — VM uses this to `docker login ghcr.io` and pull images |
| `VM_SSH_PRIVATE_KEY` | Full SSH private key (including `-----BEGIN/END-----` lines) for `ubuntu@144.24.221.58` |

> **Security note:** Never paste private keys into chat or commit them to the repo.
> The `VM_SSH_PRIVATE_KEY` is the SSH key pair downloaded from OCI when the instance
> was created (typically saved as `C:\Users\ThinkPad\.ssh\hrsd_vm.key`).
> The `GHCR_TOKEN` is a GitHub Personal Access Token — regenerate it from GitHub Settings → Developer settings → Personal access tokens if it expires.

---

## 14. Key Paths & Credentials Reference

| What | Your local path | Container / VM path |
|---|---|---|
| Oracle wallet | `C:\Users\ThinkPad\Desktop\Work\Oracle\Wallet_hrsdaidev\` | `/opt/oracle/wallet/` |
| OCI config | `C:\Users\ThinkPad\.oci\config` | `/root/.oci/config` |
| OCI API key | `C:\Users\ThinkPad\.oci\oci_api_key.pem` | `/root/.oci/oci_api_key.pem` |
| VM SSH private key | `C:\Users\ThinkPad\.ssh\hrsd_vm.key` | — |
| App directory | — | `/opt/hrsd/` |
| `.env` file | `.env` (local, git-ignored) | `/opt/hrsd/.env` |
| Deploy script | `scripts\deploy.sh` | `/opt/hrsd/scripts/deploy.sh` |

**OCI identifiers:**
| What | Value |
|---|---|
| Region | `me-jeddah-1` |
| OCIR endpoint | `me-jeddah-1.ocir.io` |
| Namespace | `ax17m47hnal7` |
| Compartment | `danazakarneh9 (root)` |
| Admin email | `danazakarneh9@gmail.com` |
| DevOps project | `hrsd-ai-executive-office` |
| Notification topic | `hrsd-cicd-notifications` |
| Vault secret (OCIR) | `hrsd-ocir-auth-token` |
| Vault secret (GitHub) | `hrsd-github-pat` |
| VM public IP | `144.24.221.58` |
| VM shape | `VM.Standard.E2.1.Micro` |

**Docker image paths in ghcr.io:**
```
ghcr.io/mohammadalkhatibext-del/hrsd-frontend:latest
ghcr.io/mohammadalkhatibext-del/hrsd-backend:latest
ghcr.io/mohammadalkhatibext-del/hrsd-chunker:latest
ghcr.io/mohammadalkhatibext-del/hrsd-trainer:latest
```

---

## 15. Troubleshooting

### Lessons Learned During First Deployment (2026-05-04/05)

| # | Symptom | Root Cause | Fix |
|---|---|---|---|
| 1 | `OCID doesn't match expected pattern: hrsd-ocir-auth-token` | `vaultVariables` expects the secret **OCID** (`ocid1.vaultsecret...`), not the secret name | Replace the name with the full OCID in `build_spec.yaml` |
| 2 | `invalid reference format: ${OCI_BUILD_RUN_ID}` | Variables in `env.variables` block are literal strings — predefined OCI vars are not expanded there | Remove `IMAGE_TAG` from the variables block; use only `latest` tag |
| 3 | `crypto.hash is not a function` in Vite build | `Dockerfile.frontend` used `node:18-alpine`; Vite 7 requires Node ≥ 20.19 | Change base image to `node:22-alpine` |
| 4 | `ORACLE_DSN or ORACLE_USER is not set` after correct `.env` | `docker compose restart` reuses the old container environment — it does **not** re-read `.env` | Always use `docker compose down && docker compose up -d` to pick up `.env` changes |
| 5 | Same error after `down && up` | Stray `x` at the start of the first line in `.env` (`xORACLE_USER` instead of `ORACLE_USER`) — introduced when pasting into `nano` | `sudo sed -i 's/^xORACLE_USER/ORACLE_USER/' /opt/hrsd/.env` |
| 6 | `chmod: cannot access '/root/.oci/*': No such file or directory` | Shell glob `*` is expanded before `sudo` runs; ubuntu cannot read `/root/.oci/` so glob fails | Use explicit filenames: `sudo chmod 600 /root/.oci/config /root/.oci/oci_api_key.pem` |
| 7 | A1.Flex: "Out of capacity" | Ampere capacity is limited in `me-jeddah-1` | Used E2.1.Micro + 4 GB swap as working fallback; retry A1.Flex at off-peak hours |
| 8 | `mv: cannot stat '/tmp/wallet/Wallet_hrsdaidev/*'` | `scp -r source/.` copies files directly into the target, no subdirectory is created | Use `mv /tmp/wallet/* /opt/oracle/wallet/` (no subdirectory in the path) |
| 9 | Public IPv4 greyed out — instance has no public IP | VCN created inline during instance creation skips the Internet Gateway | Create the VCN separately first using `VCN Wizard → Create VCN with Internet Connectivity` |
| 10 | `ORA-00942: table or view "HRSDAPP"."INGEST_QUEUE" does not exist` | Table was never created in Oracle (migration not applied); must be run once per DB | Open Database Actions → SQL as `hrsdapp`, run `scripts/migrations/2026-05-03_add_ingest_queue.sql` |
| 11 | Chunker still shows ORA-00942 after table created | Docker logs were showing pre-restart errors; table creation was actually successful | Run `docker compose logs chunker --tail=10` after 15s to see fresh output; verify with `SELECT COUNT(*) FROM user_tables WHERE table_name = 'INGEST_QUEUE'` |
| 12 | OCI Deployment Pipeline — DevOps plugin not listed in Oracle Cloud Agent | `VM.Standard.E2.1.Micro` does not support the Oracle Cloud Agent DevOps plugin; the plugin simply does not appear in the list | Use GitHub Actions with `appleboy/ssh-action` instead — achieves the same SSH-based deploy with no shape restrictions |

---

### "Out of capacity for VM.Standard.A1.Flex"
A1.Flex capacity in `me-jeddah-1` fills up quickly. Retry at off-peak hours (late night /
early morning Saudi time). In the meantime, E2.1.Micro with 4 GB swap is a working
fallback — all 4 containers run, but expect slower responses due to swap usage.

### SSE streams not working through Nginx
Ensure `nginx.conf` has `proxy_buffering off` and `proxy_read_timeout 1800s` on
the `/api/` and `/schedulingagent/` location blocks. Without these, token streaming
appears broken (all tokens arrive at once or the connection times out).

### `ORACLE_WALLET_DIR` not picked up inside containers
The `docker-compose.yml` `environment:` block overrides this to `/oracle/wallet`.
Do not set it in `.env` — the compose file value takes precedence and the wallet
is mounted from the host via the volume binding.

### `docker login` fails on VM
Make sure `OCIR_AUTH_TOKEN` is set in the shell before running `deploy.sh`.
The token is your OCI Auth Token (not your OCI account password, not the GitHub PAT).
It is stored in Vault under `hrsd-ocir-auth-token`.

### Backend container starts but DB connections fail
1. Verify the wallet files are in `/opt/oracle/wallet/` on the VM (~9 files)
2. Verify `/root/.oci/config` has `key_file=/root/.oci/oci_api_key.pem` (Linux path, not Windows)
3. Check `ORACLE_DSN=hrsdaidev_tp` — use `_tp` suffix, not `_high` or `_medium`
   (Always Free DB hits session limits on `_medium`)
4. Run `docker compose -f /opt/hrsd/docker-compose.yml logs backend` to see the actual error

### Images not found when pulling on VM
Run the build pipeline manually first:  
`DevOps → Build Pipelines → hrsd-build-pipeline → Run now`  
Wait ~10 minutes, then check Container Registry for the `latest` tag.

### Containers OOM-killed on E2.1.Micro
The VM has 1 GB RAM. If swap was not added, Docker containers will be killed when
memory runs out. Add 4 GB swap (see Step 11b). After adding swap, redeploy:
```bash
docker compose -f /opt/hrsd/docker-compose.yml down
docker compose -f /opt/hrsd/docker-compose.yml up -d
```
