from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional


class ObjectStore:
    """Local disk or S3 object store for packages, checkpoints, results."""

    def __init__(self, cfg: Dict[str, Any]):
        storage = cfg.get("storage") or {}
        self.backend = str(storage.get("backend") or "local").lower()
        self.local_root = Path(storage.get("local_root") or "data")
        self.s3_bucket = storage.get("s3_bucket")
        self.s3_prefix = str(storage.get("s3_prefix") or "lattice/").rstrip("/") + "/"
        self.s3_region = storage.get("s3_region") or (cfg.get("aws") or {}).get("region") or "us-east-1"
        self._s3 = None
        for sub in ("packages", "checkpoints", "results", "logs"):
            (self.local_root / sub).mkdir(parents=True, exist_ok=True)
        if self.backend == "s3":
            if not self.s3_bucket:
                raise ValueError("storage.s3_bucket required when backend=s3")
            import boto3

            self._s3 = boto3.client("s3", region_name=self.s3_region)

    def _key(self, kind: str, name: str) -> str:
        return f"{self.s3_prefix}{kind}/{name}"

    def put_bytes(self, kind: str, name: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        if self.backend == "s3":
            key = self._key(kind, name)
            self._s3.put_object(Bucket=self.s3_bucket, Key=key, Body=data, ContentType=content_type)
            return f"s3://{self.s3_bucket}/{key}"
        path = self.local_root / kind / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return str(path.resolve())

    def put_json(self, kind: str, name: str, obj: Any) -> str:
        raw = json.dumps(obj, indent=2, default=str).encode("utf-8")
        return self.put_bytes(kind, name, raw, content_type="application/json")

    def get_bytes(self, uri_or_name: str, kind: str = "packages") -> bytes:
        if uri_or_name.startswith("s3://"):
            _, _, rest = uri_or_name.partition("s3://")
            bucket, _, key = rest.partition("/")
            import boto3

            client = self._s3 or boto3.client("s3", region_name=self.s3_region)
            return client.get_object(Bucket=bucket, Key=key)["Body"].read()
        path = Path(uri_or_name)
        if path.is_file():
            return path.read_bytes()
        return (self.local_root / kind / uri_or_name).read_bytes()

    def put_checkpoint(self, job_id: str, task_id: str, payload: Dict[str, Any]) -> str:
        return self.put_json("checkpoints", f"{job_id}_{task_id}.json", payload)

    def put_result(self, job_id: str, payload: Dict[str, Any]) -> str:
        return self.put_json("results", f"{job_id}.json", payload)
