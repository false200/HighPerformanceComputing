from __future__ import annotations

import argparse
import asyncio
import os
import secrets
import sys
import time
from functools import wraps
from pathlib import Path

from flask import (
    Flask,
    g,
    jsonify,
    redirect,
    render_template_string,
    request,
    send_from_directory,
    session,
    url_for,
)

ROOT = Path(__file__).resolve().parents[2]
STATIC = Path(__file__).resolve().parent / "static"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lattice.accounts_db import AccountsDB
from lattice.coordinator.cloudwatch_metrics import CloudWatchSink
from lattice.protocol.messages import MAX_MESSAGE_BYTES, MessageType, decode, encode, make

app = Flask(__name__, static_folder=str(STATIC), static_url_path="/static")
app.secret_key = os.environ.get("LATTICE_SESSION_SECRET") or secrets.token_hex(24)
MASTER = ("127.0.0.1", 9100)
JOIN_TOKEN = ""
CW: CloudWatchSink | None = None
DB = AccountsDB()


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


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            if request.path.startswith("/api/"):
                return jsonify({"error": "login required"}), 401
            return redirect(url_for("login_page"))
        return fn(*args, **kwargs)

    return wrapper


@app.before_request
def _api_timer_start():
    g._t0 = time.perf_counter()


@app.after_request
def _api_timer_end(resp):
    if CW is None:
        return resp
    path = request.path or ""
    if not path.startswith("/api/"):
        return resp
    elapsed_ms = (time.perf_counter() - getattr(g, "_t0", time.perf_counter())) * 1000.0
    CW.put_metrics(
        [
            ("ConsoleApiRequests", 1.0, "Count"),
            ("ConsoleApiLatencyMs", elapsed_ms, "Milliseconds"),
        ],
        dims={"Route": path, "Method": request.method, "Status": str(resp.status_code)},
    )
    return resp


@app.get("/")
def index():
    return send_from_directory(STATIC, "index.html")


@app.get("/app")
@login_required
def app_home():
    return send_from_directory(STATIC, "app.html")


@app.get("/login")
def login_page():
    if session.get("user_id"):
        return redirect(url_for("app_home"))
    return send_from_directory(STATIC, "login.html")


@app.get("/signup")
def signup_page():
    if session.get("user_id"):
        return redirect(url_for("app_home"))
    return send_from_directory(STATIC, "signup.html")


@app.post("/api/signup")
def api_signup():
    body = request.get_json(force=True, silent=True) or {}
    try:
        user = DB.create_user(
            username=str(body.get("username") or ""),
            password=str(body.get("password") or ""),
            role=str(body.get("role") or "both"),
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["role"] = user["role"]
    return jsonify({"ok": True, "user": user})


@app.post("/api/login")
def api_login():
    body = request.get_json(force=True, silent=True) or {}
    user = DB.authenticate(str(body.get("username") or ""), str(body.get("password") or ""))
    if not user:
        return jsonify({"error": "invalid username or password"}), 401
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["role"] = user["role"]
    return jsonify({"ok": True, "user": user})


@app.post("/api/logout")
def api_logout():
    session.clear()
    return jsonify({"ok": True})


@app.get("/api/me")
@login_required
def api_me():
    return jsonify(
        {
            "id": session["user_id"],
            "username": session["username"],
            "role": session.get("role") or "both",
        }
    )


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


@app.get("/api/requests")
@login_required
def api_list_requests():
    status_f = request.args.get("status")
    rows = DB.list_requests(status=status_f)
    for r in rows:
        r["consents"] = DB.list_consents(r["id"])
    return jsonify({"requests": rows})


@app.post("/api/requests")
@login_required
def api_create_request():
    body = request.get_json(force=True, silent=True) or {}
    title = str(body.get("title") or "").strip()
    description = str(body.get("description") or "").strip()
    if not title or not description:
        return jsonify({"error": "title and description required"}), 400
    try:
        row = DB.create_request(
            requester_id=session["user_id"],
            title=title,
            description=description,
            kernel=str(body.get("kernel") or "heat2d"),
            chunks=int(body.get("chunks") or 8),
            policy=str(body.get("policy") or "campus_only"),
        )
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"ok": True, "request": row})


@app.get("/api/requests/<request_id>")
@login_required
def api_get_request(request_id: str):
    row = DB.get_request(request_id)
    if not row:
        return jsonify({"error": "not found"}), 404
    row["consents"] = DB.list_consents(request_id)
    return jsonify({"request": row})


@app.post("/api/requests/<request_id>/consent")
@login_required
def api_consent(request_id: str):
    body = request.get_json(force=True, silent=True) or {}
    try:
        consent = DB.add_consent(
            request_id=request_id,
            donor_user_id=session["user_id"],
            cores=int(body.get("cores") or 1),
            memory_mb=int(body.get("memory_mb") or 1024),
            gpus=int(body.get("gpus") or 0),
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"ok": True, "consent": consent, "request": DB.get_request(request_id)})


@app.post("/api/requests/<request_id>/submit")
@login_required
def api_submit_request(request_id: str):
    req = DB.get_request(request_id)
    if not req:
        return jsonify({"error": "not found"}), 404
    if req["requester_id"] != session["user_id"]:
        return jsonify({"error": "only the requester can submit this job"}), 403
    if int(req.get("consent_count") or 0) < 1:
        return jsonify({"error": "need at least one donor consent before submit"}), 400
    if req["status"] != "open":
        return jsonify({"error": f"request status is {req['status']}"}), 400
    try:
        out = asyncio.run(
            _rpc(
                make(
                    MessageType.JOB_SUBMIT,
                    kernel=req["kernel"],
                    chunks=int(req["chunks"]),
                    policy=req["policy"],
                    deadline_sec=300,
                    user_id=session["username"],
                    request_id=request_id,
                )
            )
        )
    except Exception as exc:
        return jsonify({"error": str(exc)}), 503
    if not out.get("ok"):
        return jsonify({"error": out.get("error", "submit failed")}), 400
    return jsonify({"ok": True, "job": out, "request": DB.get_request(request_id)})


@app.get("/api/analytics")
@login_required
def api_analytics():
    data = DB.analytics()
    # Merge live topology snapshot when available
    try:
        metrics = asyncio.run(_rpc(make(MessageType.METRICS)))
        topo = metrics.get("topology") or {}
        data["live_workers"] = len(topo.get("workers") or [])
        data["live_users"] = len(topo.get("users") or [])
        data["live_jobs"] = len(topo.get("jobs") or [])
    except Exception:
        data["live_workers"] = 0
        data["live_users"] = 0
        data["live_jobs"] = 0
    return jsonify(data)


def main() -> None:
    global MASTER, JOIN_TOKEN, CW, DB
    p = argparse.ArgumentParser()
    p.add_argument("--master", default="127.0.0.1:9100")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--token", default="")
    p.add_argument("--region", default=os.environ.get("AWS_REGION") or "us-east-1")
    p.add_argument("--db", default=os.environ.get("LATTICE_WEB_DB") or "")
    args = p.parse_args()
    host, port_s = args.master.split(":")
    MASTER = (host, int(port_s))
    JOIN_TOKEN = args.token or os.environ.get("HPC_JOIN_TOKEN", "")
    CW = CloudWatchSink(enabled=True, namespace="Lattice", region=args.region)
    if args.db:
        DB = AccountsDB(args.db)
    print(f"[console] master={MASTER[0]}:{MASTER[1]} http://0.0.0.0:{args.port} db={DB.path}")
    app.run(host="0.0.0.0", port=args.port, threaded=True)


if __name__ == "__main__":
    main()
