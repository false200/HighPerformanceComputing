from __future__ import annotations

import base64
import time
import uuid
from dataclasses import dataclass, field
from typing import Dict, Optional

from .storage import ObjectStore


@dataclass
class Package:
    package_id: str
    files: Dict[str, bytes] = field(default_factory=dict)
    meta: Dict[str, str] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    uri: Optional[str] = None


class PackageStore:
    def __init__(self, store: ObjectStore):
        self.store = store
        self._pkgs: Dict[str, Package] = {}

    def put(self, files_b64: Dict[str, str], meta: Optional[Dict[str, str]] = None) -> Package:
        files = {name: base64.b64decode(blob) for name, blob in files_b64.items()}
        pid = uuid.uuid4().hex[:12]
        pkg = Package(package_id=pid, files=files, meta=dict(meta or {}))
        # Persist train.py + data as a zip-like sidecar JSON index + individual objects
        for name, data in files.items():
            uri = self.store.put_bytes("packages", f"{pid}_{name}", data)
            pkg.uri = uri
        self._pkgs[pid] = pkg
        return pkg

    def get(self, package_id: str) -> Optional[Package]:
        return self._pkgs.get(package_id)

    def files_b64(self, package_id: str) -> Dict[str, str]:
        pkg = self.get(package_id)
        if not pkg:
            return {}
        return {k: base64.b64encode(v).decode("ascii") for k, v in pkg.files.items()}
