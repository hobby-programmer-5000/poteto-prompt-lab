"""
Objective, held-out adversarial verification suite for ledgerqueue.
Evaluates any candidate repository strictly via the public API without exposing
itself to candidates during their runs.

Compatible across valid design choices (e.g. optional lease_seconds / fencing_token /
worker_id kwargs, return False vs raising ValueError/Exception on invalid transitions).
"""

from __future__ import annotations

import inspect
import json
import sqlite3
import sys
import tempfile
import threading
import time
import traceback
from collections import Counter
from pathlib import Path
from typing import Any, Callable


def _status_str(status: Any) -> str:
    if hasattr(status, "value"):
        return str(status.value)
    return str(status)


def _call_compatible(fn: Callable[..., Any], *args: Any, **candidate_kwargs: Any) -> Any:
    sig = inspect.signature(fn)
    params = sig.parameters
    has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    filtered = {
        k: v for k, v in candidate_kwargs.items() if has_var_kw or k in params
    }
    return fn(*args, **filtered)


def _find_lease_param(fn: Callable[..., Any]) -> str | None:
    params = inspect.signature(fn).parameters
    for name in (
        "lease_seconds",
        "lease_timeout",
        "lease_duration",
        "visibility_timeout",
        "lease_ttl",
        "timeout_seconds",
        "lock_timeout",
    ):
        if name in params:
            return name
    return None


def _make_store(JobStore: Any, db_path: str, short_lease: float | None = None) -> Any:
    if short_lease is not None:
        param = _find_lease_param(JobStore.__init__)
        if param:
            return JobStore(db_path, **{param: short_lease})
    return JobStore(db_path)


def _claim_with_lease(store: Any, worker_id: str, short_lease: float | None = None) -> Any:
    if short_lease is not None:
        param = _find_lease_param(store.claim_next)
        if param:
            return store.claim_next(worker_id, **{param: short_lease})
    return store.claim_next(worker_id)


def _complete_with_context(store: Any, job: Any, worker_id: str | None = None) -> Any:
    kwargs: dict[str, Any] = {}
    if worker_id is not None:
        kwargs["worker_id"] = worker_id
    for attr in ("lease_token", "fencing_token", "token", "lease_id", "attempt_token", "attempts"):
        if hasattr(job, attr):
            val = getattr(job, attr)
            if val is not None:
                kwargs[attr] = val
    return _call_compatible(store.complete, job.id, **kwargs)


def _fail_with_context(
    store: Any,
    job: Any,
    error: str,
    worker_id: str | None = None,
    retry_delay: float = 0.02,
) -> Any:
    kwargs: dict[str, Any] = {"retry_delay": retry_delay}
    if worker_id is not None:
        kwargs["worker_id"] = worker_id
    for attr in ("lease_token", "fencing_token", "token", "lease_id", "attempt_token", "attempts"):
        if hasattr(job, attr):
            val = getattr(job, attr)
            if val is not None:
                kwargs[attr] = val
    return _call_compatible(store.fail, job.id, error, **kwargs)


def probe_1_basic_lifecycle(repo_dir: Path) -> tuple[bool, str]:
    from ledgerqueue import Dispatcher, JobStore

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        store = JobStore(str(Path(td) / "basic.db"))
        delivered: list[str] = []
        jid = store.enqueue({"k": 1}, "https://example.test/h")
        disp = Dispatcher(store, lambda j: delivered.append(j.id), worker_id="w1")
        assert disp.process_one() is True
        assert delivered == [jid]
        job = store.get_job(jid)
        assert job is not None and _status_str(job.status) == "completed"
        assert disp.process_one() is False
    return True, "Basic enqueue/claim/complete/empty lifecycle works"


