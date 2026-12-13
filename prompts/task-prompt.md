Our webhook job dispatcher (`ledgerqueue`) has been causing production incidents under concurrent worker load:

1. Jobs occasionally execute twice when multiple workers poll at the same time, and downstream webhooks get double-delivered on retries or duplicate enqueue requests.
2. Jobs get stuck in `running` forever when a worker crashes mid-flight, and late callbacks from slow workers sometimes flip a `completed` job back to `retrying` or `failed`.
3. Throughput collapses under burst load with retries, throwing intermittent database lock contention and sluggish polling.

Fix these issues properly so concurrent workers, crash recovery, state transitions, dead-letter handling, and idempotent webhook delivery are reliable. Preserve existing public method names and compatible defaults in `ledgerqueue` (`JobStore`, `Dispatcher`, `enqueue`, `claim_next`, `complete`, `fail`, `process_one`, `get_job`) so existing callers continue to work, and verify your changes thoroughly.
