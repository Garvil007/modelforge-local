"""A minimal, local-only S3-compatible HTTP surface.

Why this exists: every op in `workers/ops/*.py`, `workers/core/s3_reader.py`, and
`app/services.py`'s `StorageService` talks to "S3" through a real `boto3` S3 client
(`download_file`, `upload_file`, `get_object` with `Range`, multipart upload, presigned
URLs). Reimplementing all of that call-site logic against a different local-filesystem
API would mean touching ~15 files, including every worker op (see
`docs/MIGRATION_PROGRESS.md`'s "do not touch workers/ops" goal).

Instead, this module implements just enough of the S3 REST API for `boto3` to keep
working unmodified when pointed at it via `endpoint_url` (see `app/aws.py`): multipart
upload (create/upload_part/list_parts/complete/abort), `head_object`, ranged
`get_object`, `put_object`/`download_file`/`upload_file` (which boto3 implements as
plain GET/PUT), and `delete_object`. A "bucket" is a subdirectory under the agent's
configured storage root; a "key" is a relative path within it, always resolved and
checked to stay inside that directory (no `../` escape) before any filesystem access —
same rule as the zip-slip-safe extractor already used elsewhere in this codebase
(`workers/core/datasets/base.py`).

This server does **not** verify SigV4 signatures. It does, however, require one of
the two narrower credentials `app/s3_signing.py` implements on every HTTP route below
(the worker subprocess's `X-Amz-Security-Token` header, or a signed `exp`/`sig` query
pair for browser presigned URLs) — see that module's docstring. That's scoped to
"same machine" trust, same as everything else here: it stops an unrelated local
process from touching stored files through this shim, not a network-facing security
boundary, which is why binding to `127.0.0.1` (see `docs/LOCAL_AGENT_SECURITY.md`)
still matters regardless.
"""

from __future__ import annotations

import json
import re
import shutil
import uuid
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from fastapi import APIRouter, HTTPException, Request, Response

from . import s3_signing

router = APIRouter()

_KEY_RE = re.compile(r"^[A-Za-z0-9._/\-]+$")
_BUCKET_RE = re.compile(r"^[A-Za-z0-9\-]+$")
_UPLOAD_ID_RE = re.compile(r"^[0-9a-f]{32}$")


def _storage_root() -> Path:
    import os

    root = Path(os.environ.get("MF_STORAGE_ROOT", str(Path.home() / ".modelforge")))
    root.mkdir(parents=True, exist_ok=True)
    return root


def _bucket_root(bucket: str) -> Path:
    # No "." / ".." / "/" allowed at all — a bucket is one flat directory name.
    if not _BUCKET_RE.match(bucket):
        raise HTTPException(400, "invalid bucket name")
    root = (_storage_root() / "s3" / bucket).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _object_path(bucket: str, key: str) -> Path:
    """Resolve `key` under the bucket's root; reject anything that would escape it."""
    if not key or not _KEY_RE.match(key):
        raise HTTPException(400, "invalid object key")
    root = _bucket_root(bucket)
    candidate = (root / key).resolve()
    if candidate != root and root not in candidate.parents:
        raise HTTPException(400, "object key escapes its bucket")
    return candidate


def _multipart_dir(bucket: str, upload_id: str) -> Path:
    if not _UPLOAD_ID_RE.match(upload_id):
        raise HTTPException(400, "invalid upload id")
    base = (_bucket_root(bucket) / ".multipart").resolve()
    candidate = (base / upload_id).resolve()
    if candidate.parent != base:
        raise HTTPException(400, "invalid upload id")
    return candidate


def _part_path(multipart_dir: Path, part_number: int) -> Path:
    return multipart_dir / f"part-{part_number:05d}"


def _etag_for(path: Path) -> str:
    import hashlib

    digest = hashlib.md5(usedforsecurity=False)  # noqa: S324 — ETag, not a security hash
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return f'"{digest.hexdigest()}"'


def create_multipart_upload_local(bucket: str, key: str) -> str:
    """In-process equivalent of `POST /{bucket}/{key}?uploads` — used by
    `StorageService` (same process as the agent) so its own server-side orchestration
    never has to round-trip through real HTTP/boto3 just to talk to code running in
    the same Python process. The HTTP route below exists for callers that *aren't* in
    this process: the browser (presigned part PUTs) and the worker subprocess."""
    _object_path(bucket, key)
    upload_id = uuid.uuid4().hex
    multipart_dir = _multipart_dir(bucket, upload_id)
    multipart_dir.mkdir(parents=True, exist_ok=True)
    (multipart_dir / "key.txt").write_text(key, encoding="utf-8")
    return upload_id


