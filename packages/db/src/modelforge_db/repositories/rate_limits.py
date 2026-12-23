"""RateLimitRepository: fixed-window request counters for per-user and per-IP rate
limiting (see apps/api/app/rate_limit.py).

Previously DynamoDB-backed, because separate Lambda invocations don't share process
memory and needed one shared store all of them could see. The local agent is a
single long-running process — that constraint no longer applies, so an in-process
counter (a dict behind a lock) replaces DynamoDB outright rather than being migrated
to SQLite like the record-keeping repositories: there is nothing to persist here that
should survive an agent restart, and a dict is simpler and faster than either DynamoDB
or SQLite for this.

This was found to matter, not just a style cleanup: it was still calling
`client.get_table()` (real AWS or nothing) right up until this pass, on every write
endpoint's `rate_limit()` dependency (uploads, jobs, models) — see
`docs/MIGRATION_PROGRESS.md`."""

from __future__ import annotations

import threading
import time

_TTL_SLACK_SECONDS = 60  # matches the old DynamoDB item's TTL slack; kept for parity


class RateLimitRepository:
    """Shared across requests within one agent process. A module-level `_counters`
    dict (not per-instance) so independently constructed `RateLimitRepository()`
    instances — one is built fresh per request via FastAPI's `Depends` — still see
    each other's counts, the same guarantee the DynamoDB table used to provide."""

    _lock = threading.Lock()
    _counters: dict[str, tuple[int, int]] = {}  # key -> (window_start, count)

    def increment_and_check(
        self, scope: str, key: str, *, limit: int, window_seconds: int, now: float | None = None
    ) -> bool:
        current_time = now if now is not None else time.time()
        window_start = int(current_time - (current_time % window_seconds))
        counter_key = f"{scope}:{key}"
        with self._lock:
            self._evict_expired(current_time)
            stored_window, stored_count = self._counters.get(counter_key, (window_start, 0))
            if stored_window != window_start:
                stored_count = 0
            count = stored_count + 1
            self._counters[counter_key] = (window_start, count)
        return count <= limit

    @classmethod
    def _evict_expired(cls, now: float) -> None:
        """Opportunistic cleanup so a long-running agent's counter dict doesn't grow
        unbounded across many distinct (scope, key, window) combinations — same
        intent as the old DynamoDB item's `ttl` attribute, just swept inline instead
        of by a TTL sweeper."""
        stale = [
            counter_key
            for counter_key, (window_start, _count) in cls._counters.items()
            if now - window_start > _TTL_SLACK_SECONDS + 3600
        ]
        for counter_key in stale:
            cls._counters.pop(counter_key, None)


__all__ = ["RateLimitRepository"]
