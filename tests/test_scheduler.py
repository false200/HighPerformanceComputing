from lattice.coordinator.scheduler import Job, Scheduler, WorkerInfo, new_task


def test_assign_and_reclaim():
    sch = Scheduler()
    sch.register(WorkerInfo(worker_id="w1", kind="campus", cores=4, name="Elison"))
    job = Job(job_id="j1", kernel="heat2d", policy="hybrid", chunks=2, deadline_sec=60)
    job.tasks = [new_task("j1", "heat2d", {"mode": "heat2d"}), new_task("j1", "heat2d", {"mode": "heat2d"})]
    sch.add_job(job)
    assigned = sch.assign_pending(timeout_sec=30)
    assert len(assigned) == 2
    requeued = sch.reclaim_worker("w1")
    assert len(requeued) == 2
    assert all(t.status == "waiting" for t in requeued)
