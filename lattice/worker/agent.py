from __future__ import annotations

import argparse
import asyncio
import os
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

ROOT = Path(__file__).resolve().parents[2]
PKG = Path(__file__).resolve().parents[1]
if str(PKG) not in sys.path:
    sys.path.insert(0, str(PKG.parent))

from lattice.protocol.messages import MAX_MESSAGE_BYTES, MessageType, decode, encode, make
from lattice.worker.consent import ensure_consent
from lattice.worker.qos import apply_priority, cpu_busy_ratio
from lattice.worker.runners import run_task


class WorkerAgent:
    def __init__(
        self,
        master: str,
        kind: str,
        name: str,
        token: str,
        idle_only: bool = False,
        threads: int = 0,
    ):
        host, port_s = master.split(":")
        self.host = host
        self.port = int(port_s)
        self.kind = kind
        self.name = name
        self.token = token
        self.idle_only = idle_only
        self.threads = threads
        self.worker_id = uuid.uuid4().hex[:8]
        self.paused = False
        self._reader: Optional[asyncio.StreamReader] = None
        self._writer: Optional[asyncio.StreamWriter] = None

    async def run(self) -> None:
        apply_priority()
        self._reader, self._writer = await asyncio.open_connection(
            self.host, self.port, limit=MAX_MESSAGE_BYTES
        )
        cores = os.cpu_count() or 1
        reg = make(
            MessageType.REGISTER,
            worker_id=self.worker_id,
            kind=self.kind,
            name=self.name,
            cores=cores,
            memory_mb=4096,
            token=self.token,
        )
        await self._send(reg)
        reply = await self._recv()
        if not reply or not reply.get("ok"):
            raise SystemExit(f"register failed: {reply}")
        self.worker_id = str(reply.get("worker_id") or self.worker_id)
        print(f"[worker] joined as {self.name} id={self.worker_id} kind={self.kind}")

        hb = asyncio.create_task(self._heartbeat_loop())
        try:
            while True:
                msg = await self._recv()
                if msg is None:
                    break
                mtype = msg.get("type")
                if mtype == MessageType.TASK_ASSIGN.value:
                    await self._handle_task(msg)
        finally:
            hb.cancel()
            if self._writer:
                self._writer.close()
                await self._writer.wait_closed()

    async def _heartbeat_loop(self) -> None:
        while True:
            await self._send(
                make(
                    MessageType.HEARTBEAT,
                    worker_id=self.worker_id,
                    paused=self.paused,
                    token=self.token,
                )
            )
            await asyncio.sleep(2.0)

    async def _handle_task(self, msg: Dict[str, Any]) -> None:
        if self.paused:
            return
        if self.idle_only and cpu_busy_ratio() > 0.55:
            print("[worker] skipping task — CPU busy (idle-only)")
            return
        tid = msg.get("task_id")
        kernel = str(msg.get("kernel") or "")
        spec = dict(msg.get("spec") or {})
        if self.threads > 0:
            spec["threads"] = self.threads
        package_files = dict(msg.get("package_files") or {})
        print(f"[worker] task {tid} kernel={kernel}")
        try:
            result = await asyncio.to_thread(run_task, kernel, spec, package_files)
            ok = True
            err = None
        except Exception as exc:  # noqa: BLE001
            result = {"error": str(exc)}
            ok = False
            err = str(exc)
            print(f"[worker] task failed: {exc}")
        await self._send(
            make(
                MessageType.TASK_RESULT,
                task_id=tid,
                job_id=msg.get("job_id"),
                worker_id=self.worker_id,
                ok=ok,
                error=err,
                result=result,
                token=self.token,
            )
        )

    async def _send(self, msg: Dict[str, Any]) -> None:
        assert self._writer
        self._writer.write(encode(msg))
        await self._writer.drain()

    async def _recv(self) -> Optional[Dict[str, Any]]:
        assert self._reader
        line = await self._reader.readline()
        if not line:
            return None
        return decode(line)


def main() -> None:
    p = argparse.ArgumentParser(description="Lattice worker")
    p.add_argument("--master", default="127.0.0.1:9100")
    p.add_argument("--kind", default="campus", choices=["campus", "cloud", "mpi"])
    p.add_argument("--name", default="")
    p.add_argument("--token", default="")
    p.add_argument("--auto-consent", action="store_true")
    p.add_argument("--idle-only", action="store_true")
    p.add_argument("--threads", type=int, default=0)
    args = p.parse_args()
    token = args.token or os.environ.get("HPC_JOIN_TOKEN") or ""
    name = args.name or f"{args.kind}-{uuid.uuid4().hex[:4]}"
    if not ensure_consent(auto=args.auto_consent):
        raise SystemExit("consent declined")
    agent = WorkerAgent(
        master=args.master,
        kind=args.kind,
        name=name,
        token=token,
        idle_only=args.idle_only,
        threads=args.threads,
    )
    try:
        asyncio.run(agent.run())
    except KeyboardInterrupt:
        print("[worker] leave")


if __name__ == "__main__":
    main()
