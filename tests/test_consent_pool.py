"""Consent-pool accounts, submit gate, and scheduler eligibility."""
from __future__ import annotations

import pytest

from lattice.accounts_db import AccountsDB
from lattice.coordinator.consent_gate import ConsentGate
from lattice.coordinator.scheduler import Job, Scheduler, WorkerInfo, new_task


@pytest.fixture
def db(tmp_path):
    return AccountsDB(tmp_path / "lattice_web.db")


def test_signup_login_hash(db: AccountsDB):
    user = db.create_user("alice", "secret1", role="both")
    assert user["username"] == "alice"
    assert db.authenticate("alice", "wrong") is None
    ok = db.authenticate("ALICE", "secret1")
    assert ok is not None
    assert ok["id"] == user["id"]
    with pytest.raises(ValueError, match="taken"):
        db.create_user("alice", "other")


def test_submit_blocked_without_consent(db: AccountsDB):
    req_u = db.create_user("req1", "pass1", role="requester")
    row = db.create_request(req_u["id"], "Need cores", "Exam heat2d")
    assert row["consent_count"] == 0
    assert row["status"] == "open"
    # Mimic console gate
    assert int(row.get("consent_count") or 0) < 1


def test_submit_allowed_with_consent(db: AccountsDB):
    req_u = db.create_user("req2", "pass1", role="requester")
    donor = db.create_user("donor1", "pass1", role="donor")
    row = db.create_request(req_u["id"], "Need cores", "Exam heat2d", chunks=4)
    with pytest.raises(ValueError, match="own request"):
        db.add_consent(row["id"], req_u["id"], cores=2)
    consent = db.add_consent(row["id"], donor["id"], cores=2, memory_mb=4096)
    assert consent["status"] == "accepted"
    refreshed = db.get_request(row["id"])
    assert refreshed["consent_count"] == 1
    assert ConsentGate(db.path).eligible_account_ids(row["id"]) == {donor["id"]}
    uid = db.bind_worker("donor1", "w-donor")
    assert uid == donor["id"]
    consents = db.list_consents(row["id"])
    assert consents[0]["worker_id"] == "w-donor"


def test_pick_worker_hard_gate_by_consent(db: AccountsDB):
    req_u = db.create_user("req3", "pass1")
    donor = db.create_user("donor2", "pass1")
    other = db.create_user("other", "pass1")
    row = db.create_request(req_u["id"], "Gated", "only consenting donors")
    db.add_consent(row["id"], donor["id"], cores=4)

    sch = Scheduler()
    sch.register(
        WorkerInfo(
            worker_id="w-open",
            kind="campus",
            cores=8,
            name="open",
            account_user_id=other["id"],
            account_username="other",
        )
    )
    sch.register(
        WorkerInfo(
            worker_id="w-donor",
            kind="campus",
            cores=4,
            name="donor",
            account_user_id=donor["id"],
            account_username="donor2",
        )
    )
    sch.register(WorkerInfo(worker_id="w-anon", kind="campus", cores=16, name="anon"))

    job = Job(
        job_id="j1",
        kernel="heat2d",
        policy="campus_only",
        chunks=1,
        deadline_sec=60,
        request_id=row["id"],
    )
    job.tasks = [new_task("j1", "heat2d", {"mode": "heat2d"})]
    sch.add_job(job)

    # No eligibility map → hard fail (nobody)
    assert sch.assign_pending(timeout_sec=30) == []
    assert job.tasks[0].status == "waiting"

    elig = {row["id"]: ConsentGate(db.path).eligible_account_ids(row["id"])}
    assigned = sch.assign_pending(timeout_sec=30, eligible_for_request=elig)
    assert len(assigned) == 1
    assert assigned[0][1].worker_id == "w-donor"


def test_ungated_job_still_schedules_any_worker(db: AccountsDB):
    sch = Scheduler()
    sch.register(WorkerInfo(worker_id="w1", kind="campus", cores=2, name="any"))
    job = Job(job_id="j2", kernel="heat2d", policy="hybrid", chunks=1, deadline_sec=60)
    job.tasks = [new_task("j2", "heat2d", {"mode": "heat2d"})]
    sch.add_job(job)
    assigned = sch.assign_pending(timeout_sec=30)
    assert len(assigned) == 1


def test_analytics_counts(db: AccountsDB):
    a = db.create_user("ana", "pass1")
    b = db.create_user("bob", "pass1")
    r = db.create_request(a["id"], "T", "D")
    db.add_consent(r["id"], b["id"], cores=3, memory_mb=2048)
    stats = db.analytics()
    assert stats["users"] == 2
    assert stats["requests_open"] == 1
    assert stats["consents_accepted"] == 1
    assert stats["offered_cores"] == 3
    assert stats["offered_memory_mb"] == 2048
