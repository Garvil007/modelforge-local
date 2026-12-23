"""Local-first repositories (SQLite-backed, see modelforge_db.sqlite_client) — the
replacement for the DynamoDB-backed repos this package used to only offer. A real
temp-file SQLite DB per test, not LocalStack: these are the repos the local agent
actually uses (see docs/ARCHITECTURE.md).
"""

from __future__ import annotations

import sqlite3
import tempfile
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

from modelforge_db.exceptions import NotFoundError
from modelforge_db.repositories.job_events import JobEventRepository
from modelforge_db.repositories.jobs import JobRepository
from modelforge_db.repositories.models import ModelRepository
from modelforge_db.repositories.uploads import UploadRepository
from modelforge_db.repositories.users import UserRepository
from modelforge_db.sqlite_client import _SCHEMA


def unique_id() -> str:
    return uuid.uuid4().hex


@pytest.fixture
def conn() -> Iterator[sqlite3.Connection]:
    path = Path(tempfile.mkdtemp(prefix="modelforge-db-tests-")) / "test.db"
    connection = sqlite3.connect(str(path), check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.executescript(_SCHEMA)
    connection.commit()
    yield connection
    connection.close()


# --------------------------------------------------------------------------- users


def test_user_create_get_and_settings_roundtrip(conn: sqlite3.Connection) -> None:
    repo = UserRepository(conn)
    user_id = unique_id()

    created = repo.create(user_id, "dev@localhost", plan="free")
    assert repo.get_by_id(user_id) == created
    assert repo.get_by_email("dev@localhost") == created

    updated = repo.update_settings(user_id, {"theme": "dark"})
    assert updated.settings == {"theme": "dark"}


def test_user_get_by_id_missing_raises_not_found(conn: sqlite3.Connection) -> None:
    with pytest.raises(NotFoundError):
        UserRepository(conn).get_by_id(unique_id())


def test_user_hf_token_roundtrips_through_an_encryptor(conn: sqlite3.Connection) -> None:
    repo = UserRepository(conn)
    user_id = unique_id()
    repo.create(user_id, "dev@localhost")

    class _IdentityEncryptor:
        def encrypt(self, plaintext: str) -> str:
            return f"enc:{plaintext}"

        def decrypt(self, ciphertext: str) -> str:
            return ciphertext.removeprefix("enc:")

    encryptor = _IdentityEncryptor()
    repo.set_hf_token(user_id, "hf_secret", encryptor)
    assert repo.get_hf_token(user_id, encryptor) == "hf_secret"


# -------------------------------------------------------------------------- models


def test_model_create_get_and_list_newest_first(conn: sqlite3.Connection) -> None:
    repo = ModelRepository(conn)
    user_id = unique_id()

    first = repo.create(user_id, filename="a.onnx", s3_key="k1", size_bytes=10, format="onnx", family="other")
    second = repo.create(user_id, filename="b.onnx", s3_key="k2", size_bytes=20, format="onnx", family="other")

    assert repo.get(user_id, first.model_id) == first
    listed = repo.list_for_user(user_id)
    assert [m.model_id for m in listed] == [second.model_id, first.model_id]


def test_model_apply_detection_flips_checking_to_ready_idempotently(conn: sqlite3.Connection) -> None:
    repo = ModelRepository(conn)
    user_id = unique_id()
    model = repo.create(
        user_id, filename="a.bin", s3_key="k1", size_bytes=10, format="unknown",
        family="other", status="checking",
    )

    updated = repo.apply_detection(
        user_id, model.model_id, format="onnx", family="vision", bits=32.0,
        param_count=100, details_patch={"inputs": "x"},
    )
    assert updated.status == "ready"
    assert updated.format == "onnx"
    assert updated.details["inputs"] == "x"

    # Calling it again with the same expected_status="checking" is a no-op (idempotent
    # retry), same contract as the DynamoDB conditional-write version this replaced.
    again = repo.apply_detection(
        user_id, model.model_id, format="tflite", family="vision", bits=16.0,
        param_count=1, details_patch={},
    )
    assert again.format == "onnx"  # unchanged — status was no longer "checking"


def test_model_mark_failed_sets_status_and_error(conn: sqlite3.Connection) -> None:
    repo = ModelRepository(conn)
    user_id = unique_id()
    model = repo.create(
        user_id, filename="a.bin", s3_key="k1", size_bytes=10, format="unknown", family="other",
    )

    failed = repo.mark_failed(user_id, model.model_id, code="bad_file", message="corrupt")
    assert failed.status == "failed"
    assert failed.details["detectionError"] == {"code": "bad_file", "message": "corrupt"}


def test_model_get_missing_raises_not_found(conn: sqlite3.Connection) -> None:
    with pytest.raises(NotFoundError):
        ModelRepository(conn).get(unique_id(), unique_id())


# -------------------------------------------------------------------------- uploads


def test_upload_create_get_and_mark_completed(conn: sqlite3.Connection) -> None:
    repo = UploadRepository(conn)
    user_id = unique_id()

    created = repo.create(
        user_id, kind="model", entity_id="m1", filename="a.onnx", safe_name="a.onnx",
        s3_key="k1", s3_upload_id="u1", declared_size=10, part_size=10, total_parts=1,
        retention_tag="7d",
    )
    assert created.status == "pending"

    completed = repo.mark_completed(user_id, created.upload_id)
    assert completed.status == "completed"

    # A retried complete call finds no "pending" row to flip — treated as already-done,
    # not an error (matches the DynamoDB version's conditional-write semantics).
    again = repo.mark_completed(user_id, created.upload_id)
    assert again.status == "completed"


# ---------------------------------------------------------------------------- jobs


def test_job_create_get_update_progress_and_list(conn: sqlite3.Connection) -> None:
    jobs = JobRepository(conn)
    user_id = unique_id()

    created = jobs.create(user_id, operation_id="q_fp16", params={"bits": 16}, queue="cpu")
    assert created.status == "queued"
    assert created.progress_percent == 0

    updated = jobs.update_progress(
        user_id, created.job_id, status="succeeded", progress_percent=100,
        result={"outputBytes": 1}, timings={"seconds": 1.5},
    )
    assert updated.status == "succeeded"
    assert updated.result == {"outputBytes": 1}
    assert updated.timings == {"seconds": 1.5}

    second = jobs.create(user_id, operation_id="q_fp16", params={}, queue="cpu")
    listed, next_key = jobs.list_for_user(user_id)
    assert [j.job_id for j in listed] == [second.job_id, created.job_id]
    assert next_key is None


def test_job_update_progress_on_missing_job_raises_not_found(conn: sqlite3.Connection) -> None:
    with pytest.raises(NotFoundError):
        JobRepository(conn).update_progress(
            unique_id(), unique_id(), status="running", progress_percent=10
        )


def test_job_increment_retry_count(conn: sqlite3.Connection) -> None:
    jobs = JobRepository(conn)
    user_id = unique_id()
    created = jobs.create(user_id, operation_id="q_fp16", params={}, queue="cpu")

    once = jobs.increment_retry_count(user_id, created.job_id)
    twice = jobs.increment_retry_count(user_id, created.job_id)
    assert once.retry_count == 1
    assert twice.retry_count == 2


def test_job_list_for_user_filters_by_status(conn: sqlite3.Connection) -> None:
    jobs = JobRepository(conn)
    user_id = unique_id()
    a = jobs.create(user_id, operation_id="op.a", params={}, queue="cpu")
    jobs.create(user_id, operation_id="op.b", params={}, queue="cpu")
    jobs.update_progress(user_id, a.job_id, status="succeeded", progress_percent=100)

    listed, _ = jobs.list_for_user(user_id, status="succeeded")
    assert [j.job_id for j in listed] == [a.job_id]


def test_job_events_append_and_list_in_order(conn: sqlite3.Connection) -> None:
    jobs = JobRepository(conn)
    events = JobEventRepository(conn)
    user_id = unique_id()
    job = jobs.create(user_id, operation_id="op.a", params={}, queue="cpu")

    events.append(user_id, job.job_id, stage="upload", message="uploading", percent=10)
    events.append(user_id, job.job_id, stage="quantize", message="quantizing", percent=60)
    events.append(user_id, job.job_id, stage="done", message="finished", percent=100)

    listed = events.list_for_job(user_id, job.job_id)
    assert [event.stage for event in listed] == ["upload", "quantize", "done"]
    assert all(event.ttl > 0 for event in listed)


# ------------------------------------------------------------------- cross-user isolation


def test_jobs_are_isolated_per_user(conn: sqlite3.Connection) -> None:
    jobs = JobRepository(conn)
    user_a, user_b = unique_id(), unique_id()
    job = jobs.create(user_a, operation_id="op.a", params={}, queue="cpu")

    with pytest.raises(NotFoundError):
        jobs.get(user_b, job.job_id)

    listed, _ = jobs.list_for_user(user_b)
    assert listed == []
