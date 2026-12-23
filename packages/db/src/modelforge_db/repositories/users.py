"""UserRepository: profile CRUD, email lookup, encrypted Hugging Face token. SQLite-backed."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from ..exceptions import NotFoundError
from ..records import UserRecord
from ..sqlite_client import get_connection
from .base import now_iso


class UserRepository:
    def __init__(self, connection: sqlite3.Connection | None = None) -> None:
        self._conn = connection if connection is not None else get_connection()

    def create(
        self,
        user_id: str,
        email: str,
        *,
        plan: str = "free",
        settings: dict[str, Any] | None = None,
    ) -> UserRecord:
        timestamp = now_iso()
        self._conn.execute(
            """INSERT INTO users (user_id, email, plan, settings, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (user_id, email, plan, json.dumps(settings or {}), timestamp, timestamp),
        )
        self._conn.commit()
        return self.get_by_id(user_id)

    def get_by_id(self, user_id: str) -> UserRecord:
        row = self._conn.execute(
            "SELECT * FROM users WHERE user_id = ?", (user_id,)
        ).fetchone()
        if row is None:
            raise NotFoundError(f"user {user_id!r} not found")
        return _to_record(row)

    def get_by_email(self, email: str) -> UserRecord | None:
        row = self._conn.execute(
            "SELECT * FROM users WHERE email = ? LIMIT 1", (email,)
        ).fetchone()
        return _to_record(row) if row is not None else None

    def update_settings(self, user_id: str, settings: dict[str, Any]) -> UserRecord:
        cursor = self._conn.execute(
            "UPDATE users SET settings = ?, updated_at = ? WHERE user_id = ?",
            (json.dumps(settings), now_iso(), user_id),
        )
        self._conn.commit()
        if cursor.rowcount == 0:
            raise NotFoundError(f"user {user_id!r} not found")
        return self.get_by_id(user_id)

    def set_hf_token(self, user_id: str, token: str, encryptor: Any) -> None:
        ciphertext = encryptor.encrypt(token)
        cursor = self._conn.execute(
            "UPDATE users SET hf_token_ciphertext = ?, updated_at = ? WHERE user_id = ?",
            (ciphertext, now_iso(), user_id),
        )
        self._conn.commit()
        if cursor.rowcount == 0:
            raise NotFoundError(f"user {user_id!r} not found")

    def get_hf_token(self, user_id: str, encryptor: Any) -> str | None:
        record = self.get_by_id(user_id)
        if record.hf_token_ciphertext is None:
            return None
        return encryptor.decrypt(record.hf_token_ciphertext)

    def set_plan(
        self, user_id: str, plan: str, *, stripe_customer_id: str | None = None
    ) -> UserRecord:
        if stripe_customer_id is not None:
            cursor = self._conn.execute(
                """UPDATE users SET plan = ?, stripe_customer_id = ?, updated_at = ?
                   WHERE user_id = ?""",
                (plan, stripe_customer_id, now_iso(), user_id),
            )
        else:
            cursor = self._conn.execute(
                "UPDATE users SET plan = ?, updated_at = ? WHERE user_id = ?",
                (plan, now_iso(), user_id),
            )
        self._conn.commit()
        if cursor.rowcount == 0:
            raise NotFoundError(f"user {user_id!r} not found")
        return self.get_by_id(user_id)


def _to_record(row: sqlite3.Row) -> UserRecord:
    return UserRecord(
        user_id=row["user_id"],
        email=row["email"],
        plan=row["plan"],
        settings=json.loads(row["settings"]) if row["settings"] else {},
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        hf_token_ciphertext=row["hf_token_ciphertext"],
        stripe_customer_id=row["stripe_customer_id"],
    )
