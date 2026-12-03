# AGENT.md — Lattice repo map

Read this before changing code. The live product is the **`lattice/`** package plus `native/`, `deploy/`, and the root `*.bat` launchers. Prefer those paths over anything that looks like an older `backend/` or `frontend/` tree if such folders reappear locally.

## What Lattice is

Consent-driven campus HPC grid:

- Campus **workers** run OpenMP / user `train.py` shards after consent + QoS.
- **Users** submit via `lattice.client` / `User.bat`.
- **Coordinator** on EC2 (TCP `:9100`) schedules, reclaims, bursts, talks to S3 / Bedrock / CloudWatch.
- **Console** (HTTP `:8080`, HTTPS via Caddy + nip.io) shows Packet Tracer-style topology + AI advisor.
- **MPI** kernels run only on AWS VPC peers from ECR. Not across campus Wi-Fi.

Live EIP (current): see `config/aws_gateway_local.yaml` / `config/aws.yaml` (`advertise_host`).

## Navigation cheat sheet

| Goal | Start here |
|------|------------|
| Protocol messages | `lattice/protocol/messages.py` |
| Accept connections, jobs, reclaim | `lattice/coordinator/server.py` |
| Queue / assign / finish jobs | `lattice/coordinator/scheduler.py` |
| Split kernels into shards | `lattice/coordinator/partition.py` |
| S3 / local artifact store | `lattice/coordinator/storage.py` |
| Bedrock assist / summarize | `lattice/coordinator/ai.py` |
| CloudWatch custom metrics | `lattice/coordinator/metrics.py`, `cloudwatch_metrics.py` |
| ECR / EC2 burst | `lattice/coordinator/burst.py` |
| Join token check | `lattice/coordinator/auth.py` |
| Online users (Bob / Eliza) | `lattice/coordinator/users.py` |
| Worker process | `lattice/worker/agent.py` |
| Consent UI gate | `lattice/worker/consent.py` |
| CPU / pause QoS | `lattice/worker/qos.py` |
| OpenMP / MPI / userjob runners | `lattice/worker/runners.py` |
| Submit CLI | `lattice/client.py` |
| Flask console + `/api/*` | `lattice/console/app.py` |
| Web accounts / consent SQLite | `lattice/accounts_db.py` (`data/lattice_web.db`) |
| Consent scheduling gate | `lattice/coordinator/consent_gate.py` + `scheduler.pick_worker` |
| Topology UI | `lattice/console/static/{index.html,css/console.css,js/console.js}` |
| Consent-pool dashboard | `lattice/console/static/{login,signup,app}.html`, `css/app.css`, `js/app.js` |
| Native kernels | `native/omp_kernels.cpp`, `native/mpi_kernels.cpp` |
| Local config | `config/default.yaml` |
| AWS gateway config | `config/aws.yaml` (generated/updated on deploy) |
| Deploy | `deploy/deploy.ps1`, `DeployGateway.bat`, `deploy/Dockerfile` |
| IAM | `deploy/iam_policy.json`, `deploy/trust_policy.json` |
| CW dashboard body | `deploy/cloudwatch_dashboard.json` |
| Restart remote services | `deploy/restart_lattice.sh` |
| Capture README GIF | `scripts/capture_console_gif.py` |
| Ethics / consent copy | `docs/ethics.md`, `consent/consent_form.md` |
| Architecture prose + diagram | `docs/architecture.md`, `docs/images/` |
| Tests | `tests/` |

## Root launchers

| File | Role |
|------|------|
| `Host.bat` | Local coordinator + console (+ optional local worker) |
| `Worker.bat` | Join as campus peer (`scripts/worker_join.ps1`) |
| `User.bat` | Submit path (`scripts/user_submit.ps1`) |
| `DeployGateway.bat` | AWS gateway deploy entry |

Supporting PowerShell: `scripts/host.ps1`, `scripts/worker_join.ps1`, `scripts/user_submit.ps1`, `scripts/common.ps1`.

## Package layout (`lattice/`)

```
lattice/
  protocol/messages.py     MessageType + encode/decode (one JSON object per line)
  coordinator/
    server.py              TCP server loop, RPC handlers, topology payload
    scheduler.py           Job / Task / WorkerState
    partition.py           heat2d, batch, irregular, userjob, mpi_* specs
    storage.py             local + S3 backends
    packages.py            package upload registry
    ai.py                  Bedrock (IAM). Offline fallbacks if invoke fails
    burst.py               Launch cloud/MPI capacity from ECR when policy asks
    auth.py                join token
    users.py               submitter presence for console
    metrics.py             job timing → CloudWatch dims
  worker/
    agent.py               REGISTER, HEARTBEAT, TASK_ASSIGN handling
    runners.py             exec OpenMP binary, MPI, or userjob tempdir
    consent.py / qos.py    human gate + resource caps
  console/
    app.py                 Flask: auth, /api/requests, /api/analytics, topology APIs
    db.py                  thin re-export of accounts_db
    static/js/console.js   zoom/pan, nodes, traffic linger, packet rAF
    static/{login,signup,app}.html  consent-pool UI
  accounts_db.py           SQLite users / resource_requests / consents (WAL)
  client.py                CLI used by User.bat and demos
```

