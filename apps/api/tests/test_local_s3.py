"""app/local_s3.py — the in-process S3-compatible shim. Path-safety (no escaping a
bucket's directory), multipart upload lifecycle, ranged reads, and the HMAC/session
-token credentials `app/s3_signing.py` requires on every HTTP route.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

os.environ.setdefault("MF_STORAGE_ROOT", tempfile.mkdtemp(prefix="modelforge-local-s3-tests-"))

from app import local_s3, s3_signing  # noqa: E402
from app.main import app  # noqa: E402

client = TestClient(app)


@pytest.fixture(autouse=True)
def _isolated_storage_root(monkeypatch: pytest.MonkeyPatch) -> None:
    root = tempfile.mkdtemp(prefix="modelforge-local-s3-test-")
    monkeypatch.setenv("MF_STORAGE_ROOT", root)


def _signed(
    method: str, bucket: str, key: str, *, upload_id: str = "", part_number: str = ""
) -> dict[str, str]:
    qs = s3_signing.sign_url(
        method, bucket, key, expires_in=60, upload_id=upload_id, part_number=part_number
    )
    exp, sig = (part.split("=", 1)[1] for part in qs.split("&"))
    return {"exp": exp, "sig": sig}


def _worker_header() -> dict[str, str]:
    return {s3_signing.WORKER_TOKEN_HEADER: s3_signing.load_or_create_shim_secret()}


def test_object_path_rejects_traversal_outside_bucket() -> None:
    with pytest.raises(HTTPException) as excinfo:
        local_s3._object_path("mf-uploads", "../../etc/passwd")
    assert excinfo.value.status_code == 400


def test_object_path_rejects_absolute_style_escape() -> None:
    with pytest.raises(HTTPException):
        local_s3._object_path("mf-uploads", "..%2f..%2fsecret")


def test_multipart_upload_lifecycle_via_http() -> None:
    bucket = "mf-uploads"
    key = "users/u1/models/m1/model.bin"

    r = client.post(
        f"/_s3/{bucket}/{key}", params={"uploads": "", **_signed("POST", bucket, key)}
    )
    assert r.status_code == 200
    upload_id = r.text.split("<UploadId>")[1].split("</UploadId>")[0]

    r = client.put(
        f"/_s3/{bucket}/{key}",
        params={
            "partNumber": 1,
            "uploadId": upload_id,
            **_signed("PUT", bucket, key, upload_id=upload_id, part_number="1"),
        },
        content=b"hello ",
    )
    assert r.status_code == 200
    r = client.put(
        f"/_s3/{bucket}/{key}",
        params={
            "partNumber": 2,
            "uploadId": upload_id,
            **_signed("PUT", bucket, key, upload_id=upload_id, part_number="2"),
        },
        content=b"world",
    )
    assert r.status_code == 200

    r = client.get(
        f"/_s3/{bucket}/{key}",
        params={"uploadId": upload_id, **_signed("GET", bucket, key, upload_id=upload_id)},
    )
    assert r.status_code == 200
    assert r.text.count("<Part>") == 2

    r = client.post(
        f"/_s3/{bucket}/{key}",
        params={"uploadId": upload_id, **_signed("POST", bucket, key, upload_id=upload_id)},
    )
    assert r.status_code == 200

    r = client.head(f"/_s3/{bucket}/{key}", params=_signed("HEAD", bucket, key))
    assert r.status_code == 200
    assert r.headers["content-length"] == "11"

    r = client.get(f"/_s3/{bucket}/{key}", params=_signed("GET", bucket, key))
    assert r.content == b"hello world"

    r = client.get(
        f"/_s3/{bucket}/{key}",
        params=_signed("GET", bucket, key),
        headers={"Range": "bytes=6-10"},
    )
    assert r.status_code == 206
    assert r.content == b"world"

    r = client.delete(f"/_s3/{bucket}/{key}", params=_signed("DELETE", bucket, key))
    assert r.status_code == 204
    r = client.head(f"/_s3/{bucket}/{key}", params=_signed("HEAD", bucket, key))
    assert r.status_code == 404


def test_multipart_dir_rejects_traversal_in_upload_id() -> None:
    with pytest.raises(HTTPException) as excinfo:
        local_s3._multipart_dir("mf-uploads", "../../etc")
    assert excinfo.value.status_code == 400


def test_multipart_dir_rejects_non_uuid_upload_id() -> None:
    with pytest.raises(HTTPException):
        local_s3._multipart_dir("mf-uploads", "not-a-uuid")


def test_bucket_root_rejects_dot_and_traversal_names() -> None:
    for bad_bucket in (".", "..", "a/b", "a/../b"):
        with pytest.raises(HTTPException):
            local_s3._bucket_root(bad_bucket)


def test_part_signature_cannot_be_replayed_for_a_different_part() -> None:
    bucket = "mf-uploads"
    key = "users/u1/models/m1/replay.bin"

    r = client.post(
        f"/_s3/{bucket}/{key}", params={"uploads": "", **_signed("POST", bucket, key)}
    )
    upload_id = r.text.split("<UploadId>")[1].split("</UploadId>")[0]

    part1_sig = _signed("PUT", bucket, key, upload_id=upload_id, part_number="1")
    r = client.put(
        f"/_s3/{bucket}/{key}",
        params={"partNumber": 2, "uploadId": upload_id, **part1_sig},
        content=b"stolen",
    )
    assert r.status_code == 403


def test_object_key_with_traversal_is_rejected_over_http() -> None:
    # No valid signature matches this path's bound key either way, so the credential
    # check (403) or FastAPI's own path normalization (400/404) rejects it first —
    # either way, it is never served.
    r = client.get("/_s3/mf-uploads/../../../etc/passwd", params=_signed("GET", "mf-uploads", ""))
    assert r.status_code in (400, 403, 404)


def test_get_without_credentials_is_rejected() -> None:
    bucket, key = "mf-uploads", "users/u1/models/m1/model.bin"
    r = client.get(f"/_s3/{bucket}/{key}")
    assert r.status_code == 403


def test_get_with_wrong_signature_is_rejected() -> None:
    bucket, key = "mf-uploads", "users/u1/models/m1/model.bin"
    r = client.get(f"/_s3/{bucket}/{key}", params={"exp": "9999999999", "sig": "not-a-real-signature"})
    assert r.status_code == 403


def test_get_with_expired_signature_is_rejected() -> None:
    bucket, key = "mf-uploads", "users/u1/models/m1/model.bin"
    secret = s3_signing.load_or_create_shim_secret()
    expired = 1  # 1970 — long past
    sig = s3_signing._signature(secret, "GET", bucket, key, expired)
    r = client.get(f"/_s3/{bucket}/{key}", params={"exp": str(expired), "sig": sig})
    assert r.status_code == 403


def test_get_with_signature_for_a_different_key_is_rejected() -> None:
    bucket, key = "mf-uploads", "users/u1/models/m1/model.bin"
    other_key_sig = _signed("GET", bucket, "users/u2/models/m2/model.bin")
    r = client.get(f"/_s3/{bucket}/{key}", params=other_key_sig)
    assert r.status_code == 403


def test_worker_session_token_header_is_accepted() -> None:
    bucket = "mf-uploads"
    key = "users/u1/models/m1/worker.bin"
    r = client.put(f"/_s3/{bucket}/{key}", headers=_worker_header(), content=b"data")
    assert r.status_code == 200
    r = client.get(f"/_s3/{bucket}/{key}", headers=_worker_header())
    assert r.content == b"data"


def test_wrong_worker_session_token_is_rejected() -> None:
    bucket, key = "mf-uploads", "users/u1/models/m1/model.bin"
    r = client.get(f"/_s3/{bucket}/{key}", headers={s3_signing.WORKER_TOKEN_HEADER: "not-the-secret"})
    assert r.status_code == 403
