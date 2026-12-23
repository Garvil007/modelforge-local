"""HMAC credentials for the local S3-compatible shim's HTTP surface (`app/local_s3.py`).

`app/pairing.py`'s bearer token can't be carried by two of `/_s3/*`'s real callers:
browser presigned URLs (just a URL, no custom header slot) and the worker
subprocess's own unmodified `boto3` calls (see `app/dispatch.py`'s module docstring —
every op in `workers/ops/*.py` builds a bare `boto3.client("s3", ...)` with no code
this migration is allowed to touch). That is why `/_s3/*` is exempt from
`PairingMiddleware` — and why it needs its own, narrower credential instead of none.

Two mechanisms, one shared secret (persisted under the storage root with `0600`
permissions, like the pairing token):

- **Worker subprocess**: `app/dispatch.py::env_for_agent` sets `AWS_SESSION_TOKEN` to
  this secret. `boto3`'s default credential chain reads that env var on its own —
  zero changes needed in `workers/ops/*.py` — and sends it verbatim as the
  `X-Amz-Security-Token` header on every S3 request, signature or not. We only read
  that header's value here; we do not verify the SigV4 signature itself (see
  `local_s3.py`'s module docstring).
- **Browser presigned URLs**: `sign_url` appends a short-lived `exp`/`sig` query pair
  (HMAC-SHA256 over method+bucket+key+expiry) instead, since a long-lived static
  secret should never be embedded in a URL that a browser history, proxy log, or
  extension might retain.

Still scoped to "same machine" trust, same as the rest of `/_s3/*`: this stops an
unrelated local process from reading/writing stored files through the shim without
either credential — it is not a general-purpose auth system and doesn't need to be,
since the shim only ever binds to `127.0.0.1` (see `docs/LOCAL_AGENT_SECURITY.md`)."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import stat
import tempfile
import time
from pathlib import Path

from fastapi import HTTPException, Request

WORKER_TOKEN_HEADER = "x-amz-security-token"


def _storage_root() -> Path:
    root = Path(os.environ.get("MF_STORAGE_ROOT", str(Path.home() / ".modelforge")))
    root.mkdir(parents=True, exist_ok=True)
    return root


def _secret_path() -> Path:
    return _storage_root() / "s3_shim.key"


_MIN_SECRET_LENGTH = 32


def _atomic_write_0600(path: Path, value: str) -> None:
    """Write `value` to `path` via a same-directory temp file + `os.replace` — the
    replace is atomic, so a concurrent reader never observes a partially-written or
    empty file, and this works whether or not `path` already exists (unlike
    `O_CREAT|O_EXCL`, which fails if `path` exists even when its contents are
    invalid and need replacing)."""
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(value)
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def load_or_create_shim_secret() -> str:
    path = _secret_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, stat.S_IRWXU)
    except OSError:
        pass

    if path.exists():
        existing = path.read_text(encoding="utf-8").strip()
        if len(existing) >= _MIN_SECRET_LENGTH:
            return existing
        # Empty or truncated (e.g. a prior crash mid-write) — fall through and
        # atomically replace it; never sign with a weak/unusable secret.

    _atomic_write_0600(path, secrets.token_urlsafe(32))
    # Re-read rather than trusting the in-memory value: under a concurrent call
    # from another process, this read reflects whichever write actually landed
    # last, so every caller stays consistent with what's on disk.
    existing = path.read_text(encoding="utf-8").strip()
    if len(existing) < _MIN_SECRET_LENGTH:
        raise RuntimeError(f"failed to persist a valid S3 shim secret at {path}")
    return existing


def _signature(
    secret: str,
    method: str,
    bucket: str,
    key: str,
    exp: int,
    *,
    upload_id: str = "",
    part_number: str = "",
) -> str:
    message = f"{method.upper()}\n{bucket}\n{key}\n{exp}\n{upload_id}\n{part_number}".encode()
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def sign_url(
    method: str,
    bucket: str,
    key: str,
    *,
    expires_in: int,
    upload_id: str = "",
    part_number: str = "",
) -> str:
    """Query string (`exp=...&sig=...`) to append to a `/_s3/<bucket>/<key>` URL so it
    can be verified by `verify_request` without any other credential. Pass
    `upload_id`/`part_number` for a multipart part PUT so the signature is bound to
    that exact part and can't be replayed against a different one."""
    secret = load_or_create_shim_secret()
    exp = int(time.time()) + max(1, expires_in)
    sig = _signature(secret, method, bucket, key, exp, upload_id=upload_id, part_number=part_number)
    return f"exp={exp}&sig={sig}"


def verify_request(request: Request, *, method: str, bucket: str, key: str) -> None:
    """Raises 403 unless the request carries either the worker subprocess's session
    token header or a valid, unexpired HMAC query signature for this exact
    (method, bucket, key[, uploadId, partNumber])."""
    secret = load_or_create_shim_secret()
    if len(secret) < _MIN_SECRET_LENGTH:
        # load_or_create_shim_secret() never returns a short value — this is a
        # belt-and-suspenders check so a bug there fails closed (403) instead of
        # comparing against a weak/empty secret.
        raise HTTPException(500, "S3 shim secret not configured")

    header = request.headers.get(WORKER_TOKEN_HEADER, "")
    if header and hmac.compare_digest(header, secret):
        return

    exp_raw = request.query_params.get("exp")
    sig = request.query_params.get("sig")
    if exp_raw and sig:
        try:
            exp = int(exp_raw)
        except ValueError:
            exp = 0
        if exp >= int(time.time()):
            upload_id = request.query_params.get("uploadId", "")
            part_number = request.query_params.get("partNumber", "")
            expected = _signature(
                secret, method, bucket, key, exp, upload_id=upload_id, part_number=part_number
            )
            if hmac.compare_digest(expected, sig):
                return

    raise HTTPException(403, "missing or invalid S3 shim credentials")


__all__ = ["WORKER_TOKEN_HEADER", "load_or_create_shim_secret", "sign_url", "verify_request"]
