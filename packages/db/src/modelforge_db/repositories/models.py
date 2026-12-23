"""ModelRepository: per-user model metadata. SQLite-backed (local-first)."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from ..exceptions import NotFoundError
from ..records import ModelRecord
from ..sqlite_client import get_connection
from ..ttl import MODEL_RETENTION_SECONDS, ttl_from_now
from .base import new_id, now_iso


class ModelRepository:
    def __init__(self, connection: sqlite3.Connection | None = None) -> None:
        self._conn = connection if connection is not None else get_connection()

    def create(
        self,
        user_id: str,
        *,
        filename: str,
        s3_key: str,
        size_bytes: int,
        format: str,
        family: str,
        bits: float | None = None,
        param_count: int | None = None,
        details: dict[str, Any] | None = None,
        status: str = "ready",
        model_id: str | None = None,
        ttl_seconds: int | None = None,
    ) -> ModelRecord:
        model_id = model_id or new_id()
        timestamp = now_iso()
        ttl = ttl_from_now(ttl_seconds if ttl_seconds is not None else MODEL_RETENTION_SECONDS)
        self._conn.execute(
            """INSERT INTO models
                (user_id, model_id, filename, s3_key, size_bytes, format, family, bits,
                 param_count, details, status, created_at, updated_at, ttl)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                user_id,
                model_id,
                filename,
                s3_key,
                size_bytes,
                format,
                family,
                bits,
                param_count,
                json.dumps(details or {}),
                status,
                timestamp,
                timestamp,
                ttl,
            ),
        )
        self._conn.commit()
        return self.get(user_id, model_id)

    def get(self, user_id: str, model_id: str) -> ModelRecord:
        row = self._conn.execute(
            "SELECT * FROM models WHERE user_id = ? AND model_id = ?", (user_id, model_id)
        ).fetchone()
        if row is None:
            raise NotFoundError(f"model {model_id!r} not found for user {user_id!r}")
        return _to_record(row)

    def list_for_user(self, user_id: str, *, limit: int = 50) -> list[ModelRecord]:
        rows = self._conn.execute(
            # created_at has sub-second but not guaranteed-unique resolution — two
            # rows created in the same instant would otherwise sort arbitrarily.
            # SQLite's implicit rowid increases with insertion order, so it's a
            # reliable "actually newest" tiebreaker regardless of clock resolution.
            "SELECT * FROM models WHERE user_id = ? ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()
        return [_to_record(row) for row in rows]

    def update_status(self, user_id: str, model_id: str, status: str) -> ModelRecord:
        cursor = self._conn.execute(
            "UPDATE models SET status = ?, updated_at = ? WHERE user_id = ? AND model_id = ?",
            (status, now_iso(), user_id, model_id),
        )
        self._conn.commit()
        if cursor.rowcount == 0:
            raise NotFoundError(f"model {model_id!r} not found for user {user_id!r}")
        return self.get(user_id, model_id)

    def delete(self, user_id: str, model_id: str) -> None:
        self._conn.execute(
            "DELETE FROM models WHERE user_id = ? AND model_id = ?", (user_id, model_id)
        )
        self._conn.commit()

    def apply_detection(
        self,
        user_id: str,
        model_id: str,
        *,
        format: str,
        family: str,
        bits: float | None,
        param_count: int | None,
        details_patch: dict[str, Any],
        expected_status: str = "checking",
    ) -> ModelRecord:
        """Write detection results and flip status checking -> ready, idempotently."""
        current = self.get(user_id, model_id)
        if current.status != expected_status:
            return current
        merged_details = {**current.details, **details_patch}
        self._conn.execute(
            """UPDATE models SET status = 'ready', format = ?, family = ?, bits = ?,
                   param_count = ?, details = ?, updated_at = ?
               WHERE user_id = ? AND model_id = ?""",
            (
                format,
                family,
                bits,
                param_count,
                json.dumps(merged_details),
                now_iso(),
                user_id,
                model_id,
            ),
        )
        self._conn.commit()
        return self.get(user_id, model_id)

    def update_validation(
        self,
        user_id: str,
        model_id: str,
        *,
        validation_dataset_id: str,
        validation_filename: str,
        task_type: str,
        preprocess: dict[str, Any],
    ) -> ModelRecord:
        """Merge validation-dataset metadata into `details` without touching other keys."""
        current = self.get(user_id, model_id)
        merged_details = {
            **current.details,
            "validationDatasetId": validation_dataset_id,
            "validationFilename": validation_filename,
            "taskType": task_type,
            "preprocess": preprocess,
        }
        self._conn.execute(
            "UPDATE models SET details = ?, updated_at = ? WHERE user_id = ? AND model_id = ?",
            (json.dumps(merged_details), now_iso(), user_id, model_id),
        )
        self._conn.commit()
        return self.get(user_id, model_id)

    def mark_failed(self, user_id: str, model_id: str, *, code: str, message: str) -> ModelRecord:
        current = self.get(user_id, model_id)
        merged_details = {**current.details, "detectionError": {"code": code, "message": message}}
        self._conn.execute(
            """UPDATE models SET status = 'failed', details = ?, updated_at = ?
               WHERE user_id = ? AND model_id = ?""",
            (json.dumps(merged_details), now_iso(), user_id, model_id),
        )
        self._conn.commit()
        return self.get(user_id, model_id)


def _to_record(row: sqlite3.Row) -> ModelRecord:
    return ModelRecord(
        user_id=row["user_id"],
        model_id=row["model_id"],
        filename=row["filename"],
        s3_key=row["s3_key"],
        size_bytes=int(row["size_bytes"]),
        format=row["format"],
        family=row["family"],
        bits=row["bits"],
        param_count=row["param_count"],
        details=json.loads(row["details"]) if row["details"] else {},
        status=row["status"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        ttl=int(row["ttl"]),
    )
