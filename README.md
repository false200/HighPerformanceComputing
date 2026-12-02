# Lattice

Consent-driven campus HPC grid for coursework: donated laptops run **OpenMP** shards, an **EC2** gateway coordinates the fabric, **MPI** runs only on AWS VPC peers, and **Bedrock** advises operators (it does not schedule work).

<p align="center">
  <img src="docs/images/lattice-architecture.jpg" alt="Lattice architecture: campus workers and users, EC2 gateway, S3, ECR, Bedrock, CloudWatch" width="920" />
</p>

## Features

| Capability | Detail |
|------------|--------|
| Campus peers | `Worker.bat` — consent, QoS, OpenMP / `train.py` shards |
| Users | `User.bat` — upload package, submit, optional AI assist |
| Fail-fast | No workers → submit rejected |
| Reclaim | Pause / leave / missed heartbeat → requeue |
| Cloud overflow | Policy burst from ECR |
| MPI | `mpi_heat` / `mpi_matmul` on VPC peers |
| Observability | CloudWatch dashboard `Lattice` |

## Quick start (local)

```bat
Host.bat
Worker.bat Elison
User.bat
```

- Console: http://127.0.0.1:8080  
- Token: `HPC_JOIN_TOKEN` or `key/join_token.txt` (dev default `lattice-dev-token`)

## Architecture

Full write-up: [docs/architecture.md](docs/architecture.md)

```mermaid
flowchart TB
  U[User.bat] --> C[EC2 coordinator :9100]
  W[Worker.bat OpenMP] --> C
  C --> S3[S3 artifacts]
  C --> BR[Bedrock advisor]
  C --> CW[CloudWatch]
  C --> MPI[MPI peers via ECR]
  UI[Console :8080] --> C
```

### AWS services in use

1. **EC2** — gateway (Elastic IP is an EC2/VPC **feature**, not a separate service)  
2. **VPC** — default VPC + security group  
3. **IAM** — `LatticeGatewayRole` instance profile  
4. **ECR** — `lattice-engine`  
5. **S3** — `lattice-<account>-us-east-1`  
6. **CloudWatch** — metrics + dashboard  
7. **Bedrock** — `amazon.nova-lite-v1:0` via IAM (no API key in repo)

## Repository layout

```
lattice/                 Python package
  protocol/              JSON-line TCP messages
  coordinator/           Gateway master
  worker/                Peer agent + runners
  console/               Flask UI + API metrics
  client.py              Submit CLI
native/                  omp_kernels.cpp, mpi_kernels.cpp
config/default.yaml      Local profile (aws.yaml generated on deploy)
deploy/                  Dockerfile, IAM, deploy.ps1, CloudWatch dashboard
examples/                Sample train.py + CSV
scripts/                 Host / Worker / User helpers
tests/                   Focused unit + local e2e
```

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
Live console (current EIP): see `config/aws_gateway_local.yaml` after deploy.  
Dashboard: [CloudWatch Lattice](https://us-east-1.console.aws.amazon.com/cloudwatch/home?region=us-east-1#dashboards:name=Lattice)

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
