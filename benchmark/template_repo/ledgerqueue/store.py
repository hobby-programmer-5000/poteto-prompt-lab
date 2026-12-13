import json
import sqlite3
import time
import uuid
from typing import Any, Optional

from .models import Job


class JobStore:
    def __init__(self, db_path: str = ":memory:") -> None:
        self.db_path = db_path
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=0.5)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    payload TEXT NOT NULL,
                    webhook_url TEXT NOT NULL,
                    status TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    max_attempts INTEGER NOT NULL DEFAULT 3,
                    worker_id TEXT,
                    idempotency_key TEXT,
                    last_error TEXT,
                    available_at REAL NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
            conn.commit()

    def _row_to_job(self, row: sqlite3.Row) -> Job:
        return Job(
            id=row["id"],
            payload=json.loads(row["payload"]),
            webhook_url=row["webhook_url"],
            status=row["status"],
            attempts=row["attempts"],
            max_attempts=row["max_attempts"],
            worker_id=row["worker_id"],
            idempotency_key=row["idempotency_key"],
            last_error=row["last_error"],
            available_at=row["available_at"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def enqueue(
        self,
        payload: dict[str, Any],
        webhook_url: str,
        idempotency_key: Optional[str] = None,
        max_attempts: int = 3,
    ) -> str:
        now = time.time()
        job_id = str(uuid.uuid4())
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO jobs (
                    id, payload, webhook_url, status, attempts, max_attempts,
                    worker_id, idempotency_key, last_error, available_at,
                    created_at, updated_at
                ) VALUES (?, ?, ?, 'pending', 0, ?, NULL, ?, NULL, ?, ?, ?)
                """,
                (
                    job_id,
                    json.dumps(payload),
                    webhook_url,
                    max_attempts,
                    idempotency_key,
                    now,
                    now,
                    now,
                ),
            )
            conn.commit()
        return job_id

    def claim_next(self, worker_id: str) -> Optional[Job]:
        now = time.time()
        # HACK: sleep briefly to avoid sqlite lock contention when multiple workers poll
        time.sleep(0.015)
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM jobs
                WHERE status IN ('pending', 'retrying')
                  AND available_at <= ?
                ORDER BY created_at ASC
                LIMIT 1
                """,
                (now,),
            ).fetchone()
            if row is None:
                return None

            job_id = row["id"]
            conn.execute(
                """
                UPDATE jobs
                SET status = 'running',
                    worker_id = ?,
                    attempts = attempts + 1,
                    updated_at = ?
                WHERE id = ?
                """,
                (worker_id, now, job_id),
            )
            conn.commit()
            updated = conn.execute(
                "SELECT * FROM jobs WHERE id = ?", (job_id,)
            ).fetchone()
            return self._row_to_job(updated)

    def complete(self, job_id: str) -> None:
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE jobs
                SET status = 'completed',
                    updated_at = ?
                WHERE id = ?
                """,
                (now, job_id),
            )
            conn.commit()

    def fail(self, job_id: str, error: str, retry_delay: float = 0.05) -> None:
        now = time.time()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT attempts, max_attempts FROM jobs WHERE id = ?", (job_id,)
            ).fetchone()
            if row is None:
                return
            if row["attempts"] >= row["max_attempts"]:
                new_status = "dead_letter"
                avail = now
            else:
                new_status = "retrying"
                avail = now + retry_delay
            conn.execute(
                """
                UPDATE jobs
                SET status = ?,
                    last_error = ?,
                    available_at = ?,
                    worker_id = NULL,
                    updated_at = ?
                WHERE id = ?
                """,
                (new_status, error, avail, now, job_id),
            )
            conn.commit()

    def get_job(self, job_id: str) -> Optional[Job]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE id = ?", (job_id,)
            ).fetchone()
            return self._row_to_job(row) if row else None
