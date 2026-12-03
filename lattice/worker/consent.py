from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import List


@dataclass
class ResourceOffer:
    cores: int
    memory_mb: int
    gpus: int = 0
    gpu_names: List[str] = field(default_factory=list)
    max_cores: int = 1
    max_memory_mb: int = 1024
    max_gpus: int = 0


def detect_resources() -> tuple[int, int, List[str]]:
    cores = max(1, os.cpu_count() or 1)
    memory_mb = _detect_ram_mb()
    gpu_names = _detect_gpus()
    return cores, memory_mb, gpu_names


def _detect_ram_mb() -> int:
    try:
        if os.name == "nt":
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return max(1024, int(stat.ullTotalPhys // (1024 * 1024)))
        else:
            with open("/proc/meminfo", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("MemTotal:"):
                        kb = int(line.split()[1])
                        return max(1024, kb // 1024)
    except Exception:
        pass
    return 8192


def _detect_gpus() -> List[str]:
    names: List[str] = []
    nvsmi = shutil.which("nvidia-smi")
    if nvsmi:
        try:
            out = subprocess.check_output(
                [nvsmi, "--query-gpu=name", "--format=csv,noheader"],
                text=True,
                timeout=5,
                stderr=subprocess.DEVNULL,
            )
            names = [ln.strip() for ln in out.splitlines() if ln.strip()]
        except Exception:
            pass
    return names


def _ask_int(prompt: str, lo: int, hi: int, default: int) -> int:
    hi = max(lo, hi)
    default = min(max(default, lo), hi)
    while True:
        raw = input(f"{prompt} [{default}] (max {hi}): ").strip()
        if not raw:
            return default
        try:
            val = int(raw)
        except ValueError:
            print(f"  enter an integer between {lo} and {hi}")
            continue
        if lo <= val <= hi:
            return val
        print(f"  must be between {lo} and {hi}")


def ensure_consent(auto: bool = False, consent_path: Path | None = None) -> ResourceOffer:
    max_cores, max_memory_mb, gpu_names = detect_resources()
    max_gpus = len(gpu_names)

    if auto:
        print("[worker] auto-consent enabled")
        print(
            f"[worker] donating all detected resources: "
            f"{max_cores} cores, {max_memory_mb} MB RAM, {max_gpus} GPU(s)"
        )
        return ResourceOffer(
            cores=max_cores,
            memory_mb=max_memory_mb,
            gpus=max_gpus,
            gpu_names=list(gpu_names),
            max_cores=max_cores,
            max_memory_mb=max_memory_mb,
            max_gpus=max_gpus,
        )

    path = consent_path or Path("consent/consent_form.md")
    if path.is_file():
        print("--- Consent ---")
        print(path.read_text(encoding="utf-8")[:1200])
        print("---------------")

    print("\nDetected on this machine:")
    print(f"  CPU cores : {max_cores}")
    print(f"  RAM       : {max_memory_mb} MB")
    if max_gpus:
        for i, name in enumerate(gpu_names):
            print(f"  GPU [{i}]   : {name}")
    else:
        print("  GPU       : none detected")
    print("  (Current Lattice kernels use CPU. GPU count is recorded for the offer.)")

    ans = input("\nType YES to donate under these terms: ").strip().upper()
    if ans != "YES":
        raise SystemExit("consent declined")

    print("\nHow much are you willing to donate? (press Enter for the default)")
    cores = _ask_int("CPU cores to donate", 1, max_cores, max(1, max_cores // 2 or 1))
    # Keep at least ~1 GB for the OS by default suggestion
    default_ram = max(1024, min(max_memory_mb, max_memory_mb * 3 // 4))
    memory_mb = _ask_int("RAM to donate (MB)", 1024, max_memory_mb, default_ram)
    gpus = 0
    if max_gpus:
        gpus = _ask_int("GPUs to offer (0 = CPU only)", 0, max_gpus, 0)

    offer = ResourceOffer(
        cores=cores,
        memory_mb=memory_mb,
        gpus=gpus,
        gpu_names=gpu_names[:gpus],
        max_cores=max_cores,
        max_memory_mb=max_memory_mb,
        max_gpus=max_gpus,
    )
    print(
        f"\n[worker] offer accepted: {offer.cores} cores, "
        f"{offer.memory_mb} MB RAM, {offer.gpus} GPU(s)"
    )
    return offer


def ask_account_username(auto: bool = False) -> str:
    """Link this worker to a consent-pool display name (same as Topology name)."""
    env = (os.environ.get("LATTICE_ACCOUNT_USER") or "").strip()
    if env:
        return env
    if auto:
        return ""
    raw = input("Display name for consent pool (same as above, Enter to skip): ").strip()
    return raw
