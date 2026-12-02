# Lattice

Campus HPC grid for coursework. Donated laptops run OpenMP shards. An EC2 gateway coordinates the fabric. MPI stays inside the AWS VPC. Bedrock advises operators and never schedules work.

<p align="center">
  <img src="docs/images/console-traffic.gif" alt="Lattice topology console with live JOB, SHARD, RES, and OUT packet traffic between Eliza, Bob, Gateway, and campus workers" width="920" />
</p>

<p align="center"><em>Live topology console: Bob and Eliza submit, the gateway routes shards, campus workers compute, results flow back.</em></p>

<p align="center">
  <img src="docs/images/console-hero.png" alt="Lattice Packet Tracer-style topology UI with TRAFFIC ACTIVE" width="920" />
</p>

## Features

| Capability | Detail |
|------------|--------|
| Campus peers | `Worker.bat` with consent, QoS, OpenMP / `train.py` shards |
| Users | `User.bat` uploads a package, submits, optional AI assist |
| Fail-fast | No workers connected → submit rejected |
| Reclaim | Pause / leave / missed heartbeat → shards requeued |
| Cloud overflow | Policy burst from ECR when campus cannot keep up |
| MPI | `mpi_heat` / `mpi_matmul` on VPC peers only |
| Observability | CloudWatch dashboard `Lattice` + HTTPS console |

**Live console:** https://44.206.27.165.nip.io

## Architecture

<p align="center">
  <img src="docs/images/lattice-architecture.jpg" alt="Lattice architecture: campus workers and users, EC2 gateway, S3, ECR, Bedrock, CloudWatch" width="920" />
</p>

Full notes: [docs/architecture.md](docs/architecture.md)

```mermaid
flowchart TB
  U[User.bat / client] --> C[EC2 coordinator :9100]
  W[Worker.bat OpenMP] --> C
  C --> S3[S3 artifacts]
  C --> BR[Bedrock advisor]
  C --> CW[CloudWatch]
  C --> MPI[MPI peers via ECR]
  UI[Console :8080 / HTTPS] --> C
```

### AWS in this project

1. **EC2** - gateway (Elastic IP is an EC2/VPC feature, not a separate product)
2. **VPC** - default VPC + security group
3. **IAM** - `LatticeGatewayRole` instance profile (S3, ECR, CloudWatch, Bedrock, EC2)
4. **ECR** - `lattice-engine`
5. **S3** - packages, checkpoints, results
6. **CloudWatch** - custom `Lattice` metrics + dashboard
7. **Bedrock** - `amazon.nova-lite-v1:0` through IAM (no API key in the repo)

## How the whole system works

Lattice started as a straight answer to a course brief that asked for donated campus machines, OpenMP where it belongs, MPI where the network is stable, and a cloud edge that does not pretend every student laptop is a perfect cluster node. The shape that stuck is simple. People on campus run two kinds of processes. Workers donate idle cycles after they consent. Users package a job and push it at a single public gateway. That gateway lives on EC2 behind an Elastic IP, speaks a JSON-line protocol on TCP 9100, and hosts a Flask console on 8080 (Caddy terminates HTTPS for the nip.io URL).

When Eliza or Bob submits, the client first says hello with a shared join token. If the job carries training code or CSV, those files ride up as a package and land in S3 (or local disk in a laptop-only run). The coordinator partitions the work. A heat2d or batch kernel becomes many OpenMP shards. A userjob becomes shard calls into the uploaded `train.py`. An MPI kernel stays as a tightly coupled unit meant for VPC peers pulled from ECR. If nobody has registered as a worker, the submit fails fast. Empty clusters do not get a polite queue that hides the problem.

Assignment prefers campus peers that are online, consented, and under their QoS caps. Each worker heartbeats. If Mark pauses, leaves, or drops off the map, unfinished shards go back on the waiting list. That reclaim path is boring on purpose. The console shows it as traffic on the wires: JOB and RES between submitters and the gateway, SHARD and OUT between the gateway and workers. The animation lingers after short jobs so a half-second heat2d still reads as a living fabric instead of a blank diagram.

Bedrock sits beside the scheduler, not above it. The Advisor box on the console asks for chunk counts and policy hints (`campus_only`, `hybrid`, `cloud_only`). The model can summarize a finished job or explain a reclaim. It cannot invent workers or override the fail-fast rule. CloudWatch scrapes Lattice gauges so operators see queue depth, worker counts, and storage without digging through SSH logs.

MPI never crosses the campus Wi-Fi hop. OpenMP owns shared memory on one machine. Cross-machine campus work is a task queue. Cloud burst is optional overflow when policy says campus alone will miss the deadline. Results merge on the gateway, land in S3, pick up a short Bedrock blurb, and show up in the sidebar job list. From the first double-click of `Host.bat` to a checksum on the console, that is the loop: consent, register, partition, run, reclaim if needed, merge, observe.

## Quick start (local)

```bat
Host.bat
Worker.bat Elison
User.bat
```

- Console: http://127.0.0.1:8080
- Token: `HPC_JOIN_TOKEN` or `key/join_token.txt` (dev default `lattice-dev-token`)

### Join the live gateway

```bat
Worker.bat Elison
User.bat
```

Point the scripts at `44.206.27.165:9100` with the join token from `key/join_token.txt`. Open https://44.206.27.165.nip.io and hard-refresh after deploys.

## Repository layout

```
lattice/                 Python package (source of truth)
  protocol/              JSON-line TCP messages
  coordinator/           Gateway master
  worker/                Peer agent + runners
  console/               Flask UI + topology API
  client.py              Submit CLI
native/                  omp_kernels.cpp, mpi_kernels.cpp
config/                  default.yaml, aws.yaml (deploy-generated)
deploy/                  Dockerfile, IAM, deploy.ps1, CloudWatch, restart
examples/                Sample train.py + CSV
scripts/                 Host / Worker / User helpers + GIF capture
docs/images/             Architecture + console hero / traffic GIF
tests/                   Unit + local e2e
Host.bat Worker.bat User.bat DeployGateway.bat
```

Agents landing in this repo: start with [AGENT.md](AGENT.md).

## Kernels

| Kernel | Runtime |
|--------|---------|
| `heat2d` / `batch` / `irregular` | OpenMP |
| `userjob` | User `train_shard` |
| `mpi_heat` / `mpi_matmul` | MPI on AWS |

## Deploy gateway

```bat
DeployGateway.bat
```

Provisions IAM, Elastic IP, S3, ECR, syncs `/opt/lattice`, restarts coordinator + console.  
Public IP after deploy: `config/aws_gateway_local.yaml`  
CloudWatch: [Lattice dashboard](https://us-east-1.console.aws.amazon.com/cloudwatch/home?region=us-east-1#dashboards:name=Lattice)

## Tests

```bat
py -3.11 -m pip install -r requirements.txt
set PYTHONPATH=%CD%
py -3.11 -m pytest tests -q
```

## Docs

- [Architecture](docs/architecture.md)
- [Ethics](docs/ethics.md)
- [Consent](consent/consent_form.md)
- [AGENT.md](AGENT.md) - file map for coding agents
