"""Demo trainer: each shard does real CPU work for ~duration_sec (default 35s).

With 4 shards on one campus worker that is ~2+ minutes of visible Topology traffic.
"""

from __future__ import annotations

import math
import time
from typing import Any, Dict, List


def train_shard(header: List[str], rows: List[str], params: Dict[str, Any]) -> Dict[str, Any]:
    duration = float(params.get("duration_sec") or 35.0)
    duration = max(5.0, min(duration, 180.0))
    shard = int(params.get("shard_index") or 0)
    t0 = time.time()
    deadline = t0 + duration
    checksum = 0.0
    iters = 0
    # Busy-loop so the worker actually uses CPU (sleep alone looks idle).
    while time.time() < deadline:
        for i in range(2000):
            checksum += math.sin((i + shard + iters) * 0.0007) * (len(rows) + 1)
        iters += 1
    elapsed = time.time() - t0
    return {
        "kernel": "demo_long",
        "shard_rows": len(rows),
        "iters": iters,
        "checksum": checksum,
        "elapsed_ms": elapsed * 1000.0,
        "duration_sec_target": duration,
    }
