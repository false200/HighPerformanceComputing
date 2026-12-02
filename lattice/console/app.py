from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

ROOT = Path(__file__).resolve().parents[2]
PKG = Path(__file__).resolve().parents[1]
STATIC = Path(__file__).resolve().parent / "static"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lattice.protocol.messages import MAX_MESSAGE_BYTES, MessageType, decode, encode, make

app = Flask(__name__, static_folder=str(STATIC), static_url_path="/static")
MASTER = ("127.0.0.1", 9100)
JOIN_TOKEN = ""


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


@app.get("/")
def index():
    return send_from_directory(STATIC, "index.html")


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
    global MASTER, JOIN_TOKEN
    p = argparse.ArgumentParser()
    p.add_argument("--master", default="127.0.0.1:9100")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--token", default="")
    args = p.parse_args()
    host, port_s = args.master.split(":")
    MASTER = (host, int(port_s))
    JOIN_TOKEN = args.token or os.environ.get("HPC_JOIN_TOKEN", "")
    print(f"[console] master={MASTER[0]}:{MASTER[1]} http://0.0.0.0:{args.port}")
    app.run(host="0.0.0.0", port=args.port, threaded=True)


if __name__ == "__main__":
    main()
