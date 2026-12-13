from dataclasses import dataclass
from typing import Any, Optional


@dataclass
class Job:
    id: str
    payload: dict[str, Any]
    webhook_url: str
    status: str = "pending"
    attempts: int = 0
    max_attempts: int = 3
    worker_id: Optional[str] = None
    idempotency_key: Optional[str] = None
    last_error: Optional[str] = None
    available_at: float = 0.0
    created_at: float = 0.0
    updated_at: float = 0.0
