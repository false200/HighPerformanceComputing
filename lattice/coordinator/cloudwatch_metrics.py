from __future__ import annotations

import time
from typing import Dict, List, Optional, Tuple


class CloudWatchSink:
    def __init__(self, enabled: bool, namespace: str, region: str):
        self.enabled = enabled
        self.namespace = namespace
        self.region = region
        self._client = None
        self._last_flush = 0.0

    def _client_lazy(self):
        if self._client is None:
            import boto3

            self._client = boto3.client("cloudwatch", region_name=self.region)
        return self._client

    def put_metrics(
        self,
        metrics: List[Tuple[str, float, str]],
        dims: Optional[Dict[str, str]] = None,
    ) -> None:
        if not self.enabled:
            return
        try:
            dim_list = [{"Name": k, "Value": v} for k, v in (dims or {}).items()]
            payload = [
                {
                    "MetricName": name,
                    "Value": value,
                    "Unit": unit,
                    "Dimensions": dim_list,
                    "Timestamp": time.time(),
                }
                for name, value, unit in metrics
            ]
            self._client_lazy().put_metric_data(Namespace=self.namespace, MetricData=payload)
        except Exception as exc:  # noqa: BLE001 — never break the grid for telemetry
            print(f"[cloudwatch] skip: {exc}")
