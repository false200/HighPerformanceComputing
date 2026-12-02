from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time
from pathlib import Path

from flask import Flask, g, jsonify, request, send_from_directory

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lattice.coordinator.cloudwatch_metrics import CloudWatchSink
from lattice.protocol.messages import MAX_MESSAGE_BYTES, MessageType, decode, encode, make

app = Flask(__name__, static_folder=str(Path(__file__).resolve().parent / "static"), static_url_path="/static")
MASTER = ("127.0.0.1", 9100)
JOIN_TOKEN = ""
CW: CloudWatchSink | None = None


async def _rpc(msg: dict) -> dict:
    host, port = MASTER
    reader, writer = await asyncio.open_connection(host, port, limit=MAX_MESSAGE_BYTES)
    try:
        if JOIN_TOKEN and "token" not in msg:
            msg = {**msg, "token": JOIN_TOKEN}
        writer.write(encode(msg))
        await writer.drain()
        line = await reader.readline()
        return decode(line) or {}
    finally:
        writer.close()
        await writer.wait_closed()


@app.before_request
def _api_timer_start():
    g._t0 = time.perf_counter()


@app.after_request
def _api_timer_end(resp):
    if CW is None:
        return resp
    path = request.path or ""
    if not (path.startswith("/api/") or path == "/"):
        return resp
    elapsed_ms = (time.perf_counter() - getattr(g, "_t0", time.perf_counter())) * 1000.0
    route = path if path.startswith("/api/") else "static"
    CW.put_metrics(
        [
            ("ConsoleApiRequests", 1.0, "Count"),
            ("ConsoleApiLatencyMs", elapsed_ms, "Milliseconds"),
        ],
        dims={"Route": route, "Method": request.method, "Status": str(resp.status_code)},
    )
    return resp


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/api/status")
def status():
    try:
        metrics = asyncio.run(_rpc(make(MessageType.METRICS)))
        if metrics.get("type") == MessageType.ERROR.value:
            return jsonify({"error": metrics.get("error", "metrics failed")}), 503
        job = None
        try:
            job = asyncio.run(_rpc(make(MessageType.JOB_STATUS)))
            if job.get("type") == MessageType.ERROR.value:
                job = None
        except Exception:
            job = None
        return jsonify(
            {
                "topology": metrics.get("topology"),
                "metrics": {"burst": metrics.get("burst"), "workers": metrics.get("workers")},
                "job": job,
            }
        )
    except Exception as exc:
        return jsonify({"error": str(exc)}), 503


@app.post("/api/ai/assist")
def ai_assist():
    body = request.get_json(force=True, silent=True) or {}
    prompt = str(body.get("prompt") or "")
    try:
        out = asyncio.run(_rpc(make(MessageType.AI_ASSIST, prompt=prompt)))
        if not out.get("ok"):
            return jsonify({"error": out.get("error", "ai failed")}), 503
        return jsonify(out)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 503


def main() -> None:
    global MASTER, JOIN_TOKEN, CW
    p = argparse.ArgumentParser()
    p.add_argument("--master", default="127.0.0.1:9100")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--token", default="")
    p.add_argument("--region", default=os.environ.get("AWS_REGION") or "us-east-1")
    args = p.parse_args()
    host, port_s = args.master.split(":")
    MASTER = (host, int(port_s))
    JOIN_TOKEN = args.token or os.environ.get("HPC_JOIN_TOKEN", "")
    CW = CloudWatchSink(enabled=True, namespace="Lattice", region=args.region)
    print(f"[console] master={MASTER[0]}:{MASTER[1]} http://0.0.0.0:{args.port}")
    app.run(host="0.0.0.0", port=args.port, threaded=True)


if __name__ == "__main__":
    main()
