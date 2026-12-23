"""JobRepository: per-user job state, listed newest-first. SQLite-backed (local-first)."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from ..exceptions import NotFoundError
from ..records import JobRecord
from ..sqlite_client import get_connection
from ..ttl import JOB_RETENTION_SECONDS, ttl_from_now
from .base import new_id, now_iso

_ACTIVE_STATUSES = ("queued", "running")


class JobRepository:
    def __init__(self, connection: sqlite3.Connection | None = None) -> None:
        self._conn = connection if connection is not None else get_connection()

    def create(
        self,
        user_id: str,
        *,
        operation_id: str,
        params: dict[str, Any],
        queue: str,
        model_id: str | None = None,
        cost_estimate: float | None = None,
    ) -> JobRecord:
        job_id = new_id()
        timestamp = now_iso()
        ttl = ttl_from_now(JOB_RETENTION_SECONDS)
        self._conn.execute(
            """INSERT INTO jobs
                (user_id, job_id, operation_id, params, queue, status, progress_percent,
                 result, error, timings, cost_estimate, model_id, created_at, updated_at,
                 ttl, retry_count)
               VALUES (?, ?, ?, ?, ?, 'queued', 0, NULL, NULL, '{}', ?, ?, ?, ?, ?, 0)""",
            (
                user_id,
                job_id,
                operation_id,
                json.dumps(params),
                queue,
                cost_estimate,
                model_id,
                timestamp,
                timestamp,
                ttl,
            ),
        )
        self._conn.commit()
        return self.get(user_id, job_id)

    def get(self, user_id: str, job_id: str) -> JobRecord:
        row = self._conn.execute(
            "SELECT * FROM jobs WHERE user_id = ? AND job_id = ?", (user_id, job_id)
        ).fetchone()
        if row is None:
            raise NotFoundError(f"job {job_id!r} not found for user {user_id!r}")
        return _to_record(row)

    def list_for_user(
        self,
        user_id: str,
        *,
        limit: int = 10,
        status: str | None = None,
        operation_id: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        exclusive_start_key: dict[str, Any] | None = None,
    ) -> tuple[list[JobRecord], dict[str, Any] | None]:
        clauses = ["user_id = ?"]
        params: list[Any] = [user_id]
        if status:
            clauses.append("status = ?")
            params.append(status)
        if operation_id:
            clauses.append("operation_id = ?")
            params.append(operation_id)
        if date_from:
            clauses.append("created_at >= ?")
            params.append(date_from)
        if date_to:
            clauses.append("created_at <= ?")
            params.append(date_to)
        offset = 0
        if exclusive_start_key is not None:
            offset = int(exclusive_start_key.get("offset", 0))

        # created_at has sub-second but not guaranteed-unique resolution; rowid (SQLite's
        # implicit, insertion-ordered column) is a reliable "actually newest" tiebreaker
        # for rows created in the same instant — job_id (a random uuid) was not, and
        # that was a real bug (confirmed by test_job_create_get_update_progress_and_list
        # failing deterministically once two jobs were created back-to-back fast enough
        # to tie on created_at).
        sql = (
            f"SELECT * FROM jobs WHERE {' AND '.join(clauses)} "
            "ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?"
        )
        rows = self._conn.execute(sql, (*params, limit + 1, offset)).fetchall()
        has_more = len(rows) > limit
        records = [_to_record(row) for row in rows[:limit]]
        next_key = {"offset": offset + limit} if has_more else None
        return records, next_key

    def update_progress(
        self,
        user_id: str,
        job_id: str,
        *,
        status: str,
        progress_percent: int,
        result: dict[str, Any] | None = None,
        error: dict[str, Any] | None = None,
        timings: dict[str, Any] | None = None,
    ) -> JobRecord:
        cursor = self._conn.execute(
            """UPDATE jobs SET status = ?, progress_percent = ?, result = ?, error = ?,
                   timings = ?, updated_at = ?
               WHERE user_id = ? AND job_id = ?""",
            (
                status,
                progress_percent,
                json.dumps(result) if result is not None else None,
                json.dumps(error) if error is not None else None,
                json.dumps(timings or {}),
                now_iso(),
                user_id,
                job_id,
            ),
        )
        self._conn.commit()
        if cursor.rowcount == 0:
            raise NotFoundError(f"job {job_id!r} not found for user {user_id!r}")
        return self.get(user_id, job_id)

    def set_batch_job_id(self, user_id: str, job_id: str, batch_job_id: str) -> JobRecord:
        cursor = self._conn.execute(
            "UPDATE jobs SET batch_job_id = ? WHERE user_id = ? AND job_id = ?",
            (batch_job_id, user_id, job_id),
        )
        self._conn.commit()
        if cursor.rowcount == 0:
            raise NotFoundError(f"job {job_id!r} not found for user {user_id!r}")
        return self.get(user_id, job_id)

    def set_actual_cost(self, user_id: str, job_id: str, cost_actual: float) -> JobRecord:
        cursor = self._conn.execute(
            "UPDATE jobs SET cost_actual = ? WHERE user_id = ? AND job_id = ?",
            (cost_actual, user_id, job_id),
        )
        self._conn.commit()
        if cursor.rowcount == 0:
            raise NotFoundError(f"job {job_id!r} not found for user {user_id!r}")
        return self.get(user_id, job_id)

    def increment_retry_count(self, user_id: str, job_id: str) -> JobRecord:
        cursor = self._conn.execute(
            "UPDATE jobs SET retry_count = retry_count + 1 WHERE user_id = ? AND job_id = ?",
            (user_id, job_id),
        )
        self._conn.commit()
        if cursor.rowcount == 0:
            raise NotFoundError(f"job {job_id!r} not found for user {user_id!r}")
        return self.get(user_id, job_id)


def _to_record(row: sqlite3.Row) -> JobRecord:
    return JobRecord(
        user_id=row["user_id"],
        job_id=row["job_id"],
        operation_id=row["operation_id"],
        params=json.loads(row["params"]),
        queue=row["queue"],
        status=row["status"],
        progress_percent=int(row["progress_percent"]),
        result=json.loads(row["result"]) if row["result"] is not None else None,
        error=json.loads(row["error"]) if row["error"] is not None else None,
        timings=json.loads(row["timings"]) if row["timings"] else {},
        cost_estimate=row["cost_estimate"],
        model_id=row["model_id"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        ttl=int(row["ttl"]),
        batch_job_id=row["batch_job_id"],
        retry_count=int(row["retry_count"]),
        cost_actual=row["cost_actual"],
    )
