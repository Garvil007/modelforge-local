"""UploadRepository: short-lived local multipart upload sessions. SQLite-backed."""

from __future__ import annotations

import sqlite3

from ..exceptions import NotFoundError
from ..records import UploadRecord
from ..sqlite_client import get_connection
from ..ttl import UPLOAD_SESSION_RETENTION_SECONDS, ttl_from_now
from .base import new_id, now_iso


class UploadRepository:
    def __init__(self, connection: sqlite3.Connection | None = None) -> None:
        self._conn = connection if connection is not None else get_connection()

    def create(
        self,
        user_id: str,
        *,
        kind: str,
        entity_id: str,
        filename: str,
        safe_name: str,
        s3_key: str,
        s3_upload_id: str,
        declared_size: int,
        part_size: int,
        total_parts: int,
        retention_tag: str,
    ) -> UploadRecord:
        upload_id = new_id()
        timestamp = now_iso()
        ttl = ttl_from_now(UPLOAD_SESSION_RETENTION_SECONDS)
        self._conn.execute(
            """INSERT INTO uploads
                (user_id, upload_id, kind, entity_id, filename, safe_name, s3_key,
                 s3_upload_id, declared_size, part_size, total_parts, status,
                 retention_tag, created_at, ttl)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)""",
            (
                user_id,
                upload_id,
                kind,
                entity_id,
                filename,
                safe_name,
                s3_key,
                s3_upload_id,
                declared_size,
                part_size,
                total_parts,
                retention_tag,
                timestamp,
                ttl,
            ),
        )
        self._conn.commit()
        return self.get(user_id, upload_id)

    def get(self, user_id: str, upload_id: str) -> UploadRecord:
        row = self._conn.execute(
            "SELECT * FROM uploads WHERE user_id = ? AND upload_id = ?", (user_id, upload_id)
        ).fetchone()
        if row is None:
            raise NotFoundError(f"upload {upload_id!r} not found for user {user_id!r}")
        return _to_record(row)

    def mark_completed(self, user_id: str, upload_id: str) -> UploadRecord:
        """Flip pending -> completed. A retried complete call that finds no pending row
        to flip is treated as 'already done', not an error — same semantics as the
        DynamoDB conditional-write version this replaces."""
        cursor = self._conn.execute(
            "UPDATE uploads SET status = 'completed' WHERE user_id = ? AND upload_id = ? "
            "AND status = 'pending'",
            (user_id, upload_id),
        )
        self._conn.commit()
        if cursor.rowcount == 0:
            return self.get(user_id, upload_id)
        return self.get(user_id, upload_id)


def _to_record(row: sqlite3.Row) -> UploadRecord:
    return UploadRecord(
        user_id=row["user_id"],
        upload_id=row["upload_id"],
        kind=row["kind"],
        entity_id=row["entity_id"],
        filename=row["filename"],
        safe_name=row["safe_name"],
        s3_key=row["s3_key"],
        s3_upload_id=row["s3_upload_id"],
        declared_size=int(row["declared_size"]),
        part_size=int(row["part_size"]),
        total_parts=int(row["total_parts"]),
        status=row["status"],
        retention_tag=row["retention_tag"],
        created_at=row["created_at"],
        ttl=int(row["ttl"]),
    )
