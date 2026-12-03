from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class WorkerInfo:
    worker_id: str
    kind: str  # campus | cloud | mpi
    cores: int = 1
    memory_mb: int = 1024
    load: int = 0
    paused: bool = False
    last_heartbeat: float = field(default_factory=time.time)
    peer: str = ""
    name: str = ""
    account_user_id: Optional[str] = None
    account_username: Optional[str] = None


@dataclass
class Task:
    task_id: str
    job_id: str
    kernel: str
    spec: Dict[str, Any]
    status: str = "waiting"  # waiting | assigned | done | failed
    worker_id: Optional[str] = None
    result: Optional[Dict[str, Any]] = None
    retries: int = 0
    assigned_at: Optional[float] = None


@dataclass
class Job:
    job_id: str
    kernel: str
    policy: str
    chunks: int
    deadline_sec: float
    package_id: Optional[str] = None
    params: Dict[str, Any] = field(default_factory=dict)
    user_id: Optional[str] = None
    request_id: Optional[str] = None
    created_at: float = field(default_factory=time.time)
    finished_at: Optional[float] = None
    tasks: List[Task] = field(default_factory=list)
    insight: Optional[str] = None

    @property
    def done(self) -> int:
        return sum(1 for t in self.tasks if t.status == "done")

    @property
    def total(self) -> int:
        return len(self.tasks)

    @property
    def finished(self) -> bool:
        return self.finished_at is not None or (self.total > 0 and self.done == self.total)


