from __future__ import annotations

import math
from typing import Any, Dict, List


def partition_job(kernel: str, cfg: Dict[str, Any], n_chunks: int, params: Dict[str, Any] | None = None) -> List[Dict[str, Any]]:
    wl = cfg.get("workloads") or {}
    params = params or {}
    n_chunks = max(1, int(n_chunks))
    specs: List[Dict[str, Any]] = []

    if kernel == "heat2d":
        g = int(wl.get("heat2d", {}).get("grid", 128))
        steps = int(wl.get("heat2d", {}).get("steps", 40))
        tile = int(wl.get("heat2d", {}).get("tiles", 16))
        rows_each = max(1, math.ceil(g / n_chunks))
        for i in range(n_chunks):
            start = i * rows_each
            if start >= g:
                break
            rows = min(rows_each, g - start)
            specs.append(
                {
                    "mode": "heat2d",
                    "grid": g,
                    "steps": steps,
                    "tile": tile,
                    "start_row": start,
                    "rows": rows,
                }
            )
    elif kernel == "batch":
        arrays = int(wl.get("batch", {}).get("arrays", 32))
        length = int(wl.get("batch", {}).get("length", 100000))
        each = max(1, math.ceil(arrays / n_chunks))
        for i in range(n_chunks):
            offset = i * each
            if offset >= arrays:
                break
            count = min(each, arrays - offset)
            specs.append({"mode": "batch", "offset": offset, "count": count, "length": length})
    elif kernel == "irregular":
        tasks = int(wl.get("irregular", {}).get("tasks", 24))
        max_work = int(wl.get("irregular", {}).get("max_work", 50000))
        each = max(1, math.ceil(tasks / n_chunks))
        seed = 0
        for i in range(n_chunks):
            if seed >= tasks:
                break
            specs.append({"mode": "irregular", "seed": seed + 1, "work": max_work // max(1, n_chunks)})
            seed += each
    elif kernel == "userjob":
        # CSV row ranges filled by server after package inspect; placeholders by index
        for i in range(n_chunks):
            specs.append(
                {
                    "mode": "userjob",
                    "shard_index": i,
                    "shard_count": n_chunks,
                    "params": dict(params),
                }
            )
    elif kernel == "mpi_heat":
        g = int(wl.get("mpi_heat", {}).get("grid", 64))
        steps = int(wl.get("mpi_heat", {}).get("steps", 20))
        # Single tightly-coupled task; MPI ranks split inside the binary
        specs.append({"mode": "mpi_heat", "grid": g, "steps": steps, "np": max(2, n_chunks)})
    elif kernel == "mpi_matmul":
        n = int(wl.get("mpi_matmul", {}).get("n", 256))
        specs.append({"mode": "mpi_matmul", "n": n, "np": max(2, n_chunks)})
    else:
        raise ValueError(f"unknown kernel: {kernel}")
    return specs
