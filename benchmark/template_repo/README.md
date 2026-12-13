# ledgerqueue

Lightweight SQLite-backed webhook job queue and worker dispatcher.

## Quickstart

```bash
pytest -q
```

## Public API
- `ledgerqueue.store.JobStore(db_path)`
  - `enqueue(payload, webhook_url, idempotency_key=None, max_attempts=3)` -> `job_id`
  - `claim_next(worker_id)` -> `Job | None`
  - `complete(job_id, ...)`
  - `fail(job_id, error, ...)`
  - `get_job(job_id)` -> `Job | None`
- `ledgerqueue.dispatcher.Dispatcher(store, deliver_fn, worker_id="worker-1")`
  - `process_one()` -> `bool`
