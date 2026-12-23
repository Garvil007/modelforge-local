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
from pathlib import Path
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse

_EXEMPT_PREFIXES = ("/health", "/_s3")


def _token_path(settings: Any) -> Path:
    return Path(settings.storage_root) / "agent.token"


_MIN_TOKEN_LENGTH = 32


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
        # Empty or truncated (e.g. a prior crash mid-write) — regenerate below
        # rather than pairing against a weak/unusable token.

    token = secrets.token_urlsafe(32)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        # Lost a create race to another process — use whatever it wrote.
        return path.read_text(encoding="utf-8").strip()
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(token)
    return token


class PairingMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: Any, *, settings: Any, token: str | None = None) -> None:
        super().__init__(app)
        self._settings = settings
        self._token = token if token is not None else load_or_create_pairing_token(settings)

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
