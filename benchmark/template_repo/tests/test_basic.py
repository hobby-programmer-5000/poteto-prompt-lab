import time
from pathlib import Path

from ledgerqueue import Dispatcher, JobStore


def test_enqueue_and_complete(tmp_path: Path) -> None:
    store = JobStore(str(tmp_path / "jobs.db"))
    delivered = []

    job_id = store.enqueue({"event": "invoice.paid"}, "https://example.test/hook")
    dispatcher = Dispatcher(store, lambda job: delivered.append(job.id), worker_id="w1")

    assert dispatcher.process_one() is True
    assert delivered == [job_id]
    job = store.get_job(job_id)
    assert job is not None
    assert job.status == "completed"
    assert job.attempts == 1


def test_retry_then_succeed(tmp_path: Path) -> None:
    store = JobStore(str(tmp_path / "jobs.db"))
    calls = {"n": 0}

    def flaky(job) -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("temporary outage")

    job_id = store.enqueue({"event": "order.created"}, "https://example.test/hook", max_attempts=3)
    dispatcher = Dispatcher(store, flaky, worker_id="w1")

    assert dispatcher.process_one() is True
    job = store.get_job(job_id)
    assert job is not None
    assert job.status == "retrying"

    time.sleep(0.08)
    assert dispatcher.process_one() is True
    job = store.get_job(job_id)
    assert job is not None
    assert job.status == "completed"
    assert job.attempts == 2


def test_dead_letter_after_max_attempts(tmp_path: Path) -> None:
    store = JobStore(str(tmp_path / "jobs.db"))

    def always_fail(job) -> None:
        raise ValueError("bad payload")

    job_id = store.enqueue({"event": "bad"}, "https://example.test/hook", max_attempts=2)
    dispatcher = Dispatcher(store, always_fail, worker_id="w1")

    assert dispatcher.process_one() is True
    time.sleep(0.08)
    assert dispatcher.process_one() is True

    job = store.get_job(job_id)
    assert job is not None
    assert job.status == "dead_letter"
    assert job.attempts == 2
    assert "bad payload" in (job.last_error or "")


def test_empty_queue_returns_false(tmp_path: Path) -> None:
    store = JobStore(str(tmp_path / "jobs.db"))
    dispatcher = Dispatcher(store, lambda job: None, worker_id="w1")
    assert dispatcher.process_one() is False
