from __future__ import annotations

import base64
import json
import math
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional, Set


ROOT = Path(__file__).resolve().parents[2]

# Active child processes so TASK_CANCEL can force-kill CPU/GPU burn on disconnect
_ACTIVE_LOCK = threading.Lock()
_ACTIVE_PROCS: Dict[str, subprocess.Popen] = {}
_KILLED_IDS: Set[str] = set()


def kill_task(task_id: Optional[str] = None) -> int:
    """Kill one task's child process, or all active task processes."""
    killed = 0
    with _ACTIVE_LOCK:
        items = list(_ACTIVE_PROCS.items())
        if task_id:
            items = [(tid, p) for tid, p in items if tid == task_id]
        for tid, proc in items:
            _KILLED_IDS.add(tid)
            try:
                proc.kill()
                killed += 1
            except Exception:
                pass
            _ACTIVE_PROCS.pop(tid, None)
        if task_id is None:
            for tid in list(_ACTIVE_PROCS.keys()):
                _KILLED_IDS.add(tid)
    return killed


def _register_proc(task_id: str, proc: subprocess.Popen) -> None:
    with _ACTIVE_LOCK:
        _ACTIVE_PROCS[task_id] = proc


def _unregister_proc(task_id: str) -> bool:
    """Returns True if this task was force-killed via TASK_CANCEL."""
    with _ACTIVE_LOCK:
        _ACTIVE_PROCS.pop(task_id, None)
        return task_id in _KILLED_IDS and (_KILLED_IDS.discard(task_id) or True)


def _omp_bin() -> Path:
    env = os.environ.get("LATTICE_OMP_KERNELS")
    if env and Path(env).is_file():
        return Path(env)
    return ROOT / "bin" / ("omp_kernels.exe" if os.name == "nt" else "omp_kernels")


def _mpi_bin() -> Path:
    env = os.environ.get("LATTICE_MPI_KERNELS")
    if env and Path(env).is_file():
        return Path(env)
    return ROOT / "bin" / ("mpi_kernels.exe" if os.name == "nt" else "mpi_kernels")


def run_task(
    kernel: str,
    spec: Dict[str, Any],
    package_files: Dict[str, str] | None = None,
    task_id: str = "",
) -> Dict[str, Any]:
    mode = spec.get("mode") or kernel
    if mode == "userjob":
        return run_userjob(spec, package_files or {}, task_id=task_id)
    if str(mode).startswith("mpi_"):
        return run_mpi(str(mode), spec)
    return run_omp(str(mode), spec, task_id=task_id)


def run_omp(mode: str, spec: Dict[str, Any], task_id: str = "") -> Dict[str, Any]:
    bin_path = _omp_bin()
    if not bin_path.is_file():
        return _omp_python_fallback(mode, spec)
    cmd = [str(bin_path), mode]
    mapping = {
        "grid": "--grid",
        "steps": "--steps",
        "tile": "--tile",
        "start_row": "--start-row",
        "rows": "--rows",
        "offset": "--offset",
        "count": "--count",
        "length": "--length",
        "seed": "--seed",
        "work": "--work",
        "threads": "--threads",
    }
    for key, flag in mapping.items():
        if key in spec:
            cmd.extend([flag, str(spec[key])])
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    tid = task_id or f"omp-{os.getpid()}"
    _register_proc(tid, proc)
    killed = False
    try:
        stdout, stderr = proc.communicate(timeout=600)
    except subprocess.TimeoutExpired:
        proc.kill()
        stdout, stderr = proc.communicate()
        raise RuntimeError("omp timeout")
    finally:
        killed = _unregister_proc(tid)
    if killed:
        raise RuntimeError("cancelled")
    if proc.returncode != 0:
        raise RuntimeError(stderr or stdout or f"omp exit {proc.returncode}")
    line = (stdout or "").strip().splitlines()[-1]
    return json.loads(line)


def _omp_python_fallback(mode: str, spec: Dict[str, Any]) -> Dict[str, Any]:
    t0 = time.time()
    if mode == "heat2d":
        n = int(spec.get("grid") or 32)
        steps = int(spec.get("steps") or 5)
        r0 = int(spec.get("start_row") or 0)
        rows = int(spec.get("rows") or n)
        u = [0.0] * (n * n)
        for j in range(n):
            u[j] = 1.0
        for _ in range(steps):
            v = u[:]
            for i in range(max(1, r0), min(n - 1, r0 + rows)):
                for j in range(1, n - 1):
                    idx = i * n + j
                    v[idx] = u[idx] + 0.1 * (
                        u[idx - n] + u[idx + n] + u[idx - 1] + u[idx + 1] - 4 * u[idx]
                    )
            u = v
        checksum = sum(u[i * n + j] for i in range(r0, min(n, r0 + rows)) for j in range(n))
        return {
            "kernel": "heat2d",
            "checksum": checksum,
            "elapsed_ms": (time.time() - t0) * 1000,
            "threads": 1,
        }
    if mode == "batch":
        count = int(spec.get("count") or 4)
        length = int(spec.get("length") or 1000)
        offset = int(spec.get("offset") or 0)
        checksum = 0.0
        for k in range(count):
            s = 0.0
            for i in range(length):
                x = math.sin(0.001 * (offset + k + 1) * (i + 1))
                s += x * x
            checksum += s
        return {
            "kernel": "batch",
            "checksum": checksum,
            "elapsed_ms": (time.time() - t0) * 1000,
            "threads": 1,
        }
    seed = int(spec.get("seed") or 1)
    work = int(spec.get("work") or 5000)
    acc = sum(math.sin(0.0001 * (i + seed)) for i in range(work))
    return {
        "kernel": "irregular",
        "checksum": acc,
        "elapsed_ms": (time.time() - t0) * 1000,
        "threads": 1,
    }


