"""DatasetRepository: per-user calibration/training/validation dataset metadata.

SQLite-backed (local-first), same pattern and interface as `repositories/models.py`.
Previously DynamoDB-backed; migrated because `routers/datasets.py` is a *mounted*
route in the local agent (unlike billing/usage, which are unmounted) — leaving it on
`client.get_table()` meant every dataset upload would fall through to boto3's default
AWS credential/endpoint resolution instead of erroring cleanly or working locally.
See `docs/MIGRATION_PROGRESS.md`'s security/AWS-removal notes for how this was found.
"""

from __future__ import annotations

import sqlite3

from ..exceptions import NotFoundError
from ..records import DatasetRecord
from ..sqlite_client import get_connection
from ..ttl import MODEL_RETENTION_SECONDS, ttl_from_now
from .base import new_id, now_iso


class DatasetRepository:
    def __init__(self, connection: sqlite3.Connection | None = None) -> None:
        self._conn = connection if connection is not None else get_connection()

    def create(
        self,
        user_id: str,
        *,
        kind: str,
        filename: str,
        s3_key: str,
        size_bytes: int,
        model_id: str | None = None,
        dataset_id: str | None = None,
        ttl_seconds: int | None = None,
    ) -> DatasetRecord:
        dataset_id = dataset_id or new_id()
        timestamp = now_iso()
        ttl = ttl_from_now(ttl_seconds if ttl_seconds is not None else MODEL_RETENTION_SECONDS)
        self._conn.execute(
            """INSERT INTO datasets
                (user_id, dataset_id, kind, filename, s3_key, size_bytes, model_id,
                 created_at, ttl)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (user_id, dataset_id, kind, filename, s3_key, size_bytes, model_id, timestamp, ttl),
        )
        self._conn.commit()
        return self.get(user_id, dataset_id)

    def get(self, user_id: str, dataset_id: str) -> DatasetRecord:
        row = self._conn.execute(
            "SELECT * FROM datasets WHERE user_id = ? AND dataset_id = ?", (user_id, dataset_id)
        ).fetchone()
        if row is None:
            raise NotFoundError(f"dataset {dataset_id!r} not found for user {user_id!r}")
        return _to_record(row)

    def list_for_user(self, user_id: str, *, limit: int = 50) -> list[DatasetRecord]:
        rows = self._conn.execute(
            # See models.py's list_for_user: rowid as a tiebreaker for same-instant rows.
            "SELECT * FROM datasets WHERE user_id = ? ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()
        return [_to_record(row) for row in rows]

    def delete(self, user_id: str, dataset_id: str) -> None:
        self._conn.execute(
            "DELETE FROM datasets WHERE user_id = ? AND dataset_id = ?", (user_id, dataset_id)
        )
        self._conn.commit()


def _to_record(row: sqlite3.Row) -> DatasetRecord:
    return DatasetRecord(
        user_id=row["user_id"],
        dataset_id=row["dataset_id"],
        kind=row["kind"],
        filename=row["filename"],
        s3_key=row["s3_key"],
        size_bytes=int(row["size_bytes"]),
        model_id=row["model_id"],
        created_at=row["created_at"],
        ttl=int(row["ttl"]),
    )


__all__ = ["DatasetRepository"]
