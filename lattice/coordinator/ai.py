from __future__ import annotations

import json
from typing import Any, Dict, Optional


class AIAdvisor:
    """Bedrock-backed advisor. Never schedules work — only suggests / explains."""

    def __init__(self, cfg: Dict[str, Any]):
        br = cfg.get("bedrock") or {}
        self.enabled = bool(br.get("enabled", True))
        self.region = br.get("region") or (cfg.get("aws") or {}).get("region") or "us-east-1"
        self.model_id = br.get("model_id") or "amazon.nova-lite-v1:0"
        self._client = None

    def _client_lazy(self):
        if self._client is None:
            import boto3

            self._client = boto3.client("bedrock-runtime", region_name=self.region)
        return self._client

    def _invoke(self, system: str, user: str) -> str:
        if not self.enabled:
            return self._offline(user)
        try:
            body = {
                "messages": [
                    {
                        "role": "user",
                        "content": [{"text": f"{system}\n\n{user}"}],
                    }
                ],
                "inferenceConfig": {"maxTokens": 400, "temperature": 0.2},
            }
            resp = self._client_lazy().invoke_model(
                modelId=self.model_id,
                contentType="application/json",
                accept="application/json",
                body=json.dumps(body),
            )
            payload = json.loads(resp["body"].read())
            # Nova / Converse-style
            if "output" in payload and "message" in payload["output"]:
                parts = payload["output"]["message"].get("content") or []
                texts = [p.get("text", "") for p in parts if isinstance(p, dict)]
                return "\n".join(t for t in texts if t).strip() or self._offline(user)
            if "results" in payload:
                return str(payload["results"][0].get("outputText") or "").strip() or self._offline(user)
            return json.dumps(payload)[:800]
        except Exception as exc:  # noqa: BLE001
            return f"{self._offline(user)}\n\n(Bedrock unavailable: {exc})"

    def _offline(self, user: str) -> str:
        lower = user.lower()
        if "reclaim" in lower:
            return (
                "A peer left or missed heartbeats. Unfinished shards were requeued. "
                "If reclaim keeps rising, prefer hybrid/cloud policy or launch MPI/cloud burst."
            )
        if "summar" in lower or "finished" in lower:
            return "Job finished. Check checksum/merged weights on the console and results store."
        return (
            "Suggested defaults: chunks=8, policy=hybrid if campus peers are online; "
            "campus_only if you must stay on donated machines; cloud_only/MPI for tightly coupled kernels. "
            "Reject submit when zero workers are connected."
        )

    def assist_submit(self, prompt: str, context: Dict[str, Any]) -> Dict[str, Any]:
        system = (
            "You are Lattice, a campus HPC grid advisor. Recommend chunks (int), "
            "policy (campus_only|hybrid|cloud_only), and a short warning. "
            "Reply with JSON keys: chunks, policy, advice."
        )
        user = f"User request:\n{prompt}\n\nCluster context:\n{json.dumps(context, default=str)}"
        text = self._invoke(system, user)
        chunks = int(context.get("suggested_chunks") or 8)
        policy = str(context.get("suggested_policy") or "hybrid")
        # Best-effort parse JSON from model
        try:
            start = text.find("{")
            end = text.rfind("}")
            if start >= 0 and end > start:
                parsed = json.loads(text[start : end + 1])
                chunks = int(parsed.get("chunks", chunks))
                policy = str(parsed.get("policy", policy))
                advice = str(parsed.get("advice") or text)
            else:
                advice = text
        except Exception:
            advice = text
        workers = int(context.get("campus_workers") or 0) + int(context.get("cloud_workers") or 0)
        if workers <= 0:
            advice = "No workers connected — submit will be rejected until a Worker.bat peer joins.\n" + advice
        return {"chunks": chunks, "policy": policy, "advice": advice, "raw": text}

    def explain_reclaim(self, context: Dict[str, Any]) -> str:
        system = "Explain a Lattice reclaim event in 2-3 short sentences for an operator console."
        return self._invoke(system, json.dumps(context, default=str))

    def summarize_job(self, context: Dict[str, Any]) -> str:
        system = "Summarize a finished Lattice job for the console in 2-3 short sentences."
        return self._invoke(system, json.dumps(context, default=str))
