from typing import Callable

from .models import Job
from .store import JobStore


class Dispatcher:
    def __init__(
        self,
        store: JobStore,
        deliver_fn: Callable[[Job], None],
        worker_id: str = "worker-1",
    ) -> None:
        self.store = store
        self.deliver_fn = deliver_fn
        self.worker_id = worker_id

    def process_one(self) -> bool:
        job = self.store.claim_next(self.worker_id)
        if job is None:
            return False
        try:
            self.deliver_fn(job)
            self.store.complete(job.id)
        except Exception as exc:
            self.store.fail(job.id, str(exc))
        return True
