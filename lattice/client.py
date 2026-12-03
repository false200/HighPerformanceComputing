from __future__ import annotations

import argparse
import asyncio
import atexit
import base64
import json
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lattice.protocol.messages import MAX_MESSAGE_BYTES, MessageType, decode, encode, make


async def rpc(host: str, port: int, msg: Dict[str, Any], timeout: float = 30.0) -> Optional[Dict[str, Any]]:
    reader, writer = await asyncio.open_connection(host, port, limit=MAX_MESSAGE_BYTES)
    try:
        writer.write(encode(msg))
        await writer.drain()
        line = await asyncio.wait_for(reader.readline(), timeout=timeout)
        return decode(line)
    finally:
        writer.close()
        await writer.wait_closed()


def _token(args: argparse.Namespace) -> str:
    return (args.token or os.environ.get("HPC_JOIN_TOKEN") or "").strip()


async def submit_flow(args: argparse.Namespace) -> int:
    host, port_s = args.master.split(":")
    port = int(port_s)
    tok = _token(args)
    user_id = args.user_id or uuid.uuid4().hex[:8]

    await rpc(
        host,
        port,
        make(MessageType.USER_HELLO, user_id=user_id, name=args.name or user_id, token=tok),
    )

    def _bye_sync() -> None:
        try:
            asyncio.run(rpc(host, port, make(MessageType.USER_BYE, user_id=user_id, token=tok)))
        except Exception:
            pass

    atexit.register(_bye_sync)

    package_id = None
    params: Dict[str, Any] = {}
    kernel = args.kernel
    job_path = args.job or args.train
    data_path = args.data or args.csv
    if job_path and data_path:
        job_p = Path(job_path)
        data_p = Path(data_path)
        # Always ship the Python entry as *.py so workers can load it
        job_name = job_p.name if job_p.suffix.lower() == ".py" else "job.py"
        files = {
            job_name: base64.b64encode(job_p.read_bytes()).decode("ascii"),
            data_p.name: base64.b64encode(data_p.read_bytes()).decode("ascii"),
        }
        put = await rpc(
            host,
            port,
            make(MessageType.PACKAGE_PUT, files=files, meta={"kind": "userjob"}, token=tok),
        )
        if not put or not put.get("ok"):
            print("package failed:", put)
            return 1
        package_id = put["package_id"]
        kernel = "userjob"
        params = {
            "label_col": args.label,
            "epochs": args.epochs,
            "lr": args.lr,
            "expand": int(getattr(args, "expand", 0) or 64),
            "mem_mb": int(getattr(args, "mem_mb", 0) or 1024),
            "prefer_gpu": "1" if getattr(args, "prefer_gpu", True) else "0",
            "min_seconds": float(args.duration) if args.duration and args.duration > 0 else 60.0,
            "copies": 40,
        }
        if args.duration and args.duration > 0:
            params["duration_sec"] = float(args.duration)

    if args.assist:
        assist = await rpc(host, port, make(MessageType.AI_ASSIST, prompt=args.assist, token=tok))
        if assist and assist.get("ok"):
            print("AI assist:", assist.get("advice"))
            if not args.chunks:
                args.chunks = int(assist.get("chunks") or 8)
            if args.policy == "hybrid" and assist.get("policy"):
                args.policy = assist["policy"]

    sub = await rpc(
        host,
        port,
        make(
            MessageType.JOB_SUBMIT,
            kernel=kernel,
            policy=args.policy,
            chunks=args.chunks,
            deadline_sec=args.deadline,
            package_id=package_id,
            params=params,
            user_id=user_id,
            token=tok,
        ),
    )
    if not sub or not sub.get("ok"):
        print("submit failed:", sub)
        return 1

    job_id = sub["job_id"]
    print(f"submitted {job_id} tasks={sub.get('tasks')}")
    code = 2
    try:
        t0 = time.time()
        while time.time() - t0 < args.timeout:
            st = await rpc(
                host,
                port,
                make(MessageType.JOB_STATUS, job_id=job_id, user_id=user_id, token=tok),
            )
            if not st:
                await asyncio.sleep(0.5)
                continue
            print(f"progress {st.get('done')}/{st.get('total')}", flush=True)
            if st.get("finished"):
                print(json.dumps(st, indent=2))
                code = 0
                break
            await asyncio.sleep(0.5)
        else:
            print("timeout")
            code = 2
    except (KeyboardInterrupt, asyncio.CancelledError):
        print("\n[client] interrupted — cancelling job on gateway")
        code = 130
    finally:
        # Force-stop all worker/AWS-side resources for this submitter
        try:
            await rpc(
                host,
                port,
                make(MessageType.JOB_CANCEL, user_id=user_id, job_id=job_id, token=tok),
            )
        except Exception:
            pass
        try:
            await rpc(host, port, make(MessageType.USER_BYE, user_id=user_id, token=tok))
        except Exception:
            pass
    return code


def main() -> None:
    p = argparse.ArgumentParser(description="Lattice job client")
    p.add_argument("--master", default="127.0.0.1:9100")
    p.add_argument(
        "--kernel",
        default="heat2d",
        choices=["heat2d", "batch", "irregular", "userjob", "mpi_heat", "mpi_matmul"],
    )
    p.add_argument("--policy", default="hybrid", choices=["hybrid", "campus_only", "cloud_only"])
    p.add_argument("--chunks", type=int, default=8)
    p.add_argument("--deadline", type=float, default=120.0)
    p.add_argument("--timeout", type=float, default=300.0)
    p.add_argument("--token", default="")
    p.add_argument("--job", default="", help="Python job file to ship to workers")
    p.add_argument("--data", default="", help="Data file (CSV) to ship with the job")
    p.add_argument("--train", default="", help="Alias for --job (compat)")
    p.add_argument("--csv", default="", help="Alias for --data (compat)")
    p.add_argument("--label", default="label")
    p.add_argument("--epochs", type=int, default=40)
    p.add_argument("--lr", type=float, default=0.08)
    p.add_argument("--expand", type=int, default=12, help="Feature expand factor for ml_load")
    p.add_argument("--mem-mb", type=int, default=256, help="Scratch RAM target MB for ml_load")
    p.add_argument("--prefer-gpu", dest="prefer_gpu", action="store_true", default=True, help="Try torch CUDA in ml_load")
    p.add_argument("--no-prefer-gpu", dest="prefer_gpu", action="store_false")
    p.add_argument(
        "--duration",
        type=float,
        default=0.0,
        help="Per-shard busy seconds for demo_long_job train.py (0 = trainer default)",
    )
    p.add_argument("--name", default="")
    p.add_argument("--user-id", default="")
    p.add_argument("--assist", default="", help="Natural-language assist before submit")
    args = p.parse_args()
    raise SystemExit(asyncio.run(submit_flow(args)))


if __name__ == "__main__":
    main()
