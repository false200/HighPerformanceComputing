from __future__ import annotations

import os
import time
from typing import Optional


def apply_priority() -> None:
    """Best-effort below-normal priority on Windows / nice on Unix."""
    try:
        if os.name == "nt":
            import ctypes

            BELOW_NORMAL = 0x00004000
            handle = ctypes.windll.kernel32.GetCurrentProcess()
            ctypes.windll.kernel32.SetPriorityClass(handle, BELOW_NORMAL)
        else:
            os.nice(5)
    except Exception:
        pass


def cpu_busy_ratio(sample_sec: float = 0.2) -> float:
    try:
        if os.name == "nt":
            return 0.0  # optional; idle-only mainly for demos
        idle1 = _read_proc_stat()
        time.sleep(sample_sec)
        idle2 = _read_proc_stat()
        if not idle1 or not idle2:
            return 0.0
        idle_delta = idle2[0] - idle1[0]
        total_delta = idle2[1] - idle1[1]
        if total_delta <= 0:
            return 0.0
        return max(0.0, min(1.0, 1.0 - idle_delta / total_delta))
    except Exception:
        return 0.0


def _read_proc_stat() -> Optional[tuple]:
    try:
        with open("/proc/stat", encoding="utf-8") as f:
            parts = f.readline().split()
        nums = list(map(int, parts[1:]))
        idle = nums[3] + (nums[4] if len(nums) > 4 else 0)
        total = sum(nums)
        return idle, total
    except Exception:
        return None