def run_mpi(mode: str, spec: Dict[str, Any]) -> Dict[str, Any]:
    bin_path = _mpi_bin()
    np = int(spec.get("np") or 2)
    if not bin_path.is_file():
        return {
            "kernel": mode,
            "checksum": float(np * int(spec.get("grid") or spec.get("n") or 1)),
            "np": np,
            "note": "mpi binary missing — emulated",
        }
    mpirun = "/usr/lib64/openmpi/bin/mpirun" if Path("/usr/lib64/openmpi/bin/mpirun").is_file() else "mpirun"
    cmd = [mpirun, "--oversubscribe", "-np", str(np), str(bin_path), mode]
    if "grid" in spec:
        cmd.extend(["--grid", str(spec["grid"])])
    if "steps" in spec:
        cmd.extend(["--steps", str(spec["steps"])])
    if "n" in spec:
        cmd.extend(["--n", str(spec["n"])])
    env = os.environ.copy()
    env["PATH"] = "/usr/lib64/openmpi/bin:" + env.get("PATH", "")
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600, env=env)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr or proc.stdout or f"mpi exit {proc.returncode}")
    line = proc.stdout.strip().splitlines()[-1]
    return json.loads(line)


def run_userjob(spec: Dict[str, Any], package_files: Dict[str, str], task_id: str = "") -> Dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="lattice_job_") as td:
        tdir = Path(td)
        train_src = None
        for name, b64 in package_files.items():
            path = tdir / name
            path.write_bytes(base64.b64decode(b64))
            if name.endswith("train.py") or name.endswith(".py"):
                train_src = path
        if train_src is None:
            raise RuntimeError("package missing train.py")

        header = spec.get("header")
        rows = spec.get("rows")
        params = dict(spec.get("params") or {})
        if header is None:
            csv_path = next(tdir.glob("*.csv"), None)
            if not csv_path:
                raise RuntimeError("package missing CSV")
            lines = csv_path.read_text(encoding="utf-8").splitlines()
            header = lines[0]
            rows = lines[1:]
            idx = int(spec.get("shard_index") or 0)
            count = int(spec.get("shard_count") or 1)
            each = max(1, (len(rows) + count - 1) // count)
            rows = rows[idx * each : (idx + 1) * each]

        payload = {"header": header, "rows": rows, "params": params}
        payload_path = tdir / "shard.json"
        payload_path.write_text(json.dumps(payload), encoding="utf-8")
        runner = tdir / "_run_shard.py"
        runner.write_text(
            """
import json, importlib.util, sys
from pathlib import Path
payload = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
job_path = sys.argv[2]
spec = importlib.util.spec_from_file_location("user_job", job_path)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
header = payload["header"]
if isinstance(header, str):
    header = header.split(",")
rows = payload["rows"]
params = payload["params"]
# Prefer generic entrypoints; keep train_shard for older examples
fn = getattr(mod, "run_shard", None) or getattr(mod, "train_shard", None) or getattr(mod, "run", None)
if fn is None:
    raise RuntimeError("job module needs run_shard(header, rows, params) or train_shard(...)")
out = fn(header, rows, params)
print(json.dumps(out))
""",
            encoding="utf-8",
        )
        proc = subprocess.Popen(
            [sys.executable, str(runner), str(payload_path), str(train_src)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        tid = task_id or f"userjob-{os.getpid()}"
        _register_proc(tid, proc)
        killed = False
        try:
            stdout, stderr = proc.communicate(timeout=600)
        except subprocess.TimeoutExpired:
            proc.kill()
            stdout, stderr = proc.communicate()
            raise RuntimeError("userjob timeout")
        finally:
            killed = _unregister_proc(tid)
        if killed:
            raise RuntimeError("cancelled")
        if proc.returncode != 0:
            raise RuntimeError(stderr or stdout or "userjob failed")
        line = (stdout or "").strip().splitlines()[-1]
        return json.loads(line)
