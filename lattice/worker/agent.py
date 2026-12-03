from __future__ import annotations

import argparse
import asyncio
import os
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, Optional, Set

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lattice.protocol.messages import MAX_MESSAGE_BYTES, MessageType, decode, encode, make
from lattice.worker.consent import ResourceOffer, ask_account_username, ensure_consent
from lattice.worker.qos import apply_priority, cpu_busy_ratio
from lattice.worker.runners import kill_task, run_task


class WorkerAgent:
    def __init__(
        self,
        master: str,
        kind: str,
        name: str,
        token: str,
        offer: ResourceOffer,
        idle_only: bool = False,
        threads: int = 0,
        account_username: str = "",
    ):
        host, port_s = master.split(":")
        self.host = host
        self.port = int(port_s)
        self.kind = kind
        self.name = name
        self.token = token
        self.offer = offer
        self.idle_only = idle_only
        self.threads = threads if threads > 0 else offer.cores
        self.account_username = (account_username or "").strip()
        self.worker_id = uuid.uuid4().hex[:8]
        self.paused = False
        self._reader: Optional[asyncio.StreamReader] = None
        self._writer: Optional[asyncio.StreamWriter] = None
        self._send_lock = asyncio.Lock()
        self._running: Dict[str, asyncio.Task] = {}
        self._cancel_ids: Set[str] = set()

    async def run(self) -> None:
        """Stay online forever: reconnect after network blips / gateway restarts."""
        apply_priority()
        backoff = 1.0
        while True:
            try:
                await self._session()
                backoff = 1.0
            except asyncio.CancelledError:
                raise
            except KeyboardInterrupt:
                raise
            except Exception as exc:  # noqa: BLE001
                print(f"[worker] session ended ({exc}); reconnecting in {backoff:.0f}s…")
            else:
                print(f"[worker] disconnected; reconnecting in {backoff:.0f}s…")
            kill_task()  # drop any leftover child procs
            await asyncio.sleep(backoff)
            backoff = min(15.0, backoff * 1.5)

    async def _session(self) -> None:
        self._reader, self._writer = await asyncio.open_connection(
            self.host, self.port, limit=MAX_MESSAGE_BYTES
        )
        reg = make(
            MessageType.REGISTER,
            worker_id=self.worker_id,
            kind=self.kind,
            name=self.name,
            cores=self.offer.cores,
            memory_mb=self.offer.memory_mb,
            caps={
                "gpus": self.offer.gpus,
                "gpu_names": self.offer.gpu_names,
                "max_cores": self.offer.max_cores,
                "max_memory_mb": self.offer.max_memory_mb,
            },
            token=self.token,
        )
        if self.account_username:
            reg["account_username"] = self.account_username
        await self._send(reg)
        reply = await self._recv()
        if not reply or not reply.get("ok"):
            raise RuntimeError(f"register failed: {reply}")
        self.worker_id = str(reply.get("worker_id") or self.worker_id)
        print(
            f"[worker] joined as {self.name} id={self.worker_id} kind={self.kind} "
            f"cores={self.offer.cores} ram_mb={self.offer.memory_mb} gpus={self.offer.gpus}"
        )

        hb = asyncio.create_task(self._heartbeat_loop())
        try:
            while True:
                msg = await self._recv()
                if msg is None:
                    break
                mtype = msg.get("type")
                if mtype == MessageType.TASK_ASSIGN.value:
                    tid = str(msg.get("task_id") or "")
                    self._running[tid] = asyncio.create_task(self._handle_task(msg))
                elif mtype == MessageType.TASK_CANCEL.value:
                    await self._force_cancel(str(msg.get("task_id") or ""), str(msg.get("job_id") or ""))
        finally:
            hb.cancel()
            for t in list(self._running.values()):
                t.cancel()
            kill_task()
            try:
                await hb
            except asyncio.CancelledError:
                pass
            if self._writer:
                try:
                    self._writer.close()
                    await self._writer.wait_closed()
                except Exception:
                    pass
            self._reader = None
            self._writer = None
            self._running.clear()

    async def _force_cancel(self, task_id: str, job_id: str) -> None:
        print(f"[worker] FORCE CANCEL task={task_id or '*'} job={job_id or '*'} — killing local work")
        if task_id:
            self._cancel_ids.add(task_id)
            kill_task(task_id)
            t = self._running.pop(task_id, None)
            if t:
                t.cancel()
        else:
            kill_task()
            for tid, t in list(self._running.items()):
                self._cancel_ids.add(tid)
                t.cancel()
            self._running.clear()

    async def _heartbeat_loop(self) -> None:
        while True:
            try:
                await self._send(
                    make(
                        MessageType.HEARTBEAT,
                        worker_id=self.worker_id,
                        paused=self.paused,
                        token=self.token,
                    )
                )
            except Exception:
                return
            await asyncio.sleep(2.0)

    async def _handle_task(self, msg: Dict[str, Any]) -> None:
        tid = str(msg.get("task_id") or "")
        try:
            if self.paused:
                return
            if tid in self._cancel_ids:
                self._cancel_ids.discard(tid)
                return
            if self.idle_only and cpu_busy_ratio() > 0.55:
                print("[worker] skipping task — CPU busy (idle-only)")
                return
            kernel = str(msg.get("kernel") or "")
            spec = dict(msg.get("spec") or {})
            if self.threads > 0:
                spec["threads"] = self.threads
            package_files = dict(msg.get("package_files") or {})
            print(f"[worker] task {tid} kernel={kernel}")
            try:
                result = await asyncio.to_thread(run_task, kernel, spec, package_files, tid)
                ok = True
                err = None
            except asyncio.CancelledError:
                print(f"[worker] task {tid} cancelled")
                return
            except Exception as exc:  # noqa: BLE001
                if "cancelled" in str(exc).lower():
                    print(f"[worker] task {tid} killed after submitter disconnect")
                    return
                result = {"error": str(exc)}
                ok = False
                err = str(exc)
                print(f"[worker] task failed: {exc}")
            if tid in self._cancel_ids:
                self._cancel_ids.discard(tid)
                return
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
            print(f"[worker] task {tid} done — still online, waiting for more work")
        finally:
            self._running.pop(tid, None)

    async def _send(self, msg: Dict[str, Any]) -> None:
        assert self._writer is not None
        async with self._send_lock:
            self._writer.write(encode(msg))
            await self._writer.drain()

    async def _recv(self) -> Optional[Dict[str, Any]]:
        assert self._reader is not None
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
    offer = ensure_consent(auto=args.auto_consent)
    account_username = ask_account_username(auto=args.auto_consent)
    agent = WorkerAgent(
        master=args.master,
        kind=args.kind,
        name=name,
        token=token,
        offer=offer,
        idle_only=args.idle_only,
        threads=args.threads,
        account_username=account_username,
    )
    try:
        asyncio.run(agent.run())
    except KeyboardInterrupt:
        kill_task()
        print("[worker] leave")


if __name__ == "__main__":
    main()
