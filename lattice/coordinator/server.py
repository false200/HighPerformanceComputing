from __future__ import annotations

import argparse
import asyncio
import math
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lattice.coordinator.ai import AIAdvisor
from lattice.coordinator.auth import resolve_join_token, token_ok
from lattice.coordinator.burst import BurstController
from lattice.coordinator.cloudwatch_metrics import CloudWatchSink
from lattice.coordinator.consent_gate import ConsentGate
from lattice.coordinator.metrics import MetricsCollector, RunMetrics
from lattice.coordinator.packages import PackageStore
from lattice.coordinator.partition import partition_job
from lattice.coordinator.scheduler import Job, Scheduler, WorkerInfo, new_task
from lattice.coordinator.storage import ObjectStore
from lattice.coordinator.users import UserRegistry
from lattice.protocol.messages import MAX_MESSAGE_BYTES, MessageType, decode, encode, make


def load_config(path: Path) -> Dict[str, Any]:
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


class Coordinator:
    def __init__(self, cfg: Dict[str, Any]):
        self.cfg = cfg
        master = cfg.get("master") or {}
        sched_cfg = cfg.get("scheduling") or {}
        self.host = master.get("host") or "0.0.0.0"
        self.port = int(master.get("port") or 9100)
        self.advertise_host = master.get("advertise_host")
        # Keep generous — S3/Bedrock on job finish must not false-evict campus peers
        self.hb_timeout = float(sched_cfg.get("heartbeat_timeout_sec") or 45.0)
        self.max_running = int(sched_cfg.get("max_running_jobs") or 8)

        self.store = ObjectStore(cfg)
        self.packages = PackageStore(self.store)
        cw_cfg = cfg.get("cloudwatch") or {}
        self.cw = CloudWatchSink(
            enabled=bool(cw_cfg.get("enabled", True)),
            namespace=str(cw_cfg.get("namespace") or "Lattice"),
            region=str((cfg.get("aws") or {}).get("region") or "us-east-1"),
        )
        log_dir = Path((cfg.get("logging") or {}).get("dir") or "data/logs")
        self.metrics = MetricsCollector(log_dir, cloudwatch=self.cw)
        self.scheduler = Scheduler(
            peer_first=bool(sched_cfg.get("peer_first", True)),
            max_retries=int(sched_cfg.get("max_retries") or 3),
        )
        self.users = UserRegistry()
        self.burst = BurstController(cfg)
        self.ai = AIAdvisor(cfg)
        self.consent_gate = ConsentGate()
        self._job_metrics: Dict[str, RunMetrics] = {}
        self._writers: Dict[str, asyncio.StreamWriter] = {}
        self._server: Optional[asyncio.AbstractServer] = None
        self._token = resolve_join_token(cfg)

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._handle, self.host, self.port, limit=MAX_MESSAGE_BYTES)
        asyncio.create_task(self._loop())
        print(f"[coordinator] listening {self.host}:{self.port} storage={self.store.backend}")

    async def stop(self) -> None:
        if self._server:
            self._server.close()
            await self._server.wait_closed()

    async def _loop(self) -> None:
        while True:
            try:
                stale = self.scheduler.drop_stale_workers(
                    self.hb_timeout, keep_ids=set(self._writers.keys())
                )
                for wid in stale:
                    self._writers.pop(wid, None)
                    print(f"[coordinator] stale worker {wid} reclaimed")
                await self._dispatch_tasks()
                campus = len(self.scheduler.live_workers(self.hb_timeout, kind="campus"))
                waiting = len(self.scheduler.waiting_tasks())
                extra = list(self.metrics.host_stats())
                # S3 inventory every ~60s (daily AWS/S3 size metrics are too slow for demos)
                now = time.time()
                if self.store.backend == "s3" and now - getattr(self, "_s3_metric_ts", 0) >= 60:
                    self._s3_metric_ts = now
                    try:
                        import boto3

                        s3 = boto3.client("s3", region_name=self.store.s3_region)
                        token = None
                        count = 0
                        total = 0
                        while True:
                            kwargs = {"Bucket": self.store.s3_bucket, "Prefix": self.store.s3_prefix}
                            if token:
                                kwargs["ContinuationToken"] = token
                            resp = s3.list_objects_v2(**kwargs)
                            for obj in resp.get("Contents") or []:
                                count += 1
                                total += int(obj.get("Size") or 0)
                            if not resp.get("IsTruncated"):
                                break
                            token = resp.get("NextContinuationToken")
                        extra.extend(
                            [
                                ("S3ObjectCount", float(count), "Count"),
                                ("S3TotalBytes", float(total), "Bytes"),
                            ]
                        )
                    except Exception as exc:  # noqa: BLE001
                        print(f"[coordinator] s3 metrics skip: {exc}")
                self.metrics.snapshot(
                    workers=len(self.scheduler.live_workers(self.hb_timeout)),
                    waiting=waiting,
                    running=self.scheduler.assigned_count(),
                    reclaim_rate=self.scheduler.reclaim_rate(),
                    extra=extra,
                )
                # Burst for MPI waiting tasks or overflow
                mpi_waiting = any(t.kernel.startswith("mpi_") for t in self.scheduler.waiting_tasks())
                if mpi_waiting or self.burst.should_burst(campus, self.scheduler.reclaim_rate(), waiting):
                    host = self.advertise_host or "127.0.0.1"
                    self.burst.evaluate_and_launch(
                        campus_count=campus,
                        reclaim_rate=self.scheduler.reclaim_rate(),
                        waiting=waiting,
                        join_token=self._token,
                        master_host=host,
                        master_port=self.port,
                        for_mpi=mpi_waiting,
                    )
                cloud_busy = any(
                    w.load > 0 for w in self.scheduler.workers.values() if w.kind in ("cloud", "mpi")
                )
                self.burst.note_activity(cloud_busy)
                self.burst.retire_idle()
                dead_users = self.users.prune()
                for uid in dead_users:
                    await self._force_cancel_user(uid, "submitter timed out")
                # Orphan jobs: submitter already gone (closed window without bye)
                online = set(self.users.users.keys())
                for job in list(self.scheduler.jobs.values()):
                    if job.finished or not job.user_id:
                        continue
                    if str(job.user_id) not in online:
                        await self._force_cancel_user(str(job.user_id), "submitter offline")
            except Exception as exc:  # noqa: BLE001
                print(f"[coordinator] loop error: {exc}")
            await asyncio.sleep(1.0)

    def _eligibility_map(self) -> Dict[str, set]:
        out: Dict[str, set] = {}
        for job in self.scheduler.jobs.values():
            if job.request_id and not job.finished:
                out[job.request_id] = self.consent_gate.eligible_account_ids(job.request_id)
        return out

    async def _notify_task_cancels(self, notifies: List[tuple[str, str, str]]) -> None:
        """Tell workers to kill local CPU/GPU processes for cancelled shards."""
        for wid, tid, jid in notifies:
            writer = self._writers.get(wid)
            if not writer:
                continue
            try:
                writer.write(
                    encode(
                        make(
                            MessageType.TASK_CANCEL,
                            task_id=tid,
                            job_id=jid,
                            worker_id=wid,
                            ok=True,
                        )
                    )
                )
                await writer.drain()
            except Exception as exc:  # noqa: BLE001
                print(f"[coordinator] cancel notify {wid}/{tid} failed: {exc}")

    async def _force_cancel_user(self, uid: str, reason: str) -> List[str]:
        cancelled, notifies = self.scheduler.cancel_jobs_for_user(uid)
        if cancelled:
            print(f"[coordinator] force-cancel user={uid} reason={reason} jobs={cancelled}")
            await self._notify_task_cancels(notifies)
        return cancelled

    async def _dispatch_tasks(self) -> None:
        for task, worker in self.scheduler.assign_pending(
            self.hb_timeout, eligible_for_request=self._eligibility_map()
        ):
            writer = self._writers.get(worker.worker_id)
            if not writer:
                self.scheduler.reclaim_worker(worker.worker_id)
                continue
            pkg_files = {}
            job = self.scheduler.jobs.get(task.job_id)
            if job and job.package_id:
                pkg_files = self.packages.files_b64(job.package_id)
            msg = make(
                MessageType.TASK_ASSIGN,
                task_id=task.task_id,
                job_id=task.job_id,
                kernel=task.kernel,
                spec=task.spec,
                package_files=pkg_files,
            )
            try:
                writer.write(encode(msg))
                await writer.drain()
            except Exception:
                self.scheduler.reclaim_worker(worker.worker_id)

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername")
        worker_id: Optional[str] = None
        try:
            while True:
                line = await reader.readline()
                if not line:
                    break
                msg = decode(line)
                if not msg:
                    continue
                reply = await self._dispatch(msg, writer, peer)
                if reply is not None:
                    writer.write(encode(reply))
                    await writer.drain()
                if msg.get("type") == MessageType.REGISTER.value:
                    worker_id = str(msg.get("worker_id") or reply.get("worker_id"))
                    self._writers[worker_id] = writer
        except Exception as exc:  # noqa: BLE001
            print(f"[coordinator] conn error {peer}: {exc}")
        finally:
            if worker_id:
                self._writers.pop(worker_id, None)
                self.scheduler.remove_worker(worker_id)
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass

    async def _dispatch(self, msg: Dict[str, Any], writer: asyncio.StreamWriter, peer: Any) -> Optional[Dict[str, Any]]:
        mtype = msg.get("type")
        if mtype in (
            MessageType.REGISTER.value,
            MessageType.JOB_SUBMIT.value,
            MessageType.PACKAGE_PUT.value,
            MessageType.FORCE_BURST.value,
            MessageType.AI_ASSIST.value,
            MessageType.METRICS.value,
            MessageType.JOB_STATUS.value,
            MessageType.USER_HELLO.value,
        ):
            if not token_ok(self.cfg, msg):
                return make(MessageType.ERROR, error="auth denied", ok=False)

        if mtype == MessageType.REGISTER.value:
            wid = str(msg.get("worker_id") or uuid.uuid4().hex[:8])
            account_username = str(msg.get("account_username") or "").strip() or None
            account_user_id = None
            if account_username:
                account_user_id = self.consent_gate.db.bind_worker(account_username, wid)
                if not account_user_id:
                    account_user_id = self.consent_gate.resolve_username(account_username)
            info = WorkerInfo(
                worker_id=wid,
                kind=str(msg.get("kind") or "campus"),
                cores=int(msg.get("cores") or 1),
                memory_mb=int(msg.get("memory_mb") or 1024),
                peer=str(peer),
                name=str(msg.get("name") or wid),
                account_user_id=account_user_id,
                account_username=account_username,
            )
            self.scheduler.register(info)
            self._writers[wid] = writer
            print(
                f"[coordinator] worker {info.name} ({wid}) kind={info.kind}"
                + (f" account={account_username}" if account_username else "")
            )
            return make(MessageType.REGISTER_OK, ok=True, worker_id=wid)

        if mtype == MessageType.HEARTBEAT.value:
            wid = str(msg.get("worker_id") or "")
            self.scheduler.heartbeat(wid)
            if msg.get("paused") and wid in self.scheduler.workers:
                self.scheduler.workers[wid].paused = True
            elif wid in self.scheduler.workers:
                self.scheduler.workers[wid].paused = bool(msg.get("paused"))
            return make(MessageType.HEARTBEAT_OK, ok=True)

        if mtype == MessageType.PAUSE.value:
            wid = str(msg.get("worker_id") or "")
            if wid in self.scheduler.workers:
                self.scheduler.workers[wid].paused = True
            return make(MessageType.HEARTBEAT_OK, ok=True)

        if mtype == MessageType.RESUME.value:
            wid = str(msg.get("worker_id") or "")
            if wid in self.scheduler.workers:
                self.scheduler.workers[wid].paused = False
            return make(MessageType.HEARTBEAT_OK, ok=True)

        if mtype == MessageType.LEAVE.value:
            wid = str(msg.get("worker_id") or "")
            requeued = self.scheduler.remove_worker(wid)
            self._writers.pop(wid, None)
            for t in requeued:
                jm = self._job_metrics.get(t.job_id)
                if jm:
                    jm.reclaim_events += 1
            if requeued:
                ctx = {
                    "worker_id": wid,
                    "requeued": len(requeued),
                    "reclaim_rate": self.scheduler.reclaim_rate(),
                }
                insight = self.ai.explain_reclaim(ctx)
                for t in requeued:
                    job = self.scheduler.jobs.get(t.job_id)
                    if job:
                        job.insight = insight
            return make(MessageType.LEAVE_OK, ok=True, requeued=len(requeued))

        if mtype == MessageType.USER_HELLO.value:
            uid = str(msg.get("user_id") or uuid.uuid4().hex[:8])
            u = self.users.hello(uid, name=str(msg.get("name") or uid), peer=str(peer))
            return make(MessageType.USER_HELLO_OK, ok=True, user_id=u.user_id)

        if mtype == MessageType.USER_BYE.value:
            uid = str(msg.get("user_id") or "")
            cancelled = await self._force_cancel_user(uid, "submitter disconnected")
            self.users.bye(uid)
            return make(MessageType.USER_HELLO_OK, ok=True, cancelled=cancelled)

        if mtype == MessageType.JOB_CANCEL.value:
            uid = str(msg.get("user_id") or "")
            jid = str(msg.get("job_id") or "")
            if jid and jid in self.scheduler.jobs:
                job = self.scheduler.jobs[jid]
                _, notes = self.scheduler._cancel_job(job, time.time(), "client cancel")
                await self._notify_task_cancels(notes)
                return make(MessageType.JOB_CANCEL, ok=True, cancelled=[jid])
            cancelled = await self._force_cancel_user(uid, "client cancel")
            return make(MessageType.JOB_CANCEL, ok=True, cancelled=cancelled)

        if mtype == MessageType.PACKAGE_PUT.value:
            files = msg.get("files") or {}
            meta = msg.get("meta") or {}
            pkg = self.packages.put(files, meta)
            return make(MessageType.PACKAGE_OK, ok=True, package_id=pkg.package_id, uri=pkg.uri)

        if mtype == MessageType.JOB_SUBMIT.value:
            return await self._submit(msg)

        if mtype == MessageType.TASK_RESULT.value:
            return self._task_result(msg)

        if mtype == MessageType.JOB_STATUS.value:
            uid = str(msg.get("user_id") or "")
            if uid:
                self.users.touch(uid, status="watching")
            return self._job_status(msg)

        if mtype == MessageType.METRICS.value:
            return self._metrics_msg()

        if mtype == MessageType.AI_ASSIST.value:
            prompt = str(msg.get("prompt") or "")
            ctx = self._ai_context()
            out = self.ai.assist_submit(prompt, ctx)
            return make(MessageType.AI_ASSIST_OK, ok=True, **out)

        if mtype == MessageType.FORCE_BURST.value:
            self.burst.force = bool(msg.get("enabled", True))
            return make(MessageType.JOB_SUBMIT_OK, ok=True, force_burst=self.burst.force)

        return make(MessageType.ERROR, error=f"unknown type {mtype}", ok=False)

    def _ai_context(self) -> Dict[str, Any]:
        campus = self.scheduler.live_workers(self.hb_timeout, kind="campus")
        cloud = self.scheduler.live_workers(self.hb_timeout, kind="cloud")
        mpi = self.scheduler.live_workers(self.hb_timeout, kind="mpi")
        return {
            "campus_workers": len(campus),
            "cloud_workers": len(cloud),
            "mpi_workers": len(mpi),
            "waiting": len(self.scheduler.waiting_tasks()),
            "reclaim_rate": self.scheduler.reclaim_rate(),
            "suggested_chunks": 8,
            "suggested_policy": "hybrid" if campus else "cloud_only",
        }

    async def _submit(self, msg: Dict[str, Any]) -> Dict[str, Any]:
        live = self.scheduler.live_workers(self.hb_timeout)
        kernel = str(msg.get("kernel") or "heat2d")
        if kernel.startswith("mpi_"):
            # MPI may burst; allow submit with zero workers (burst will launch)
            pass
        elif not live:
            return make(MessageType.ERROR, ok=False, error="no workers connected")

        running_jobs = sum(1 for j in self.scheduler.jobs.values() if not j.finished)
        if running_jobs >= self.max_running:
            return make(MessageType.ERROR, ok=False, error="too many running jobs")

        chunks = int(msg.get("chunks") or 8)
        policy = str(msg.get("policy") or "hybrid")
        deadline = float(msg.get("deadline_sec") or (self.cfg.get("scheduling") or {}).get("default_deadline_sec") or 300)
        package_id = msg.get("package_id")
        params = dict(msg.get("params") or {})
        user_id = msg.get("user_id")
        request_id = str(msg.get("request_id") or "").strip() or None

        if request_id:
            req = self.consent_gate.db.get_request(request_id)
            if not req:
                return make(MessageType.ERROR, ok=False, error="resource request not found")
            if req["status"] != "open":
                return make(MessageType.ERROR, ok=False, error="resource request is not open")
            donors = self.consent_gate.eligible_account_ids(request_id)
            if not donors:
                return make(
                    MessageType.ERROR,
                    ok=False,
                    error="no donor consents yet — wait for pool consent before submit",
                )
            # Prefer request's declared kernel/chunks/policy when present
            kernel = str(req.get("kernel") or kernel)
            chunks = int(req.get("chunks") or chunks)
            policy = str(req.get("policy") or policy)

        specs = partition_job(kernel, self.cfg, chunks, params)
        if kernel == "userjob" and package_id:
            specs = self._shard_userjob(package_id, chunks, params)

        job_id = uuid.uuid4().hex[:10]
        tasks = [new_task(job_id, kernel, spec) for spec in specs]
        job = Job(
            job_id=job_id,
            kernel=kernel,
            policy=policy,
            chunks=len(tasks),
            deadline_sec=deadline,
            package_id=package_id,
            params=params,
            user_id=user_id,
            request_id=request_id,
            tasks=tasks,
        )
        self.scheduler.add_job(job)
        self._job_metrics[job_id] = RunMetrics(
            job_id=job_id, kernel=kernel, chunks=len(tasks), policy=policy
        )
        if user_id:
            self.users.touch(str(user_id), status="submitting")
        if request_id:
            self.consent_gate.db.mark_fulfilled(request_id, job_id)
        print(
            f"[coordinator] job {job_id} kernel={kernel} tasks={len(tasks)} policy={policy}"
            + (f" request={request_id}" if request_id else "")
        )
        await self._dispatch_tasks()
        return make(MessageType.JOB_SUBMIT_OK, ok=True, job_id=job_id, tasks=len(tasks))

    def _shard_userjob(self, package_id: str, chunks: int, params: Dict[str, Any]) -> List[Dict[str, Any]]:
        pkg = self.packages.get(str(package_id))
        if not pkg:
            raise ValueError("package not found")
        csv_name = next((n for n in pkg.files if n.lower().endswith(".csv")), None)
        if not csv_name:
            raise ValueError("package missing CSV")
        text = pkg.files[csv_name].decode("utf-8", errors="replace").splitlines()
        if not text:
            raise ValueError("empty CSV")
        header = text[0]
        rows = text[1:]
        n = max(1, int(chunks))
        each = max(1, math.ceil(len(rows) / n))
        specs = []
        for i in range(n):
            start = i * each
            if start >= len(rows):
                break
            part = rows[start : start + each]
            specs.append(
                {
                    "mode": "userjob",
                    "header": header,
                    "rows": part,
                    "params": dict(params),
                    "shard_index": i,
                    "shard_count": n,
                }
            )
        return specs

    def _task_result(self, msg: Dict[str, Any]) -> Dict[str, Any]:
        tid = str(msg.get("task_id") or "")
        result = dict(msg.get("result") or {})
        task = self.scheduler.tasks.get(tid)
        if task and task.status == "failed":
            # Submitter already cancelled — ignore late worker results
            return make(MessageType.TASK_ACK, ok=True, ignored=True)
        if msg.get("ok") is False or result.get("error"):
            if task and task.status == "assigned":
                task.status = "waiting"
                task.worker_id = None
                task.retries += 1
                if task.retries <= self.scheduler.max_retries:
                    return make(MessageType.TASK_ACK, ok=True, requeued=True)
                task.status = "failed"
            return make(MessageType.TASK_ACK, ok=False, error=result.get("error") or msg.get("error"))
        job = self.scheduler.complete_task(tid, result)
        if job and job.finished:
            # Ack first path continues via background finalize so campus HBs stay live
            asyncio.create_task(self._finalize_job(job))
        return make(MessageType.TASK_ACK, ok=True)

    async def _finalize_job(self, job: Job) -> None:
        try:
            merged = self._merge_results(job)

            def _store_and_summarize() -> tuple[str, str]:
                uri = self.store.put_result(job.job_id, merged)
                summary = self.ai.summarize_job(
                    {
                        "job_id": job.job_id,
                        "kernel": job.kernel,
                        "tasks": job.total,
                        "duration_sec": time.time() - job.created_at,
                        "result_keys": list(merged.keys())[:12],
                    }
                )
                return uri, summary

            uri, summary = await asyncio.to_thread(_store_and_summarize)
            job.insight = summary
            merged["insight"] = summary
            merged["result_uri"] = uri
            # Rewrite with insight once available (best-effort)
            try:
                await asyncio.to_thread(self.store.put_result, job.job_id, merged)
            except Exception:
                pass
            jm = self._job_metrics.get(job.job_id)
            if jm:
                self.metrics.finish_job(jm)
            if job.user_id:
                self.users.touch(str(job.user_id), status="done")
            print(f"[coordinator] job {job.job_id} finished → {uri}")
        except Exception as exc:  # noqa: BLE001
            print(f"[coordinator] finalize job {job.job_id} failed: {exc}")

    def _merge_results(self, job: Job) -> Dict[str, Any]:
        results = [t.result for t in job.tasks if t.result]
        if job.kernel == "userjob":
            weights = None
            bias = 0.0
            n = 0
            checksum = 0.0
            for r in results:
                w = r.get("weights")
                if w is None:
                    continue
                if weights is None:
                    weights = [0.0] * len(w)
                for i, v in enumerate(w):
                    weights[i] += float(v) * int(r.get("n_samples") or 1)
                bias += float(r.get("bias") or 0.0) * int(r.get("n_samples") or 1)
                n += int(r.get("n_samples") or 1)
                checksum += float(r.get("checksum") or 0.0)
            if weights and n:
                weights = [v / n for v in weights]
                bias /= n
            return {
                "kernel": "userjob",
                "weights": weights,
                "bias": bias,
                "n_samples": n,
                "checksum": checksum,
                "shards": len(results),
            }
        checksum = sum(float(r.get("checksum") or 0.0) for r in results)
        return {"kernel": job.kernel, "checksum": checksum, "shards": len(results), "parts": results}

    def _job_status(self, msg: Dict[str, Any]) -> Dict[str, Any]:
        jid = msg.get("job_id")
        job = self.scheduler.jobs.get(str(jid)) if jid else None
        if not job:
            # latest
            if not self.scheduler.jobs:
                return make(MessageType.JOB_STATUS, ok=True, finished=False, done=0, total=0)
            job = max(self.scheduler.jobs.values(), key=lambda j: j.created_at)
        merged = None
        if job.finished:
            merged = self._merge_results(job)
        return make(
            MessageType.JOB_STATUS,
            ok=True,
            job_id=job.job_id,
            kernel=job.kernel,
            done=job.done,
            total=job.total,
            finished=job.finished,
            insight=job.insight,
            result=merged,
        )

    def _metrics_msg(self) -> Dict[str, Any]:
        workers = []
        for w in self.scheduler.workers.values():
            workers.append(
                {
                    "id": w.worker_id,
                    "name": w.name,
                    "kind": w.kind,
                    "cores": w.cores,
                    "load": w.load,
                    "paused": w.paused,
                }
            )
        jobs = []
        pending = []
        assigned = []
        for t in self.scheduler.tasks.values():
            item = {"task_id": t.task_id, "job_id": t.job_id, "kernel": t.kernel, "status": t.status}
            if t.status == "waiting":
                pending.append(item)
            elif t.status == "assigned":
                assigned.append(item)
        for j in self.scheduler.jobs.values():
            jobs.append(
                {
                    "job_id": j.job_id,
                    "kernel": j.kernel,
                    "done": j.done,
                    "total": j.total,
                    "finished": j.finished,
                    "finished_at": j.finished_at,
                    "insight": j.insight,
                }
            )
        topology = {
            "gateway": {
                "id": "gateway",
                "role": "master",
                "host": self.advertise_host or self.host,
                "port": self.port,
                "worker_count": len(workers),
                "campus_count": sum(1 for w in workers if w["kind"] == "campus"),
                "cloud_count": sum(1 for w in workers if w["kind"] in ("cloud", "mpi")),
                "pending_tasks": len(pending),
                "assigned_tasks": len(assigned),
                "storage": self.store.backend,
                "burst_mode": "aws",
                "ai": self.ai.enabled,
            },
            "workers": workers,
            "users": self.users.list(),
            "jobs": jobs,
            "queue": {"pending": pending, "assigned": assigned},
            "links": [{"from": "gateway", "to": w["id"]} for w in workers],
        }
        return make(
            MessageType.METRICS,
            ok=True,
            topology=topology,
            workers=workers,
            burst={"force": self.burst.force, "active_vms": self.burst.active_count()},
        )


async def _amain(cfg_path: Path) -> None:
    cfg = load_config(cfg_path)
    # Allow env overrides for AWS deploy
    if os.environ.get("LATTICE_S3_BUCKET"):
        cfg.setdefault("storage", {})["backend"] = "s3"
        cfg["storage"]["s3_bucket"] = os.environ["LATTICE_S3_BUCKET"]
    if os.environ.get("LATTICE_ADVERTISE_HOST"):
        cfg.setdefault("master", {})["advertise_host"] = os.environ["LATTICE_ADVERTISE_HOST"]
    coord = Coordinator(cfg)
    await coord.start()
    try:
        while True:
            await asyncio.sleep(3600)
    except asyncio.CancelledError:
        await coord.stop()


def main() -> None:
    p = argparse.ArgumentParser(description="Lattice coordinator")
    p.add_argument("--config", default=str(ROOT / "config" / "default.yaml"))
    args = p.parse_args()
    try:
        asyncio.run(_amain(Path(args.config)))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
