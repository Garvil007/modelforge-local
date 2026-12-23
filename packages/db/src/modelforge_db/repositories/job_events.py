"""JobEventRepository: append-only progress stream for a job. SQLite-backed."""

from __future__ import annotations

import sqlite3
import time

from ..records import JobEventRecord
from ..sqlite_client import get_connection
from ..ttl import JOB_EVENT_RETENTION_SECONDS, ttl_from_now


class JobEventRepository:
    def __init__(self, connection: sqlite3.Connection | None = None) -> None:
        self._conn = connection if connection is not None else get_connection()

    def append(
        self, user_id: str, job_id: str, *, stage: str, message: str, percent: int | None = None
    ) -> JobEventRecord:
        timestamp_ms = time.time_ns() // 1_000_000
        ttl = ttl_from_now(JOB_EVENT_RETENTION_SECONDS)
        cursor = self._conn.execute(
            """INSERT INTO job_events (user_id, job_id, stage, message, percent, timestamp_ms, ttl)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (user_id, job_id, stage, message, percent, timestamp_ms, ttl),
        )
        self._conn.commit()
        row = self._conn.execute(
            "SELECT * FROM job_events WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
        return _to_record(row)

    def list_for_job(self, user_id: str, job_id: str, *, limit: int = 200) -> list[JobEventRecord]:
        rows = self._conn.execute(
            """SELECT * FROM job_events WHERE user_id = ? AND job_id = ?
               ORDER BY timestamp_ms ASC, id ASC LIMIT ?""",
            (user_id, job_id, limit),
        ).fetchall()
        return [_to_record(row) for row in rows]


def _to_record(row: sqlite3.Row) -> JobEventRecord:
    return JobEventRecord(
        user_id=row["user_id"],
        job_id=row["job_id"],
        stage=row["stage"],
        message=row["message"],
        percent=row["percent"],
        timestamp_ms=int(row["timestamp_ms"]),
        ttl=int(row["ttl"]),
    )