def list_parts_local(bucket: str, upload_id: str) -> list[dict[str, Any]]:
    multipart_dir = _multipart_dir(bucket, upload_id)
    if not multipart_dir.exists():
        raise HTTPException(404, "no such multipart upload")
    items = []
    for part_path in sorted(multipart_dir.glob("part-*")):
        items.append(
            {
                "PartNumber": int(part_path.name.removeprefix("part-")),
                "ETag": _etag_for(part_path),
                "Size": part_path.stat().st_size,
            }
        )
    return items


def complete_multipart_upload_local(bucket: str, upload_id: str, key: str) -> int:
    multipart_dir = _multipart_dir(bucket, upload_id)
    if not multipart_dir.exists():
        raise HTTPException(404, "no such multipart upload")
    final_path = _object_path(bucket, key)
    final_path.parent.mkdir(parents=True, exist_ok=True)
    parts = sorted(multipart_dir.glob("part-*"))
    with final_path.open("wb") as out:
        for part_path in parts:
            out.write(part_path.read_bytes())
    shutil.rmtree(multipart_dir, ignore_errors=True)
    return final_path.stat().st_size


def abort_multipart_upload_local(bucket: str, upload_id: str) -> None:
    shutil.rmtree(_multipart_dir(bucket, upload_id), ignore_errors=True)


def head_object_local(bucket: str, key: str) -> int:
    path = _object_path(bucket, key)
    if not path.is_file():
        raise HTTPException(404, "no such key")
    return path.stat().st_size


def delete_object_local(bucket: str, key: str) -> None:
    _object_path(bucket, key).unlink(missing_ok=True)


@router.post("/{bucket}/{key:path}")
async def post_object(bucket: str, key: str, request: Request) -> Response:
    s3_signing.verify_request(request, method="POST", bucket=bucket, key=key)
    query = request.query_params
    if "uploads" in query:
        return await _create_multipart_upload(bucket, key)
    upload_id = query.get("uploadId")
    if upload_id:
        return await _complete_multipart_upload(bucket, key, upload_id, request)
    raise HTTPException(400, "unsupported POST on this endpoint")


async def _create_multipart_upload(bucket: str, key: str) -> Response:
    _object_path(bucket, key)  # validates the key even though we don't write it yet
    upload_id = uuid.uuid4().hex
    multipart_dir = _multipart_dir(bucket, upload_id)
    multipart_dir.mkdir(parents=True, exist_ok=True)
    (multipart_dir / "key.txt").write_text(key, encoding="utf-8")
    body = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<InitiateMultipartUploadResult>"
        f"<Bucket>{xml_escape(bucket)}</Bucket>"
        f"<Key>{xml_escape(key)}</Key>"
        f"<UploadId>{upload_id}</UploadId>"
        "</InitiateMultipartUploadResult>"
    )
    return Response(content=body, media_type="application/xml")


@router.put("/{bucket}/{key:path}")
async def put_object(bucket: str, key: str, request: Request) -> Response:
    s3_signing.verify_request(request, method="PUT", bucket=bucket, key=key)
    query = request.query_params
    part_number = query.get("partNumber")
    upload_id = query.get("uploadId")
    body = await request.body()
    if part_number is not None and upload_id is not None:
        multipart_dir = _multipart_dir(bucket, upload_id)
        if not multipart_dir.exists():
            raise HTTPException(404, "no such multipart upload")
        part_path = _part_path(multipart_dir, int(part_number))
        part_path.write_bytes(body)
        return Response(status_code=200, headers={"ETag": _etag_for(part_path)})

    # Plain put_object (boto3's upload_file/put_object for a small object).
    path = _object_path(bucket, key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    return Response(status_code=200, headers={"ETag": _etag_for(path)})


@router.get("/{bucket}/{key:path}")
async def get_object_or_list_parts(bucket: str, key: str, request: Request) -> Response:
    s3_signing.verify_request(request, method="GET", bucket=bucket, key=key)
    query = request.query_params
    upload_id = query.get("uploadId")
    if upload_id is not None:
        return await _list_parts(bucket, upload_id)
    return await _get_object(bucket, key, request)


async def _list_parts(bucket: str, upload_id: str) -> Response:
    multipart_dir = _multipart_dir(bucket, upload_id)
    if not multipart_dir.exists():
        raise HTTPException(404, "no such multipart upload")
    parts = sorted(p for p in multipart_dir.glob("part-*"))
    items = []
    for part_path in parts:
        part_number = int(part_path.name.removeprefix("part-"))
        items.append(
            f"<Part><PartNumber>{part_number}</PartNumber>"
            f"<ETag>{_etag_for(part_path)}</ETag>"
            f"<Size>{part_path.stat().st_size}</Size></Part>"
        )
    body = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f"<ListPartsResult><IsTruncated>false</IsTruncated>{''.join(items)}</ListPartsResult>"
    )
    return Response(content=body, media_type="application/xml")


