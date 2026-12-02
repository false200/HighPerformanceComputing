# Lattice

Consent-driven **campus fabric** for HPC coursework: donated laptops run **OpenMP** shards, an **EC2** gateway coordinates work, **MPI** runs on a short-lived AWS pool, and **Bedrock** advises operators.

## Stack

| Layer | Tech |
|-------|------|
| Campus compute | OpenMP (`native/omp_kernels.cpp`) + `train.py` userjobs |
| Cloud tightly-coupled | MPI (`native/mpi_kernels.cpp`) |
| Coordinator | Python asyncio TCP `:9100` |
| Console | Flask `:8080` + Bedrock assist |
| AWS | EC2, ECR, S3, CloudWatch, Elastic IP, Bedrock, IAM |

## Quick start (local)

```bat
Host.bat          :: coordinator + console
Worker.bat Elison :: campus peer
User.bat          :: sample logistic regression job
```

Console: http://127.0.0.1:8080  
Default join token: `lattice-dev-token` (or `HPC_JOIN_TOKEN`).

## AWS deploy

```bat
DeployGateway.bat
```

Creates/updates IAM instance profile, Elastic IP, S3 bucket `lattice-<account>-us-east-1`, ECR repo `lattice-engine`, syncs the gateway, writes `config/aws_gateway_local.yaml`.

## Layout

```
lattice/          protocol, coordinator, worker, console, client
native/           omp_kernels.cpp, mpi_kernels.cpp
config/           default.yaml, aws.yaml (generated)
deploy/           Dockerfile, IAM, deploy.ps1
examples/         sample train.py + CSV
```

## Kernels

- `heat2d` / `batch` / `irregular` — OpenMP shards  
- `userjob` — user `train_shard`  
- `mpi_heat` / `mpi_matmul` — MPI on AWS pool  

## Docs

- [Architecture](docs/architecture.md)  
- [Ethics](docs/ethics.md)  
- [Consent](consent/consent_form.md)  
