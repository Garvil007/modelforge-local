"""SQLite backend for local-first ModelForge: one file, no AWS.

Each repository gets its own table (see repositories/*.py) rather than emulating
DynamoDB's single-table design — there's exactly one local user, so the partition-key
sharding that single-table schema existed for (see docs/decisions.md's "Day 7") buys
nothing here.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id TEXT PRIMARY KEY,
    email TEXT NOT NULL,
    plan TEXT NOT NULL,
    settings TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    hf_token_ciphertext TEXT,
    stripe_customer_id TEXT
);

CREATE TABLE IF NOT EXISTS models (
    user_id TEXT NOT NULL,
    model_id TEXT NOT NULL,
    filename TEXT NOT NULL,
    s3_key TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    format TEXT NOT NULL,
    family TEXT NOT NULL,
    bits REAL,
    param_count INTEGER,
    details TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    ttl INTEGER NOT NULL,
    PRIMARY KEY (user_id, model_id)
);
CREATE INDEX IF NOT EXISTS idx_models_user_created ON models (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS uploads (
    user_id TEXT NOT NULL,
    upload_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    filename TEXT NOT NULL,
    safe_name TEXT NOT NULL,
    s3_key TEXT NOT NULL,
    s3_upload_id TEXT NOT NULL,
    declared_size INTEGER NOT NULL,
    part_size INTEGER NOT NULL,
    total_parts INTEGER NOT NULL,
    status TEXT NOT NULL,
    retention_tag TEXT NOT NULL,
    created_at TEXT NOT NULL,
    ttl INTEGER NOT NULL,
    PRIMARY KEY (user_id, upload_id)
);

CREATE TABLE IF NOT EXISTS jobs (
    user_id TEXT NOT NULL,
    job_id TEXT NOT NULL,
    operation_id TEXT NOT NULL,
    params TEXT NOT NULL,
    queue TEXT NOT NULL,
    status TEXT NOT NULL,
    progress_percent INTEGER NOT NULL,
    result TEXT,
    error TEXT,
    timings TEXT NOT NULL,
    cost_estimate REAL,
    model_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    ttl INTEGER NOT NULL,
    batch_job_id TEXT,
    retry_count INTEGER NOT NULL DEFAULT 0,
    cost_actual REAL,
    PRIMARY KEY (user_id, job_id)
);
CREATE INDEX IF NOT EXISTS idx_jobs_user_created ON jobs (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS datasets (
    user_id TEXT NOT NULL,
    dataset_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    filename TEXT NOT NULL,
    s3_key TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    model_id TEXT,
    created_at TEXT NOT NULL,
    ttl INTEGER NOT NULL,
    PRIMARY KEY (user_id, dataset_id)
);
CREATE INDEX IF NOT EXISTS idx_datasets_user_created ON datasets (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS job_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    job_id TEXT NOT NULL,
    stage TEXT NOT NULL,
    message TEXT NOT NULL,
    percent INTEGER,
    timestamp_ms INTEGER NOT NULL,
    ttl INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_job_events_job ON job_events (user_id, job_id, timestamp_ms);
"""

def default_db_path() -> Path:
    root = os.environ.get("MF_STORAGE_ROOT", str(Path.home() / ".modelforge"))
    return Path(root) / "modelforge.db"


def _db_path() -> Path:
    override = os.environ.get("MF_SQLITE_PATH")
    return Path(override) if override else default_db_path()


def get_connection() -> sqlite3.Connection:
    """A fresh connection per call, not cached or reused.

    A `Repository` instance built in one request can be *used* from a different OS
    thread than the one that built it: FastAPI resolves several sync dependencies for
    the same request on different starlette threadpool workers (see
    `app/services.py`'s docstring on why handlers are sync `def` at all), and an async
    dependency like `auth.current_user` then calls methods on a repository object a
    threadpool thread handed it. A thread-affine cached connection breaks across that
    boundary (`sqlite3.ProgrammingError: ... created in thread X ... this is thread
    Y`); `check_same_thread=False` plus a busy timeout for SQLite's own internal
    locking is the straightforward fix, and a local agent's request volume is nowhere
    near where connection-per-call pooling would matter.
    """
    path = _db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(path), check_same_thread=False, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 30000")
    connection.executescript(_SCHEMA)
    connection.commit()
    return connection