async def _get_object(bucket: str, key: str, request: Request) -> Response:
    path = _object_path(bucket, key)
    if not path.is_file():
        raise HTTPException(404, "no such key")
    size = path.stat().st_size
    range_header = request.headers.get("range")
    if range_header:
        match = re.match(r"bytes=(\d+)-(\d+)?", range_header)
        if not match:
            raise HTTPException(400, "invalid range header")
        start = int(match.group(1))
        end = int(match.group(2)) if match.group(2) else size - 1
        end = min(end, size - 1)
        with path.open("rb") as handle:
            handle.seek(start)
            data = handle.read(end - start + 1)
        return Response(
            content=data,
            status_code=206,
            media_type="application/octet-stream",
            headers={
                "Content-Range": f"bytes {start}-{end}/{size}",
                "Content-Length": str(len(data)),
            },
        )
    return Response(
        content=path.read_bytes(),
        media_type="application/octet-stream",
        headers={"Content-Length": str(size)},
    )


@router.head("/{bucket}/{key:path}")
async def head_object(bucket: str, key: str, request: Request) -> Response:
    s3_signing.verify_request(request, method="HEAD", bucket=bucket, key=key)
    path = _object_path(bucket, key)
    if not path.is_file():
        raise HTTPException(404, "no such key")
    return Response(status_code=200, headers={"Content-Length": str(path.stat().st_size)})


@router.delete("/{bucket}/{key:path}")
async def delete_object_or_abort(bucket: str, key: str, request: Request) -> Response:
    s3_signing.verify_request(request, method="DELETE", bucket=bucket, key=key)
    upload_id = request.query_params.get("uploadId")
    if upload_id is not None:
        shutil.rmtree(_multipart_dir(bucket, upload_id), ignore_errors=True)
        return Response(status_code=204)
    path = _object_path(bucket, key)
    path.unlink(missing_ok=True)
    return Response(status_code=204)


async def _complete_multipart_upload(
    bucket: str, key: str, upload_id: str, request: Request
) -> Response:
    multipart_dir = _multipart_dir(bucket, upload_id)
    if not multipart_dir.exists():
        raise HTTPException(404, "no such multipart upload")
    await request.body()  # the <CompleteMultipartUpload> part list; we trust our own disk state

    final_path = _object_path(bucket, key)
    final_path.parent.mkdir(parents=True, exist_ok=True)
    parts = sorted(multipart_dir.glob("part-*"))
    with final_path.open("wb") as out:
        for part_path in parts:
            out.write(part_path.read_bytes())
    shutil.rmtree(multipart_dir, ignore_errors=True)

    body = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<CompleteMultipartUploadResult>"
        f"<Bucket>{xml_escape(bucket)}</Bucket>"
        f"<Key>{xml_escape(key)}</Key>"
        f"<ETag>{_etag_for(final_path)}</ETag>"
        "</CompleteMultipartUploadResult>"
    )
    return Response(content=body, media_type="application/xml")


def tagging_metadata(bucket: str, key: str) -> dict[str, Any]:
    """Not part of the HTTP surface — a small helper tests use to assert a key landed
    where expected, without reaching into bucket internals from the test module."""
    path = _object_path(bucket, key)
    return {"exists": path.is_file(), "size": path.stat().st_size if path.is_file() else None}


__all__ = ["router", "tagging_metadata"]
