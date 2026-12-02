from __future__ import annotations

import subprocess
from pathlib import Path
from typing import List


def mpirun(binary: Path, np: int, args: List[str]) -> subprocess.CompletedProcess:
    cmd = ["mpirun", "-np", str(np), str(binary), *args]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=600)
