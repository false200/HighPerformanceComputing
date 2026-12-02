# Lattice architecture

Consent-driven campus grid with OpenMP on donated peers, MPI on AWS VPC overflow, and a thin AI advisor on the gateway.

## Roles

| Piece | Role |
|-------|------|
| Campus `Worker.bat` | OpenMP / userjob shards, consent, reclaim |
| `User.bat` | Upload `train.py`+CSV or submit kernels |
| EC2 gateway | Coordinator + console + Bedrock + CloudWatch |
| ECR `lattice-engine` | Image for gateway workers / MPI peers |
| S3 | Packages, checkpoints, results |
| Elastic IP | Stable public endpoint |
| MPI pool | Tightly coupled `mpi_heat` / `mpi_matmul` |

## Data path

1. User uploads package → S3/local via coordinator  
2. Job partitioned into shards (or one MPI task)  
3. Campus OpenMP peers take peer-first work  
4. Reclaim → requeue; optional AWS burst  
5. Results merged → S3 + Bedrock summary → console  

## Parallelism

- **OpenMP** — inside each campus/cloud shard (`native/omp_kernels.cpp`)  
- **MPI** — across AWS ranks only (`native/mpi_kernels.cpp`)  
- **Never** MPI over campus Wi‑Fi  

## AI

Bedrock (`amazon.nova-lite-v1:0`) assists submit, explains reclaim, summarizes finished jobs. It does not schedule tasks.
