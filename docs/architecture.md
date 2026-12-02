# Lattice architecture

Consent-driven campus grid: donated peers run OpenMP shards. An EC2 gateway coordinates work, stores artifacts on S3, and runs tightly coupled MPI only inside the VPC. Bedrock advises operators. It never schedules tasks.

![Lattice architecture](images/lattice-architecture.jpg)

Live console traffic (JOB / SHARD / RES / OUT):

![Lattice console traffic](images/console-traffic.gif)

## System context

```mermaid
flowchart LR
  subgraph campus [Campus]
    User[User.bat]
    Worker[Worker.bat OpenMP]
  end
  subgraph aws [AWS us-east-1]
    EIP[Elastic IP feature]
    EC2[EC2 Gateway]
    ECR[ECR lattice-engine]
    S3[S3]
    CW[CloudWatch]
    BR[Bedrock]
    MPI[MPI peers]
  end
  User -->|package + JOB_SUBMIT| EC2
  Worker -->|REGISTER HEARTBEAT shards| EC2
  EIP --> EC2
  EC2 --> S3
  EC2 --> CW
  EC2 --> BR
  ECR --> EC2
  ECR --> MPI
  EC2 -->|burst| MPI
```

## Components

| Component | Responsibility |
|-----------|----------------|
| `lattice.coordinator` | Auth, packages, partition, schedule, reclaim, burst, metrics, Bedrock hooks |
| `lattice.worker` | Consent, QoS, OpenMP / userjob / MPI runners |
| `lattice.console` | Topology UI + `/api/status` + `/api/ai/assist` |
| `lattice.client` | CLI submit path used by `User.bat` |
| `native/omp_kernels.cpp` | Shared-memory OpenMP kernels |
| `native/mpi_kernels.cpp` | VPC MPI kernels (`mpi_heat`, `mpi_matmul`) |

## Runtime ports

| Port | Process |
|------|---------|
| TCP `9100` | Coordinator protocol |
| HTTP `8080` | Console |
| `80` / `443` | Optional Caddy + nip.io HTTPS |

## Job path

1. User uploads package (`PACKAGE_PUT`) → local disk or S3.
2. `JOB_SUBMIT` partitions work (or one MPI task). Rejects if no workers (except MPI burst path).
3. Peer-first assignment to campus OpenMP workers.
4. Heartbeat miss / `LEAVE` requeues shards (reclaim).
5. Optional EC2 burst from ECR under policy pressure.
6. Results merge → S3 + Bedrock summary → console.

## Parallelism rules

- **OpenMP** - inside one machine (campus or cloud worker).
- **MPI** - only among AWS VPC peers (stable network).
- Cross-campus distribution is a **task queue**, not MPI.

## AWS services

| Service | Role |
|---------|------|
| EC2 | Gateway (+ optional MPI/cloud workers) |
| VPC / security groups | Network isolation (default VPC) |
| Elastic IP | Feature of EC2/VPC - stable public address |
| IAM | Instance role for S3, ECR, CloudWatch, Bedrock, EC2 |
| ECR | `lattice-engine` image |
| S3 | Packages, checkpoints, results |
| CloudWatch | Custom `Lattice` metrics + dashboard |
| Bedrock | Assist / explain / summarize via IAM (no API key in code) |

## Related

- Human overview + hero GIF: [README.md](../README.md)
- Agent file map: [AGENT.md](../AGENT.md)
