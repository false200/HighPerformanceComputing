from __future__ import annotations

import time
from typing import Any, Dict, List, Optional


class BurstController:
    """Launch / retire short-lived AWS MPI/cloud workers from ECR."""

    def __init__(self, cfg: Dict[str, Any]):
        self.cfg = cfg
        aws = cfg.get("aws") or {}
        sched = cfg.get("scheduling") or {}
        self.region = aws.get("region") or "us-east-1"
        self.max_vms = int(sched.get("max_cloud_vms") or 2)
        self.idle_timeout = float(sched.get("cloud_idle_timeout_sec") or 45.0)
        self.force = False
        self._ec2 = None
        self._launched: Dict[str, Dict[str, Any]] = {}  # instance_id -> meta

    def _client(self):
        if self._ec2 is None:
            import boto3

            self._ec2 = boto3.client("ec2", region_name=self.region)
        return self._ec2

    def should_burst(self, campus_count: int, reclaim_rate: float, waiting: int) -> bool:
        if self.force:
            return True
        if campus_count <= 0 and waiting > 0:
            return True
        thresh = float((self.cfg.get("scheduling") or {}).get("reclaim_rate_threshold") or 0.3)
        if reclaim_rate >= thresh and waiting > 0:
            return True
        return False

    def active_count(self) -> int:
        return len(self._launched)

    def evaluate_and_launch(
        self,
        campus_count: int,
        reclaim_rate: float,
        waiting: int,
        join_token: str,
        master_host: str,
        master_port: int,
        for_mpi: bool = False,
    ) -> List[str]:
        if not self.should_burst(campus_count, reclaim_rate, waiting) and not for_mpi:
            return []
        if self.active_count() >= self.max_vms:
            return []
        aws = self.cfg.get("aws") or {}
        ami = aws.get("mpi_ami")
        sg = aws.get("security_group")
        subnet = aws.get("subnet")
        instance_type = aws.get("mpi_instance_type") or "t3.small"
        ecr_repo = aws.get("ecr_repo") or "lattice-engine"
        ecr_tag = aws.get("ecr_tag") or "latest"
        key_name = aws.get("key_name")
        if not ami or not sg:
            print("[burst] aws.mpi_ami / security_group not set — skip launch")
            return []
        account = None
        try:
            import boto3

            account = boto3.client("sts").get_caller_identity()["Account"]
        except Exception:
            account = "000000000000"
        image = f"{account}.dkr.ecr.{self.region}.amazonaws.com/{ecr_repo}:{ecr_tag}"
        kind = "mpi" if for_mpi else "cloud"
        userdata = f"""#!/bin/bash
set -euo pipefail
dnf -y install docker || yum -y install docker
systemctl enable --now docker
aws ecr get-login-password --region {self.region} | docker login --username AWS --password-stdin {account}.dkr.ecr.{self.region}.amazonaws.com
docker pull {image}
docker run -d --name lattice-worker --network host \\
  -e HPC_JOIN_TOKEN='{join_token}' \\
  {image} worker --master {master_host}:{master_port} --kind {kind} --auto-consent --name aws-{kind}
"""
        kwargs: Dict[str, Any] = {
            "ImageId": ami,
            "InstanceType": instance_type,
            "MinCount": 1,
            "MaxCount": 1,
            "SecurityGroupIds": [sg],
            "UserData": userdata,
            "TagSpecifications": [
                {
                    "ResourceType": "instance",
                    "Tags": [
                        {"Key": "Name", "Value": f"lattice-{kind}"},
                        {"Key": "LatticeRole", "Value": kind},
                    ],
                }
            ],
            "IamInstanceProfile": {"Name": "LatticeGatewayProfile"},
        }
        if subnet:
            kwargs["SubnetId"] = subnet
        if key_name:
            kwargs["KeyName"] = key_name
        try:
            resp = self._client().run_instances(**kwargs)
            ids = []
            for inst in resp.get("Instances") or []:
                iid = inst["InstanceId"]
                self._launched[iid] = {"launched_at": time.time(), "kind": kind, "idle_since": None}
                ids.append(iid)
                print(f"[burst] launched {iid} kind={kind}")
            return ids
        except Exception as exc:  # noqa: BLE001
            print(f"[burst] launch failed: {exc}")
            return []

    def note_activity(self, cloud_busy: bool) -> None:
        now = time.time()
        for meta in self._launched.values():
            if cloud_busy:
                meta["idle_since"] = None
            elif meta.get("idle_since") is None:
                meta["idle_since"] = now

    def retire_idle(self) -> List[str]:
        now = time.time()
        retire = []
        for iid, meta in list(self._launched.items()):
            idle_since = meta.get("idle_since")
            if idle_since is not None and now - idle_since >= self.idle_timeout:
                retire.append(iid)
        if not retire:
            return []
        try:
            self._client().terminate_instances(InstanceIds=retire)
            for iid in retire:
                self._launched.pop(iid, None)
                print(f"[burst] retired {iid}")
        except Exception as exc:  # noqa: BLE001
            print(f"[burst] retire failed: {exc}")
        return retire
