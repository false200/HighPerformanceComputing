from __future__ import annotations

import csv
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple


@dataclass
class RunMetrics:
    job_id: str
    kernel: str
    started_at: float = field(default_factory=time.time)
    finished_at: Optional[float] = None
    reclaim_events: int = 0
    reclaim_recovery_sec: float = 0.0
    chunks: int = 0
    policy: str = "hybrid"
    checkpoint_uris: List[str] = field(default_factory=list)

    def duration_sec(self) -> float:
        end = self.finished_at or time.time()
        return max(0.0, end - self.started_at)


class MetricsCollector:
    def __init__(self, log_dir: Path, cloudwatch=None):
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.csv_path = self.log_dir / "metrics.csv"
        self.cloudwatch = cloudwatch
        if not self.csv_path.exists():
            with self.csv_path.open("w", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow(
                    [
                        "ts",
                        "job_id",
                        "kernel",
                        "duration_sec",
                        "reclaim_events",
                        "reclaim_recovery_sec",
                        "chunks",
                        "policy",
                    ]
                )

    def finish_job(self, m: RunMetrics) -> None:
        m.finished_at = time.time()
        with self.csv_path.open("a", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(
                [
                    int(time.time()),
                    m.job_id,
                    m.kernel,
                    f"{m.duration_sec():.3f}",
                    m.reclaim_events,
                    f"{m.reclaim_recovery_sec:.3f}",
                    m.chunks,
                    m.policy,
                ]
            )
        if self.cloudwatch:
            self.cloudwatch.put_metrics(
                [
                    ("JobDurationSec", m.duration_sec(), "Seconds"),
                    ("ReclaimEvents", float(m.reclaim_events), "Count"),
                ],
                dims={"Kernel": m.kernel},
            )

    def snapshot(
        self,
        workers: int,
        waiting: int,
        running: int,
        reclaim_rate: float = 0.0,
        extra: Optional[List[tuple]] = None,
    ) -> None:
        if self.cloudwatch:
            metrics = [
                ("WorkersOnline", float(workers), "Count"),
                ("TasksWaiting", float(waiting), "Count"),
                ("TasksRunning", float(running), "Count"),
                ("ReclaimRate", reclaim_rate, "None"),
            ]
            if extra:
                metrics.extend(extra)
            self.cloudwatch.put_metrics(metrics)

    @staticmethod
    def host_stats() -> List[tuple]:
        """CPU-adjacent host gauges from /proc (no extra AWS service)."""
        out: List[tuple] = []
        try:
            meminfo = Path("/proc/meminfo").read_text(encoding="utf-8")
            vals = {}
            for line in meminfo.splitlines():
                parts = line.split()
                if len(parts) >= 2:
                    vals[parts[0].rstrip(":")] = float(parts[1])
            total = vals.get("MemTotal") or 0.0
            avail = vals.get("MemAvailable") or vals.get("MemFree") or 0.0
            if total > 0:
                out.append(("HostMemUsedPercent", 100.0 * (1.0 - avail / total), "Percent"))
        except Exception:
            pass
        try:
            import os

            st = os.statvfs("/")
            total = float(st.f_blocks * st.f_frsize)
            free = float(st.f_bavail * st.f_frsize)
            if total > 0:
                out.append(("HostDiskUsedPercent", 100.0 * (1.0 - free / total), "Percent"))
        except Exception:
            pass
        return out
