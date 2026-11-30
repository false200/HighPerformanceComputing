# Lattice

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![AWS EC2](https://img.shields.io/badge/deploy-AWS%20EC2-FF9900?logo=amazon-aws&logoColor=white)](docs/aws_deployment.md)
[![RabbitMQ](https://img.shields.io/badge/intake-RabbitMQ-FF6600?logo=rabbitmq&logoColor=white)](https://www.rabbitmq.com/)
[![HTTPS](https://img.shields.io/badge/console-HTTPS%20nip.io-0A7B3E?logo=letsencrypt&logoColor=white)](https://3.85.237.196.nip.io/)
[![Tests](https://img.shields.io/badge/tests-78%20passed-0A7B3E)](tests/)

> Consent-driven **campus fabric desk**: **worker nodes** donate CPU/RAM, **users** submit `train.py` + CSV, and a live **coordinator** on AWS shards work across the grid.

**Live console (HTTPS):** [https://3.85.237.196.nip.io/](https://3.85.237.196.nip.io/)  
(Caddy + Let’s Encrypt via [nip.io](https://nip.io); fabric still `GATEWAY_IP:9100`)

<p align="center">
  <img src="docs/images/console-demo.gif" alt="Lattice console: Elison, Mark, Priya worker nodes with Eliza/Bob users submitting jobs" width="920"/>
</p>

<p align="center"><sub>Live demo — worker nodes <b>Elison</b>, <b>Mark</b>, <b>Priya</b> · users <b>Eliza</b> / <b>Bob</b> submitting shards</sub></p>

<p align="center">
  <a href="#features">Features</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#project-layout">Layout</a> ·
  <a href="#tests">Tests</a> ·
  <a href="#documentation">Docs</a>
</p>

---

## Table of contents

- [Features](#features)
- [Architecture](#architecture)
- [How it works](#how-it-works)
- [Quick start](#quick-start)
  - [Worker nodes](#worker-nodes)
  - [Users](#users)
  - [Operator (deploy once)](#operator-deploy-once)
- [Project layout](#project-layout)
- [Ports and tokens](#ports-and-tokens)
- [CLI submit](#cli-submit)
- [Tests](#tests)
- [Documentation](#documentation)

---

## Features

| Capability | Detail |
|------------|--------|
| Worker nodes | `Worker.bat` — name, CPU/RAM/GPU caps, max parallel tasks, consent |
| Users | `User.bat` — upload `train.py` + CSV; appear on the live map |
| Live console | Fabric desk — workers, users, jobs, intake |
| HTTPS edge | **Caddy** terminates TLS for `PUBLIC_IP.nip.io` → proxies to Flask `:8080` |
| Fair scheduling | Least-load / round-robin across campus worker nodes |
| RabbitMQ intake | Whole jobs queue when the coordinator is at capacity (Docker on EC2) |
| Fail-fast submits | **No worker nodes → reject** (`no workers connected`); nothing queued |
| Cloud overflow | Optional burst worker nodes under policy |
| Isolated userjobs | Each shard runs in a subprocess (`train_shard`) |

---

## Architecture

```mermaid
flowchart TB
  subgraph Edge["Worker nodes and users"]
    U["User.bat<br/>train.py + CSV"]
    W["Worker.bat<br/>CPU · RAM · GPU caps"]
  end

  subgraph Gateway["AWS gateway EC2"]
    TLS["Caddy :443<br/>PUBLIC_IP.nip.io HTTPS"]
    UI["dashboard :8080<br/>serves frontend/"]
    M["Coordinator :9100"]
    Q[("RabbitMQ intake")]
    H["Health :9101"]
    TLS -->|reverse proxy| UI
    UI --> M
    M --- Q
    M --- H
  end

  Browser["Browser"] -->|HTTPS| TLS
  U -->|"join token · JOB_SUBMIT"| M
  W -->|"join token · REGISTER"| M
  M -->|"TASK_ASSIGN"| W
  M -.->|"overflow"| C["Cloud worker nodes"]
```

```text
 Browser ──HTTPS──► Caddy (:443, PUBLIC_IP.nip.io)
                         │ reverse_proxy
                         ▼
                   dashboard :8080  ──METRICS──► COORDINATOR :9100
                                                      │
 User.bat / Worker.bat ──────── join token ───────────┤
                                                      │
                                               RabbitMQ intake
```

---

## How it works

1. **Operator** deploys the gateway once (`DeployGateway.bat`) — coordinator, console, RabbitMQ.
2. **Worker nodes** join with the shared token and donate resource caps.
3. **Users** upload a package; the coordinator shards the CSV and assigns tasks.
4. Shards run on worker nodes; results merge back to the user session.
5. The console shows topology: workers (blue), users (brown), active hops (gold).

### waiting vs intake

| Console field | Meaning | Where |
|---------------|---------|--------|
| **waiting** | Task shards of an admitted job, not yet on a worker node | In-memory scheduler |
| **intake** | Whole jobs waiting because too many jobs are already running | **RabbitMQ** |

`waiting: 4` with `intake: 0` is expected when a live job still has unassigned shards.

---

## Quick start

You need this repo, the **gateway IP**, and the **join token** (`key/join_token.txt`).

| Access | URL |
|--------|-----|
| **HTTPS console (preferred)** | https://3.85.237.196.nip.io/ |
| HTTP console (direct) | http://3.85.237.196:8080 |
| Fabric (Worker / User) | `3.85.237.196:9100` |

If the EC2 public IP changes, the nip.io hostname becomes `NEW_IP.nip.io` and Caddy’s site name must be updated.

### Worker nodes

```text
1. Double-click Worker.bat
2. Enter gateway IP + join token (defaults from config/token file if present)
3. Set display name, CPU, RAM, GPU, max tasks
4. Leave the window open — you appear on the console as a peer
```

### Users

```text
1. Double-click User.bat
2. Same gateway IP + join token
3. Pick train.py + CSV (and label column / chunks as prompted)
4. Watch progress in the console; logout removes your user node
```

Your `train.py` must define:

```python
def train_shard(header, rows, params):
    ...
    return {"checksum": ..., "weights": [...], "bias": ...}  # as needed
```

### Operator (deploy once)

```powershell
$env:HPC_JOIN_TOKEN = "your-secret"
.\DeployGateway.bat
```

Do **not** redeploy for each job. Worker nodes use `Worker.bat`; users use `User.bat`.

Local (no AWS): run `Host.bat` on one machine, then point worker nodes / users at that LAN IP.

---

## Project layout

```text
.
├── frontend/                 # Lattice console (HTML / CSS / JS)
├── backend/
│   ├── master/               # Coordinator, upload_job, scheduler, intake
│   ├── worker/               # Worker-node agent, consent, QoS, userjob runtime
│   ├── protocol/             # TCP JSON line messages
│   ├── kernels/              # OpenMP native helpers
│   └── dashboard/            # Flask API serving frontend/
├── scripts/                  # Deploy, join helpers, live stress
├── config/                   # default.yaml · enterprise.aws.yaml
├── examples/ · test/         # Sample train.py + CSV packages
├── tests/                    # Unit + local integration
├── Worker.bat                # Worker-node entry
├── User.bat                  # User entry
├── DeployGateway.bat         # One-shot AWS gateway
└── Host.bat                  # Local coordinator
```

Set `PYTHONPATH` to `backend/` for all Python entrypoints.

---

## Ports and tokens

| Port | Service |
|------|---------|
| `443` / `80` | **Caddy** — HTTPS for `PUBLIC_IP.nip.io` (Let’s Encrypt; redirects HTTP→HTTPS) |
| `9100` | Coordinator (fabric TCP — Worker.bat / User.bat) |
| `8080` | Flask dashboard (proxied by Caddy; still reachable directly) |
| `9101` | Health JSON |
| `5672` | RabbitMQ (Docker on gateway; intake only) |

Auth: `HPC_JOIN_TOKEN` or `key/join_token.txt`. Submits with **zero worker nodes** are rejected immediately.

---

## CLI submit

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) "backend"
$env:HPC_JOIN_TOKEN = (Get-Content .\key\join_token.txt -Raw).Trim()

py -3 -m master.upload_job `
  --master "GATEWAY_IP:9100" `
  --token $env:HPC_JOIN_TOKEN `
  --user-name Eliza `
  --train examples/matmul_eliza/train.py `
  --dataset examples/matmul_eliza/A.csv `
  --chunks 6 `
  --policy campus_only
```

---

## Tests

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) "backend"
$env:HPC_ALLOW_TEST_QUEUE = "1"
py -3 -m pytest tests -q
```

Live fabric (worker nodes must already be joined):

```powershell
py -3 scripts/live_system_stress.py --master GATEWAY_IP:9100 --token $env:HPC_JOIN_TOKEN
```

---

## Documentation

| Doc | Contents |
|-----|----------|
| [`docs/architecture.md`](docs/architecture.md) | Design, protocol, reclaim / burst |
| [`docs/aws_deployment.md`](docs/aws_deployment.md) | AWS gateway ops |
| [`docs/user_guide.md`](docs/user_guide.md) | Operator notes |
| [`examples/`](examples/) · [`test/`](test/) | Sample userjobs |

---

<p align="center">
  <sub>Lattice — campus fabric desk · worker nodes · users · AWS coordinator</sub>
</p>
