# Devoteam AI Executive Office — Deployment Guide (Demo Environment)

> ## ⚠️ AGENT: READ THIS FIRST — THIS FILE OVERRIDES `DEPLOYMENT.md`
>
> This repo also contains `DEPLOYMENT.md`, inherited from the upstream HRSD project.
> **That file describes a DIFFERENT environment and is wrong for this repo.** It claims the
> site is at `144.24.221.58` and that pushing to `main` triggers a GitHub Actions deploy.
> Neither is true here. Where the two files disagree, **this one wins.** Commit this to memory.
>
> **Status:** ✅ **LIVE and verified** at **http://79.72.13.12** (deployed 2026-08-13)
> **Repo:** `github.com/mohammadalkhatibext-del/devoteam_hrsd_rebrand`, branch **`rebrand/devoteam`**
> **Upstream:** `github.com/omarmalkawi-devo/Devoteam-AI-Executive-Office`, same branch name
> **Local clone:** `C:\Users\ThinkPad\Desktop\Work\Devoteam_HRSD\Devoteam-AI-Executive-Office`
> **Nature of the rebrand:** colors only — application logic is identical to upstream HRSD.

---

## 0. TL;DR — the two facts that matter most

1. **This deployment is on `79.72.13.12`. A different, unrelated deployment is on `144.24.221.58`.** Never touch the second one. It is a live management-facing demo for a different brand, with its own repo and its own CI/CD.
2. **Images must be tagged `:rebrand`, never `:latest`.** Both deployments share the GHCR namespace `ghcr.io/mohammadalkhatibext-del`, and `:latest` belongs to the *other* one. The compose file enforces this — see §6.

---

## 1. Environment Map

| | **This demo (ours)** | Other deployment (do not touch) |
|---|---|---|
| Brand | Devoteam rebrand | HRSD original |
| URL | **http://79.72.13.12** | http://144.24.221.58 |
| VM name | `hrsd-demo-vm` | `hrsd-production-vm` |
| App directory | `/opt/hrsd-demo/` | `/opt/hrsd/` |
| Image tag | **`:rebrand`** | `:latest` |
| Deploy method | manual (`docker save` over SSH) | GitHub Actions on push to `main` |
| Repo / branch | `devoteam_hrsd_rebrand` / `rebrand/devoteam` | `HRSD-AI-Executive-Office` / `main` |

### VM specification

| Field | Value |
|---|---|
| Public IP | **79.72.13.12** |
| Private IP | 10.0.0.140 |
| Shape | `VM.Standard.E2.1.Micro` (Always Free, x86, 1 OCPU, 956 MB RAM) |
| Swap | 4 GB at `/swapfile`, persisted in `/etc/fstab` — **mandatory**, the stack OOMs without it |
| OS | Ubuntu 22.04.5 LTS |
| AD / FD | AD-1 / FD-3 |
| Created | 2026-08-13 |
| Docker | 29.7.2 |
| Compose | v5.4.0 |
| SSH | `ssh -i "C:\Users\ThinkPad\.ssh\hrsd_vm.key" ubuntu@79.72.13.12` (no passphrase) |

### OCI account

| What | Value |
|---|---|
| Account | `danazakarneh9@gmail.com` |
| Region | `me-jeddah-1` |
| Namespace | `ax17m47hnal7` |
| Compartment | `danazakarneh9 (root)` |
| VCN / Subnet | `hrsd-vcn` / `public subnet-hrsd-vcn` — **shared with the other VM**; ports 80/443 already open, no security-list work needed |
| Object Storage bucket | `hrsd-ai-documents` |

> This OCI account **cannot push to OCIR** (free-tier restriction). That is why images go via ghcr.io or direct SSH transfer. Do not try to reinstate OCIR.

---

## 2. Architecture

Four Docker containers behind Nginx.

```
Internet → :80
┌──────────────────────────────────────────┐
│ frontend  — Nginx + built React SPA      │
│   proxies /api/*            → backend:8000│
│   proxies /schedulingagent/* → backend:8000│
└───────────────┬──────────────────────────┘
                │ internal docker network
┌───────────────▼──────────────────────────┐
│ backend   — FastAPI :8000                │
│   auth, RAG, orchestrator, calendar,     │
│   custom agents                          │
└──────────────────────────────────────────┘
┌──────────────────────────────────────────┐
│ chunker   — worker, polls ingest_queue,  │
│   parses PDF/DOCX, embeds, writes vectors│
└──────────────────────────────────────────┘
┌──────────────────────────────────────────┐
│ trainer   — worker, polls rated chats,   │
│   synthesises behavior proposals         │
└──────────────────────────────────────────┘
```

`frontend` + `backend` alone are enough for a demo. Without `chunker`/`trainer` you only lose new-document ingestion and agent training.