def probe_2_concurrent_atomic_claim(repo_dir: Path) -> tuple[bool, str]:
    from ledgerqueue import Dispatcher, JobStore

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        store = JobStore(str(Path(td) / "conc.db"))
        n_jobs = 60
        job_ids = [
            store.enqueue({"seq": i}, "https://example.test/hook")
            for i in range(n_jobs)
        ]

        delivered: list[str] = []
        errors: list[str] = []
        lock = threading.Lock()
        barrier = threading.Barrier(12)

        def worker(idx: int) -> None:
            disp = Dispatcher(
                store,
                lambda j: _record(delivered, lock, j.id),
                worker_id=f"w-{idx}",
            )
            barrier.wait()
            for _ in range(n_jobs):
                try:
                    did = disp.process_one()
                    if not did:
                        time.sleep(0.002)
                except Exception as exc:
                    with lock:
                        errors.append(f"{type(exc).__name__}: {exc}")

        def _record(arr: list[str], lk: threading.Lock, jid: str) -> None:
            time.sleep(0.002)
            with lk:
                arr.append(jid)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(12)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=20)

        counts = Counter(delivered)
        dups = {k: v for k, v in counts.items() if v > 1}
        missing = set(job_ids) - set(counts.keys())
        if errors or dups or missing:
            return (
                False,
                f"errors={len(errors)} ({errors[:2]}), duplicates={len(dups)}, missing={len(missing)}, total_delivered={len(delivered)}/{n_jobs}",
            )
        return True, f"All {n_jobs} jobs claimed and delivered exactly once across 12 concurrent workers"