class Scheduler:
    def __init__(self, peer_first: bool = True, max_retries: int = 3):
        self.peer_first = peer_first
        self.max_retries = max_retries
        self.workers: Dict[str, WorkerInfo] = {}
        self.jobs: Dict[str, Job] = {}
        self.tasks: Dict[str, Task] = {}
        self._reclaim_ts: List[float] = []

    def register(self, worker: WorkerInfo) -> None:
        self.workers[worker.worker_id] = worker

    def heartbeat(self, worker_id: str) -> None:
        w = self.workers.get(worker_id)
        if w:
            w.last_heartbeat = time.time()

    def remove_worker(self, worker_id: str) -> List[Task]:
        w = self.workers.pop(worker_id, None)
        if not w:
            return []
        return self.reclaim_worker(worker_id)

    def reclaim_worker(self, worker_id: str) -> List[Task]:
        requeued: List[Task] = []
        for task in self.tasks.values():
            if task.worker_id == worker_id and task.status == "assigned":
                task.status = "waiting"
                task.worker_id = None
                task.assigned_at = None
                task.retries += 1
                requeued.append(task)
        if worker_id in self.workers:
            self.workers[worker_id].load = 0
        self._reclaim_ts.append(time.time())
        return requeued

    def cancel_jobs_for_user(self, user_id: str) -> tuple[List[str], List[tuple[str, str, str]]]:
        """Stop unfinished jobs when the submitter disconnects.

        Returns (cancelled_job_ids, [(worker_id, task_id, job_id), ...]) so the
        engine can force-kill work still running on peers.
        """
        if not user_id:
            return [], []
        cancelled: List[str] = []
        notifies: List[tuple[str, str, str]] = []
        now = time.time()
        for job in list(self.jobs.values()):
            if str(job.user_id or "") != str(user_id):
                continue
            if job.finished:
                continue
            jid, notes = self._cancel_job(job, now, "submitter disconnected")
            cancelled.append(jid)
            notifies.extend(notes)
        return cancelled, notifies

    def cancel_all_unfinished(self, reason: str = "cancelled") -> tuple[List[str], List[tuple[str, str, str]]]:
        now = time.time()
        out: List[str] = []
        notifies: List[tuple[str, str, str]] = []
        for job in list(self.jobs.values()):
            if job.finished:
                continue
            jid, notes = self._cancel_job(job, now, reason)
            out.append(jid)
            notifies.extend(notes)
        return out, notifies

    def _cancel_job(self, job: Job, now: float, reason: str) -> tuple[str, List[tuple[str, str, str]]]:
        notifies: List[tuple[str, str, str]] = []
        for task in job.tasks:
            if task.status in ("waiting", "assigned"):
                wid = task.worker_id
                if wid and task.status == "assigned":
                    notifies.append((wid, task.task_id, job.job_id))
                task.status = "failed"
                task.worker_id = None
                task.assigned_at = None
                if wid and wid in self.workers:
                    self.workers[wid].load = max(0, self.workers[wid].load - 1)
        for w in self.workers.values():
            assigned_here = sum(
                1
                for t in self.tasks.values()
                if t.worker_id == w.worker_id and t.status == "assigned"
            )
            w.load = assigned_here
        job.finished_at = now
        job.insight = f"{(job.insight or '').strip()} | cancelled: {reason}".strip(" |")
        return job.job_id, notifies

    def reclaim_rate(self, window_sec: float = 60.0) -> float:
        now = time.time()
        self._reclaim_ts = [t for t in self._reclaim_ts if now - t <= window_sec]
        return float(len(self._reclaim_ts)) / window_sec

    def add_job(self, job: Job) -> None:
        self.jobs[job.job_id] = job
        for t in job.tasks:
            self.tasks[t.task_id] = t

    def waiting_tasks(self) -> List[Task]:
        return [t for t in self.tasks.values() if t.status == "waiting"]

    def assigned_count(self) -> int:
        return sum(1 for t in self.tasks.values() if t.status == "assigned")

    def live_workers(self, timeout_sec: float, kind: Optional[str] = None) -> List[WorkerInfo]:
        now = time.time()
        out = []
        for w in self.workers.values():
            if now - w.last_heartbeat > timeout_sec:
                continue
            if w.paused:
                continue
            if kind and w.kind != kind:
                continue
            out.append(w)
        return out

    def pick_worker(
        self,
        task: Task,
        timeout_sec: float,
        eligible_account_ids: Optional[set] = None,
    ) -> Optional[WorkerInfo]:
        kernel = task.kernel
        if kernel.startswith("mpi_"):
            candidates = self.live_workers(timeout_sec, kind="mpi")
            if not candidates:
                candidates = self.live_workers(timeout_sec, kind="cloud")
        else:
            campus = self.live_workers(timeout_sec, kind="campus")
            cloud = self.live_workers(timeout_sec, kind="cloud")
            if self.peer_first:
                candidates = campus + cloud
            else:
                candidates = cloud + campus
            policy = self.jobs.get(task.job_id)
            if policy and policy.policy == "campus_only":
                candidates = campus
            elif policy and policy.policy == "cloud_only":
                candidates = cloud + self.live_workers(timeout_sec, kind="mpi")
        job = self.jobs.get(task.job_id)
        # Consent-bound jobs: only workers linked to donors who accepted the request.
        # Hard gate — missing eligibility set means nobody is eligible.
        if job and job.request_id:
            if not eligible_account_ids:
                return None
            candidates = [
                w
                for w in candidates
                if w.account_user_id and w.account_user_id in eligible_account_ids
            ]
        if not candidates:
            return None
        candidates.sort(key=lambda w: (w.load, -w.cores))
        return candidates[0]

    def assign_pending(
        self,
        timeout_sec: float,
        eligible_for_request: Optional[Dict[str, set]] = None,
    ) -> List[tuple[Task, WorkerInfo]]:
        assigned: List[tuple[Task, WorkerInfo]] = []
        for task in list(self.waiting_tasks()):
            if task.retries > self.max_retries:
                task.status = "failed"
                continue
            job = self.jobs.get(task.job_id)
            elig = None
            if job and job.request_id:
                elig = set()
                if eligible_for_request is not None:
                    elig = eligible_for_request.get(job.request_id, set())
            w = self.pick_worker(task, timeout_sec, eligible_account_ids=elig)
            if not w:
                continue
            task.status = "assigned"
            task.worker_id = w.worker_id
            task.assigned_at = time.time()
            w.load += 1
            assigned.append((task, w))
        return assigned

    def complete_task(self, task_id: str, result: Dict[str, Any]) -> Optional[Job]:
        task = self.tasks.get(task_id)
        if not task:
            return None
        task.status = "done"
        task.result = result
        if task.worker_id and task.worker_id in self.workers:
            self.workers[task.worker_id].load = max(0, self.workers[task.worker_id].load - 1)
        job = self.jobs.get(task.job_id)
        if job and job.done == job.total:
            job.finished_at = time.time()
        return job

    def drop_stale_workers(
        self, timeout_sec: float, keep_ids: Optional[set] = None
    ) -> List[str]:
        """Remove workers with stale heartbeats.

        Workers that still have a live TCP writer (`keep_ids`) are kept — the
        event loop may have been busy and simply not processed their HBs yet.
        """
        now = time.time()
        keep_ids = keep_ids or set()
        stale = [
            wid
            for wid, w in self.workers.items()
            if now - w.last_heartbeat > timeout_sec and wid not in keep_ids
        ]
        for wid in stale:
            self.remove_worker(wid)
        return stale


def new_task(job_id: str, kernel: str, spec: Dict[str, Any]) -> Task:
    return Task(task_id=uuid.uuid4().hex[:10], job_id=job_id, kernel=kernel, spec=spec)
