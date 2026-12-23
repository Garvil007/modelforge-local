"""Per-user and per-IP rate limiting for sensitive write endpoints (job creation,
uploads, Hugging Face import, Stripe checkout/portal session creation).

`RateLimitRepository` is an in-process counter (see
packages/db/src/modelforge_db/repositories/rate_limits.py) — the local agent is one
long-running process, so there's no cross-instance visibility problem to solve the
way the original AWS Lambda deployment needed DynamoDB for.

Each limited endpoint gets two independent checks: one keyed by user id and one keyed by
client IP. The IP check exists because a single user can only ever be caught by the user
check *after* authenticating; without it, one attacker could spin up many accounts (or
hit unauthenticated/public routes) and still flood the API from one network location.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request
from modelforge_db.records import UserRecord
from modelforge_db.repositories.rate_limits import RateLimitRepository

from .auth import current_user
from .errors import ApiError

_RATE_LIMITED_MESSAGE = "Too many requests. Please slow down and try again shortly."


def get_rate_limit_repository() -> RateLimitRepository:
    return RateLimitRepository()


def client_ip(request: Request) -> str:
    """Best-effort real client IP. The local agent has no reverse proxy in front of
    it in the common case — `request.client.host` (the fallback below) is usually
    exactly right, since the browser connects to `127.0.0.1` directly. The
    `X-Forwarded-For` path (trusting the *last* entry, since any earlier ones are
    client-controlled) is kept for anyone who does run this behind a local reverse
    proxy, but is not the common case any more now that there's no CloudFront/API
    Gateway in front of it (see docs/MIGRATION_PROGRESS.md)."""
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


def rate_limit(
    scope: str,
    *,
    user_limit: int,
    user_window_seconds: int,
    ip_limit: int,
    ip_window_seconds: int,
) -> object:
    """FastAPI dependency factory enforcing both limits for one endpoint. `scope` is a
    short, endpoint-specific string (e.g. "jobs.create") so different endpoints don't
    share a bucket."""

    def _check_rate_limit(
        request: Request,
        user: Annotated[UserRecord, Depends(current_user)],
        limiter: Annotated[RateLimitRepository, Depends(get_rate_limit_repository)],
    ) -> None:
        if not limiter.increment_and_check(
            f"ip:{scope}", client_ip(request), limit=ip_limit, window_seconds=ip_window_seconds
        ):
            raise ApiError(429, "rate_limited", _RATE_LIMITED_MESSAGE)
        if not limiter.increment_and_check(
            f"user:{scope}", user.user_id, limit=user_limit, window_seconds=user_window_seconds
        ):
            raise ApiError(429, "rate_limited", _RATE_LIMITED_MESSAGE)

    return Depends(_check_rate_limit)