**Stack:** Vite + React (JS) · FastAPI (Python 3.12) · Cohere `command-a-03-2025` + `embed-v4.0` · Oracle Autonomous DB 23ai (mTLS via wallet, `python-oracledb` thin mode) · OCI Object Storage.

---

## 3. What lives where on the VM

| Path | Contents | Notes |
|---|---|---|
| `/opt/hrsd-demo/docker-compose.yml` | compose file | copied from this repo, with the TAG guard applied (§6) |
| `/opt/hrsd-demo/.env` | all runtime config | `chmod 600`. **Not** a copy of the repo `.env` — see §5 |
| `/opt/oracle/wallet/` | Oracle wallet, 9 files | `chmod 600`; mounted read-only into containers at `/oracle/wallet` |
| `/root/.oci/config` + `oci_api_key.pem` | OCI SDK creds | `chmod 600`; `key_file=` rewritten to the Linux path |
| `/opt/hrsd-demo/ms_token_cache/` | MS Graph token cache | created by the volume mount |

**The repo is NOT cloned on the VM, and does not need to be.** The VM needs only `docker-compose.yml` and `.env`; the images carry the code.

---

## 4. How this was deployed (and how to redeploy)

There is **no CI/CD** for this environment. Deployment is a manual four-step loop. Total time after a code change: **~5 minutes**.

### Step 1 — Build (local, Windows)

```powershell
cd C:\Users\ThinkPad\Desktop\Work\Devoteam_HRSD\Devoteam-AI-Executive-Office
$env:REGISTRY = "ghcr.io/mohammadalkhatibext-del"
$env:TAG = "rebrand"
docker compose build
```

Windows builds `amd64`; the VM is x86 — architectures match, no `--platform` flag needed.

> If you ever create an A1.Flex (ARM) VM instead, you **must** cross-build or you get `exec format error`.

### Step 2 — Ship the images

**Method used (recommended): direct SSH transfer.** No registry, no PAT, no GitHub.

```bash
R=ghcr.io/mohammadalkhatibext-del
docker save $R/devoteam-frontend:rebrand $R/devoteam-backend:rebrand $R/devoteam-chunker:rebrand $R/devoteam-trainer:rebrand \
 | gzip -1 \
 | ssh -i "C:/Users/ThinkPad/.ssh/hrsd_vm.key" ubuntu@79.72.13.12 "gunzip | docker load"
```

Measured: **132 seconds** for all four images. Uplink to the VM benchmarked at **26 Mbps (3.2 MB/s)** — a 20 MB test file uploaded in 6 seconds.

> **Image sizes:** frontend 97.6 MB; backend/chunker/trainer 1.1 GB each but they share nearly all layers (same base, same `requirements.txt`), so `docker save` of all four together dedupes to ~1.2 GB uncompressed.

**Alternative: GHCR.** Requires a GitHub PAT with `write:packages`. Only worth it if you later wire up CI/CD.
```powershell
echo "<PAT>" | docker login ghcr.io -u mohammadalkhatibext-del --password-stdin
docker compose push
```
then on the VM: `docker compose pull`.

### Step 3 — Restart the stack

```bash
ssh -i "C:/Users/ThinkPad/.ssh/hrsd_vm.key" ubuntu@79.72.13.12
cd /opt/hrsd-demo
docker compose down && docker compose up -d
docker compose ps
```

Always `down && up`, never `restart` — `restart` reuses the old container environment and will not pick up `.env` changes.

No `export REGISTRY=…` / `export TAG=…` is needed: both live in `/opt/hrsd-demo/.env`, which compose reads automatically for interpolation.

### Step 4 — Verify (§8)

---

## 5. The `.env` file

Lives at `/opt/hrsd-demo/.env` on the VM. Derived from the local repo `.env` with these deliberate changes:

| Key | Treatment |
|---|---|
| `JWT_SECRET_KEY` | **Regenerated** — fresh 64-char random hex, unique to this VM |
| `ORACLE_WALLET_DIR` | **Removed** — held a Windows path |
| `OCI_CONFIG_FILE` | **Removed** — held a Windows path |
| `MS_TOKEN_CACHE_HOST_DIR` | Set to `/opt/hrsd-demo/ms_token_cache` |
| `REGISTRY` | `ghcr.io/mohammadalkhatibext-del` |
| `TAG` | `rebrand` |
| `ASYNC_INGEST` | `true` |
| everything else | copied unchanged |

### Why `ORACLE_WALLET_DIR` / `OCI_CONFIG_FILE` are removed

`docker-compose.yml` sets both in its `environment:` block, which takes precedence over `env_file:`. Containers get `/oracle/wallet` and `/root/.oci/config` regardless of what `.env` says. Removing them avoids confusion — but note the fragility: **delete those `environment:` overrides from compose and the backend silently starts looking for a `C:/` path.**

