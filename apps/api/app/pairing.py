"""Pairing-token auth: the narrow mechanism that answers "is this frontend allowed to
talk to this agent" — not a user-identity system (there is exactly one local user; see
`auth.py`'s `current_user`).

On first run the agent generates a token, persists it under the storage root with
`0600` permissions, and prints it once so the user can enter it into the web UI's
"connect to local agent" screen. Every request after that must carry
`Authorization: Bearer <token>`, except the small set of routes a disconnected
frontend needs to probe before pairing even happens (`/health`) and the local
S3-compatible shim (`/_s3/*`), which workers and presigned-URL uploads hit directly
and can't carry this header — see `app/s3_signing.py` for the narrower credential
that path uses instead.
"""

from __future__ import annotations

import hmac
import os
import secrets
import stat
import tempfile
from pathlib import Path
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse

_EXEMPT_PREFIXES = ("/health", "/_s3")


def _token_path(settings: Any) -> Path:
    return Path(settings.storage_root) / "agent.token"


_MIN_TOKEN_LENGTH = 32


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


def load_or_create_pairing_token(settings: Any) -> str:
    path = _token_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, stat.S_IRWXU)
    except OSError:
        pass

    if path.exists():
        existing = path.read_text(encoding="utf-8").strip()
        if len(existing) >= _MIN_TOKEN_LENGTH:
            return existing
        # Empty or truncated (e.g. a prior crash mid-write) — fall through and
        # atomically replace it; never pair against a weak/unusable token.

    _atomic_write_0600(path, secrets.token_urlsafe(32))
    # Re-read rather than trusting the in-memory value: under a concurrent call
    # from another process, this read reflects whichever write actually landed
    # last, so every caller stays consistent with what's on disk.
    existing = path.read_text(encoding="utf-8").strip()
    if len(existing) < _MIN_TOKEN_LENGTH:
        raise RuntimeError(f"failed to persist a valid pairing token at {path}")
    return existing


class PairingMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: Any, *, settings: Any, token: str | None = None) -> None:
        super().__init__(app)
        self._settings = settings
        self._token = token if token is not None else load_or_create_pairing_token(settings)
        if len(self._token) < _MIN_TOKEN_LENGTH:
            # load_or_create_pairing_token() never returns a short value, and an
            # explicitly passed-in token is test-only — this is a belt-and-suspenders
            # check so a bug (or a bad test fixture) fails closed at startup instead
            # of running with a weak/empty token `hmac.compare_digest` could match
            # against an attacker-supplied empty-ish header.
            raise RuntimeError("pairing token is missing or too short")

    @property
    def token(self) -> str:
        return self._token

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Any:
        if (
            request.method == "OPTIONS"
            or self._settings.disable_pairing
            or any(request.url.path.startswith(prefix) for prefix in _EXEMPT_PREFIXES)
        ):
            return await call_next(request)

        header = request.headers.get("authorization", "")
        expected = f"Bearer {self._token}"
        if not hmac.compare_digest(header, expected):
            return JSONResponse(
                status_code=401,
                content={"code": "agent_not_paired", "message": "Pair this frontend with the local agent first."},
            )
        return await call_next(request)