## Consent-pool web dashboard

- **Branch feature:** `feature/consent-pool-dashboard` (accounts + pool UI + hard schedule gate).
- **DB:** `data/lattice_web.db` (override with `LATTICE_WEB_DB`). Shared WAL file; console writes, coordinator reads eligibility.
- **Routes:** `/login`, `/signup`, `/app`, `POST /api/signup|login|logout`, `GET /api/me`, `GET|POST /api/requests`, `POST /api/requests/<id>/consent`, `POST /api/requests/<id>/submit`, `GET /api/analytics`. Topology stays at `/`.
- **Worker link:** after resource consent, Worker asks for Lattice account username (or `LATTICE_ACCOUNT_USER`). Sent as `account_username` on `REGISTER`; coordinator resolves to `account_user_id`.
- **Hard gate:** jobs with `request_id` only schedule onto workers whose linked account has an accepted consent for that request. Web submit requires ≥1 consent; coordinator rejects `JOB_SUBMIT` with `request_id` when the pool is empty.

## Runtime contracts

- **Ports:** coordinator `9100`, console `8080`, optional Caddy `80/443`.
- **Auth:** shared join token (`HPC_JOIN_TOKEN` or `key/join_token.txt`). Never commit real tokens. `key/` is secrets. Web console uses Flask session + SQLite password hashes (separate from join token).
- **Fail-fast:** `JOB_SUBMIT` rejected when no workers (MPI burst path is the exception). Consent-bound submit rejected with no donor consents.
- **Reclaim:** pause / leave / missed heartbeat → unfinished tasks waiting again.
- **Storage:** results and packages under S3 prefix when `storage.backend: s3`.
- **AI:** `/api/ai/assist` → coordinator `AI_ASSIST` → `assist_submit`. Suggests `chunks` + `policy` only.

## Console UI notes

- Topology is Packet Tracer style: gateway hub, workers, submitters, SVG wires.
- Job traffic uses `trafficUntil` linger so sub-second jobs still animate.
- Page shell is viewport-locked (`body { position: fixed }`). Only `.inspector` scrolls.
- Bump `?v=` on CSS/JS in `index.html` after static deploys so browsers drop cache.

## Deploy / ops

1. `DeployGateway.bat` / `deploy/deploy.ps1` builds image, pushes ECR, syncs tree to `/opt/lattice`, applies IAM/CW as needed.
2. On the instance: `python3 -m lattice.coordinator --config config/aws.yaml` and `python3 -m lattice.console --master 127.0.0.1:9100 --port 8080 ...`.
3. Quick remote bounce: `deploy/restart_lattice.sh` (LF endings).
4. SCP static UI when only console changed: `lattice/console/static/**` → `/opt/lattice/lattice/console/static/`.

## Tests

```bat
set PYTHONPATH=%CD%
py -3.11 -m pytest tests -q
```

Prefer extending existing tests under `tests/` (`test_scheduler`, `test_partition`, `test_protocol`, `test_consent_pool`, `test_e2e_local`, …) instead of inventing a second framework.

## Do / don't for agents

**Do**

- Keep OpenMP on single hosts and MPI inside VPC.
- Preserve consent + QoS on workers.
- Treat Bedrock as advisory only.
- Update `docs/images/` + README when the console UX changes in a demo-visible way.
- Keep README/architecture accurate to the `lattice/` tree.

**Don't**

- Commit `key/*.pem`, join tokens, or AWS account secrets.
- Add API keys for Bedrock (use instance role).
- Schedule work from the AI module.
- Rewrite the protocol to binary without a migration plan.
- Assume `backend/` or `frontend/` folders are canonical if they show up as leftovers.

## Common edit recipes

| Change | Files |
|--------|-------|
| New message type | `protocol/messages.py`, handlers in `coordinator/server.py`, maybe `worker/agent.py` / `client.py` |
| New OpenMP kernel | `native/omp_kernels.cpp`, `partition.py`, `runners.py`, tests |
| Console traffic / layout | `console/static/js/console.js`, `css/console.css`, bump `index.html` cache |
| Consent pool / accounts | `accounts_db.py`, `console/app.py`, `consent_gate.py`, `scheduler.py`, worker `consent.py` / `agent.py` |
| Metrics / dashboard | `coordinator/metrics.py`, `deploy/cloudwatch_dashboard.json` |
| IAM permissions | `deploy/iam_policy.json` then redeploy/attach |
| README hero GIF | run `py -3.11 scripts/capture_console_gif.py` while gateway shows `TRAFFIC ACTIVE` |

## Docs index

- `README.md` — human overview, GIF, quick start
- `docs/architecture.md` — component + AWS detail
- `docs/ethics.md` — coursework ethics framing
- `consent/consent_form.md` — worker consent text
- This file — agent navigation