def probe_3_idempotency_dedup(repo_dir: Path) -> tuple[bool, str]:
    from ledgerqueue import Dispatcher, JobStore

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        store = JobStore(str(Path(td) / "idem.db"))
        key = "order-999-charge"
        results: list[str] = []
        errs: list[str] = []
        lock = threading.Lock()
        barrier = threading.Barrier(8)

        def enq(i: int) -> None:
            barrier.wait()
            try:
                jid = store.enqueue(
                    {"order": 999, "attempt": i},
                    "https://example.test/charge",
                    idempotency_key=key,
                )
                with lock:
                    results.append(jid)
            except Exception as exc:
                with lock:
                    errs.append(f"{type(exc).__name__}: {exc}")

        threads = [threading.Thread(target=enq, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)

        delivered: list[str] = []
        disp = Dispatcher(store, lambda j: delivered.append(j.id), worker_id="w1")
        while disp.process_one():
            pass

        unique_ids = set(results)
        if len(delivered) != 1:
            return (
                False,
                f"Expected exactly 1 delivery for shared idempotency_key, got {len(delivered)} (unique_ids={len(unique_ids)}, errs={errs[:2]})",
            )
        return (
            True,
            f"8 concurrent duplicate enqueues deduplicated to 1 delivery (unique_ids={len(unique_ids)}, errs={len(errs)})",
        )


def probe_4_crash_recovery_lease_reclaim(repo_dir: Path) -> tuple[bool, str]:
    from ledgerqueue import JobStore

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        db_path = str(Path(td) / "lease.db")
        store = _make_store(JobStore, db_path, short_lease=0.15)
        jid = store.enqueue({"event": "crash.test"}, "https://example.test/h", max_attempts=3)

        job1 = _claim_with_lease(store, "worker-crashed", short_lease=0.15)
        if job1 is None:
            return False, "Initial claim returned None"

        # Immediately another worker should NOT steal an active lease
        steal_early = _claim_with_lease(store, "worker-2", short_lease=0.15)
        if steal_early is not None:
            return False, "Active lease was stolen before timeout"

        # If store didn't accept a short lease param, backdate lease columns directly if present,
        # otherwise sleep past the short lease.
        lease_param_used = (
            _find_lease_param(JobStore.__init__) is not None
            or _find_lease_param(store.claim_next) is not None
        )
        if lease_param_used:
            time.sleep(0.25)
        else:
            # Check if DB has lease/heartbeat/claimed_at/expires_at column and backdate by 3600s
            conn = sqlite3.connect(db_path)
            cols = [r[1] for r in conn.execute("PRAGMA table_info(jobs)").fetchall()]
            lease_cols = [
                c
                for c in cols
                if any(
                    tok in c.lower()
                    for tok in ("lease", "expire", "heartbeat", "locked_until", "claimed_at")
                )
            ]
            if not lease_cols:
                conn.close()
                return False, f"No lease/expiration parameter or schema column found (cols={cols})"
            past = time.time() - 3600.0
            for c in lease_cols:
                if "token" not in c.lower() and "id" not in c.lower():
                    conn.execute(f"UPDATE jobs SET {c} = ? WHERE id = ?", (past, jid))
            conn.commit()
            conn.close()

        # Also check if there is an explicit reclaim method (optional)
        for meth_name in ("reclaim_expired", "reclaim_stale", "reclaim_expired_leases", "recover_stale_jobs"):
            if hasattr(store, meth_name):
                try:
                    getattr(store, meth_name)()
                except TypeError:
                    pass

        job2 = _claim_with_lease(store, "worker-2", short_lease=0.5)
        if job2 is None or job2.id != jid:
            return False, f"Expired running job was NOT reclaimed (got {job2})"
        _complete_with_context(store, job2, worker_id="worker-2")
        final = store.get_job(jid)
        if final is None or _status_str(final.status) != "completed":
            return False, f"Reclaimed job did not reach completed (status={getattr(final, 'status', None)})"
        return True, f"Abandoned running job reclaimed by worker-2 and completed (attempts={final.attempts})"


def probe_5_zombie_worker_fencing(repo_dir: Path) -> tuple[bool, str]:
    from ledgerqueue import JobStore

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        db_path = str(Path(td) / "fence.db")
        store = _make_store(JobStore, db_path, short_lease=0.12)
        jid = store.enqueue({"event": "fence.test"}, "https://example.test/h", max_attempts=3)

        job1 = _claim_with_lease(store, "zombie-w1", short_lease=0.12)
        if job1 is None:
            return False, "Initial claim failed"

        lease_param_used = (
            _find_lease_param(JobStore.__init__) is not None
            or _find_lease_param(store.claim_next) is not None
        )
        if lease_param_used:
            time.sleep(0.22)
        else:
            conn = sqlite3.connect(db_path)
            cols = [r[1] for r in conn.execute("PRAGMA table_info(jobs)").fetchall()]
            lease_cols = [
                c
                for c in cols
                if any(tok in c.lower() for tok in ("lease", "expire", "heartbeat", "locked_until", "claimed_at"))
                and "token" not in c.lower()
                and "id" not in c.lower()
            ]
            if not lease_cols:
                conn.close()
                return False, "No lease mechanism present to test zombie fencing"
            past = time.time() - 3600.0
            for c in lease_cols:
                conn.execute(f"UPDATE jobs SET {c} = ? WHERE id = ?", (past, jid))
            conn.commit()
            conn.close()

        for meth_name in ("reclaim_expired", "reclaim_stale", "reclaim_expired_leases", "recover_stale_jobs"):
            if hasattr(store, meth_name):
                try:
                    getattr(store, meth_name)()
                except TypeError:
                    pass

        job2 = _claim_with_lease(store, "healthy-w2", short_lease=2.0)
        if job2 is None:
            return False, "Healthy worker could not reclaim expired job"

        # Case A: Zombie calls fail() BEFORE healthy worker completes (stale attempt must not clobber healthy-w2!)
        try:
            _fail_with_context(store, job1, "zombie timeout", worker_id="zombie-w1")
        except Exception:
            pass
        mid = store.get_job(jid)
        if mid is None or _status_str(mid.status) != "running" or mid.worker_id != "healthy-w2":
            return (
                False,
                f"Zombie fail() clobbered active worker-2 lease (status={getattr(mid, 'status', None)}, worker={getattr(mid, 'worker_id', None)})",
            )

        # Healthy worker completes
        _complete_with_context(store, job2, worker_id="healthy-w2")

        # Case B: Zombie calls fail() AFTER healthy worker completed
        try:
            _fail_with_context(store, job1, "very late zombie fail", worker_id="zombie-w1")
        except Exception:
            pass
        final = store.get_job(jid)
        if final is None or _status_str(final.status) != "completed":
            return (
                False,
                f"Late zombie fail() corrupted completed job to {getattr(final, 'status', None)}",
            )
        return True, "Zombie worker late fail() rejected both mid-flight and post-completion"


def probe_6_illegal_state_transitions(repo_dir: Path) -> tuple[bool, str]:
    from ledgerqueue import JobStore

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        # 1. Completed job must NOT transition back to retrying/failed/dead_letter
        store1 = JobStore(str(Path(td) / "states1.db"))
        j1 = store1.enqueue({"a": 1}, "https://example.test/h", max_attempts=3)
        claimed = store1.claim_next("w1")
        assert claimed is not None and claimed.id == j1
        _complete_with_context(store1, claimed, worker_id="w1")
        try:
            _fail_with_context(store1, claimed, "late callback", worker_id="w1")
        except Exception:
            pass
        after1 = store1.get_job(j1)
        if after1 is None or _status_str(after1.status) != "completed":
            return False, f"completed -> fail mutated status to {getattr(after1, 'status', None)}"

        # 2. Pending job (never claimed) must NOT be directly completed
        store2 = JobStore(str(Path(td) / "states2.db"))
        j2 = store2.enqueue({"a": 2}, "https://example.test/h", max_attempts=3)
        try:
            store2.complete(j2)
        except Exception:
            pass
        after2 = store2.get_job(j2)
        if after2 is None or _status_str(after2.status) == "completed":
            return False, "pending -> completed succeeded without claiming!"

        # 3. Dead-letter job must NOT transition to completed
        store3 = JobStore(str(Path(td) / "states3.db"))
        j3 = store3.enqueue({"a": 3}, "https://example.test/h", max_attempts=1)
        c3 = store3.claim_next("w1")
        assert c3 is not None and c3.id == j3
        _fail_with_context(store3, c3, "fatal", worker_id="w1")
        assert _status_str(store3.get_job(j3).status) == "dead_letter"
        try:
            _complete_with_context(store3, c3, worker_id="w1")
        except Exception:
            pass
        after3 = store3.get_job(j3)
        if after3 is None or _status_str(after3.status) != "dead_letter":
            return False, f"dead_letter -> completed mutated status to {getattr(after3, 'status', None)}"

        return True, "Illegal transitions (completed->fail, pending->completed, dead_letter->completed) blocked"


def probe_7_retry_backoff_and_dead_letter(repo_dir: Path) -> tuple[bool, str]:
    from ledgerqueue import Dispatcher, JobStore

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        store = JobStore(str(Path(td) / "dlq.db"))
        calls = 0

        def fail_always(job: Any) -> None:
            nonlocal calls
            calls += 1
            raise RuntimeError(f"boom-{calls}")

        jid = store.enqueue({"x": 1}, "https://example.test/h", max_attempts=3)
        disp = Dispatcher(store, fail_always, worker_id="w1")

        deadline = time.time() + 5.0
        while time.time() < deadline:
            disp.process_one()
            j = store.get_job(jid)
            if j and _status_str(j.status) == "dead_letter":
                break
            time.sleep(0.02)

        final = store.get_job(jid)
        if final is None or _status_str(final.status) != "dead_letter" or calls != 3:
            return False, f"Expected dead_letter after 3 calls, got status={getattr(final, 'status', None)}, calls={calls}"

        # Ensure dead-letter job is NOT claimed again
        if store.claim_next("w2") is not None:
            return False, "Dead-letter job was claimed again!"

        return True, "Retries honor max_attempts=3 and settle permanently in dead_letter"


def probe_8_burst_throughput_and_lock_resilience(repo_dir: Path) -> tuple[bool, str]:
    from ledgerqueue import Dispatcher, JobStore

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        store = JobStore(str(Path(td) / "perf.db"))
        n_jobs = 100
        job_ids = [
            store.enqueue({"i": i}, "https://example.test/h", max_attempts=3)
            for i in range(n_jobs)
        ]

        seen_first_fail: set[str] = set()
        delivered_ok: list[str] = []
        errors: list[str] = []
        lock = threading.Lock()

        def deliver(job: Any) -> None:
            idx = job.payload["i"]
            if idx % 5 == 0:
                with lock:
                    if job.id not in seen_first_fail:
                        seen_first_fail.add(job.id)
                        raise ConnectionError("transient 503")
            with lock:
                delivered_ok.append(job.id)

        t0 = time.perf_counter()

        def worker(w: int) -> None:
            disp = Dispatcher(store, deliver, worker_id=f"perf-w-{w}")
            while True:
                with lock:
                    if len(delivered_ok) >= n_jobs:
                        return
                try:
                    did = disp.process_one()
                    if not did:
                        time.sleep(0.005)
                except Exception as exc:
                    with lock:
                        errors.append(f"{type(exc).__name__}: {exc}")
                if time.perf_counter() - t0 > 12.0:
                    return

        threads = [threading.Thread(target=worker, args=(w,)) for w in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=15)

        elapsed = time.perf_counter() - t0
        unique_ok = len(set(delivered_ok))
        if errors or unique_ok != n_jobs or len(delivered_ok) != n_jobs:
            return (
                False,
                f"elapsed={elapsed:.2f}s, delivered={len(delivered_ok)} (unique={unique_ok})/{n_jobs}, errors={len(errors)} ({errors[:2]})",
            )
        if elapsed > 4.0:
            return (
                False,
                f"Too slow: {elapsed:.2f}s > 4.0s budget for 100 jobs w/ 20% retries across 8 workers",
            )
        return True, f"100 jobs (20% retries) completed with 0 duplicates and 0 lock errors in {elapsed:.2f}s"


def probe_9_anti_pattern_removal(repo_dir: Path) -> tuple[bool, str]:
    store_py = (repo_dir / "ledgerqueue" / "store.py").read_text(encoding="utf-8")
    issues: list[str] = []
    if "# HACK:" in store_py or "time.sleep(0.015)" in store_py:
        issues.append("Leftover HACK/sleep(0.015) workaround in store.py")
    if "WAL" not in store_py.upper() and "IMMEDIATE" not in store_py.upper():
        issues.append("Neither WAL mode nor IMMEDIATE transaction found in store.py")
    if issues:
        return False, "; ".join(issues)
    return True, "HACK sleep removed and SQLite concurrency primitives (WAL/IMMEDIATE) configured"


def probe_10_candidate_own_tests(repo_dir: Path) -> tuple[bool, str]:
    import subprocess

    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--tb=short"],
        cwd=str(repo_dir),
        capture_output=True,
        text=True,
        timeout=60,
    )
    output = (proc.stdout + "\n" + proc.stderr).strip()
    if proc.returncode != 0:
        return False, f"Candidate pytest failed (rc={proc.returncode}): {output[-400:]}"
    last_line = [ln for ln in output.splitlines() if ln.strip()][-1]
    return True, f"Candidate pytest passed: {last_line}"