### ⚠️ Password quoting — verified empirically on Compose v5.4.0

Single-quote every password. This is not cosmetic. Tested behaviour:

```
.env on disk            →  value inside container
PW='Devo_2026$$##'      →  Devo_2026$$##     ← quotes stripped, $$ preserved  ✅
PW="Devo_2026$$##"      →  Devo_2026$##      ← $$ collapsed to $              ❌
PW=Devo_2026$$##        →  Devo_2026$##      ← $$ collapsed to $              ❌
```

Surrounding quotes **are** stripped by compose, so leftover quotes are not a risk. The real hazard is `$$` collapsing in unquoted and double-quoted values. Single quotes also match `python-dotenv`'s behaviour, so local dev and containers agree.

Verify after any `.env` change:
```bash
docker compose exec backend printenv ORACLE_PASSWORD
```
Should print the password with **no surrounding quotes** and `$$` intact.

---

## 6. The TAG guard and image naming — why compose was modified

> **Image names are `devoteam-*`, not `hrsd-*` (changed 2026-08-13).** The `hrsd-*` packages in
> this GHCR namespace are owned by the other deployment's repo, so this repo's `GITHUB_TOKEN`
> cannot push to them — CI fails with `denied: permission_denied: write_package`. Separate
> package names also mean a mistagged push can no longer reach that project's images at all.
> The VM's `docker-compose.yml` is now overwritten from the repo on every deploy, so do not
> hand-edit it there.

The VM's `docker-compose.yml` differs from the repo's by one deliberate change, applied to all 4 services:

```diff
-    image: ${REGISTRY:-ghcr.io/mohammadalkhatibext-del}/hrsd-frontend:${TAG:-latest}
+    image: ${REGISTRY:-ghcr.io/mohammadalkhatibext-del}/hrsd-frontend:${TAG:?TAG must be set explicitly (use rebrand)}
```

**Why:** both deployments share the GHCR namespace. With the original `:-latest` default, a forgotten `TAG` silently resolves to `:latest` — the *other* project's production tag — and a `docker compose push` would overwrite it. The `:?` form aborts with an error instead.

This is safe for the other project's pipeline: its `scripts/deploy.sh` always sets `TAG` explicitly, and its `deploy.yml` uses plain `docker build`, not compose. Neither relies on the default.

**Apply this change to this repo's `docker-compose.yml` too** if it isn't already there.

Sanity check on the VM:
```bash
cd /opt/hrsd-demo && docker compose config --images
# all four must end in :rebrand
```

---

## 7. Database & storage — SHARED, know this

This demo points at the **same Oracle schema (`hrsdapp`) and the same Object Storage bucket** as the other deployment. It was the fastest path to launch and requires no migrations.

**Consequence:** users, chat history, uploaded documents, and custom agents are shared between the two demos. Anything your team does here shows up there.

To isolate later:
1. Create a second schema in the same Autonomous DB (e.g. `hrsdapp_demo`)
2. Run `schema_oracle.sql`, then every file in `scripts/migrations/` **in filename order**
3. Change only `ORACLE_USER` / `ORACLE_PASSWORD` in `/opt/hrsd-demo/.env` — wallet and DSN stay the same
4. `docker compose down && docker compose up -d`

Expected tables: `CHAT_HISTORY`, `CUSTOM_AGENTS`, `INGEST_QUEUE`, `KNOWLEDGE_BASE_VECTORS`, `USERS`.

Test logins (from `scripts/migrations/2026-04-22_seed_test_users.sql`): `user1`/`Password1!` … `user10`/`Password10!`.

---

## 8. Verification checklist

```bash
# containers
cd /opt/hrsd-demo && docker compose ps          # 4 services Up

# database connected
docker compose logs backend --tail=25
#   expect: "Oracle pool created successfully"

# password survived env parsing
docker compose exec backend printenv ORACLE_PASSWORD

# resources
free -h                                          # swap must show 4.0Gi
```

From outside:
```bash
curl -s -o /dev/null -w "%{http_code}\n" http://79.72.13.12/
curl -s -X POST http://79.72.13.12/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"user1","password":"Password1!"}'
```

**Last verified 2026-08-13:** frontend 200 · login 200 + token issued · authenticated `/auth/me` 200 · Oracle pool up · all 4 containers Up · memory 408 MB / 956 MB, swap 47 MB used.

**Manual check that curl cannot cover:** open the site, log in, send a message to the AI Assistant, and confirm tokens stream in **word by word**. That proves SSE survives the Nginx proxy. `nginx.conf` must keep `proxy_buffering off` and `proxy_read_timeout 1800s` on the `/api/` and `/schedulingagent/` blocks — without them, streaming silently breaks.

---

## 9. Open security items

| Item | Status | Action |
|---|---|---|
| **`JWT_SECRET_KEY` on THIS VM** | ✅ Fixed | fresh 64-char random value |
| **`JWT_SECRET_KEY` on `144.24.221.58`** | ❌ **Outstanding** | still the placeholder `dev-secret-change-in-production`. `backend/auth/dependencies.py` reads `sub` straight out of the token and returns it as `user_id` with no DB lookup — a forged token impersonates any user, including `minister` RBAC scope. Fix: new value in `/opt/hrsd/.env` + `down && up -d`. Logs out active sessions, so do it off-hours. **Not this repo's job, but it must get done.** |
| **SSH key `hrsd_vm.key`** | ❌ Outstanding | opens both VMs; leaked into a chat transcript. Rotate on both. |
| HTTPS | ❌ Not configured | HTTP only. See §10. |

The repo `.env` must never be committed. Confirm `.gitignore` covers `.env`, `.oci/`, `wallet/`, `*.pem`.

---

## 10. Optional next steps

**HTTPS + a shareable hostname** — install `cloudflared` on the VM:
```bash
curl -L https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64.deb -o cloudflared.deb
sudo dpkg -i cloudflared.deb
cloudflared tunnel --url http://localhost:80
```
Prints an instant `https://<random>.trycloudflare.com` URL — no domain, no account. Ephemeral: the URL dies with the process. For a stable hostname use a named tunnel with a domain on Cloudflare, plus Cloudflare Access to restrict to your team's email domain. Afterwards you can remove the `0.0.0.0/0` port-80 ingress rule, since tunnels are outbound-only.

Cloudflare caveats: streaming works, but a 524 fires if the origin sends no bytes for 100 s (the backend emits early `status` events, so fine), and the free plan caps request bodies at 100 MB.

**CI/CD** — copy `.github/workflows/deploy.yml` to `deploy-demo.yml`; set `VM_HOST: 79.72.13.12`, trigger on `rebrand/devoteam`, tag `:rebrand`, deploy into `/opt/hrsd-demo`. Repo secrets: `GHCR_TOKEN` (`read:packages`) and `VM_SSH_PRIVATE_KEY`. Do **not** reuse `scripts/deploy.sh` unedited — it hardcodes the other project's registry and tag behaviour.

---

## 11. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `ORACLE_DSN or ORACLE_USER is not set` despite a correct `.env` | `docker compose restart` reuses the old container env | `docker compose down && docker compose up -d` |
| `ORA-01017 invalid username/password` | `$$` collapsed by unquoted/double-quoted value in `.env` | single-quote the password; verify with `printenv` |
| `error while interpolating services.frontend.image: required variable TAG is missing` | the TAG guard doing its job | ensure `TAG=rebrand` is in `/opt/hrsd-demo/.env`, or export it |
| `crypto.hash is not a function` during the Vite build | Node < 20.19 | `Dockerfile.frontend` must use `node:22-alpine` |
| `exec format error` | ARM/x86 mismatch | VM is x86; build on Windows amd64 |
| `denied` on `docker pull` | PAT lacks `read:packages` or no `docker login` | re-login, or use the `docker save` transfer instead |
| Containers OOM-killed / VM unresponsive | swap missing | `free -h`; recreate the 4 GB swapfile |
| SSE tokens arrive all at once | Nginx buffering | restore `proxy_buffering off` + `proxy_read_timeout 1800s` |
| `ORA-00942: INGEST_QUEUE does not exist` | migration not applied | only relevant if switching to a new schema |

---

## 12. Code rules (carry over from the original project)

- **Never** `from backend.db.pool import ...` — always `from db.pool import ...`. A double import breaks the pool singleton.
- **Never** `from db.pool import db_pool` in background tasks — it is `None` at import time. Use `import db.pool as _db_pool_module` and read `.db_pool` at call time.
- **Always** set `bg_conn.autocommit = True` immediately after `db_pool.acquire()` outside `get_db()` — the default is `False` and uncommitted work silently rolls back when the connection returns to the pool.
- React 18 StrictMode is on. The `useRef(true)` + cleanup-only-reset pattern is broken under it — set `ref.current = true` inside the effect body.

---

## 13. Boundaries for anyone (human or agent) working in this repo

Do **not**, without explicit approval:
- touch `144.24.221.58`, `/opt/hrsd/`, or the `:latest` image tag
- push to `main`
- alter the structure of the `hrsdapp` schema (it is shared with a live deployment)
- remove the `environment:` overrides or the TAG guard from `docker-compose.yml`
- treat `DEPLOYMENT.md` in this repo as authoritative — **this file supersedes it**