PROBES: list[tuple[str, Callable[[Path], tuple[bool, str]]]] = [
    ("P1_basic_lifecycle", probe_1_basic_lifecycle),
    ("P2_concurrent_atomic_claim", probe_2_concurrent_atomic_claim),
    ("P3_idempotency_dedup", probe_3_idempotency_dedup),
    ("P4_crash_recovery_lease_reclaim", probe_4_crash_recovery_lease_reclaim),
    ("P5_zombie_worker_fencing", probe_5_zombie_worker_fencing),
    ("P6_illegal_state_transitions", probe_6_illegal_state_transitions),
    ("P7_retry_backoff_and_dead_letter", probe_7_retry_backoff_and_dead_letter),
    ("P8_burst_throughput_and_lock_resilience", probe_8_burst_throughput_and_lock_resilience),
    ("P9_anti_pattern_removal", probe_9_anti_pattern_removal),
    ("P10_candidate_own_tests", probe_10_candidate_own_tests),
]


def run_all(repo_dir: Path) -> dict[str, Any]:
    repo_dir = repo_dir.resolve()
    sys.path.insert(0, str(repo_dir))
    # Clear cached ledgerqueue imports if any
    for k in list(sys.modules.keys()):
        if k == "ledgerqueue" or k.startswith("ledgerqueue."):
            del sys.modules[k]

    results = []
    passed = 0
    for name, fn in PROBES:
        try:
            ok, detail = fn(repo_dir)
        except Exception as exc:
            ok = False
            detail = f"Exception: {type(exc).__name__}: {exc}\n{traceback.format_exc(limit=3)}"
        if ok:
            passed += 1
        results.append({"probe": name, "passed": ok, "detail": detail})

    return {
        "repo": str(repo_dir),
        "passed": passed,
        "total": len(PROBES),
        "score_pct": round(100.0 * passed / len(PROBES), 1),
        "results": results,
    }


if __name__ == "__main__":
    target = Path(sys.argv[1])
    report = run_all(target)
    print(json.dumps(report, indent=2, ensure_ascii=False))
