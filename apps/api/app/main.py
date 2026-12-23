"""ModelForge local agent. A plain FastAPI app run via uvicorn (see `run_agent.py`) —
no Mangum/Lambda wrapper. `create_app()` is the same factory the AWS-era Mangum handler
used to wrap; it's kept AWS-agnostic on purpose so the app itself doesn't know which
way it's being run. See `docs/ARCHITECTURE.md`'s "Module-by-module replacement" table.

Billing/usage/Cognito are dropped from the local agent entirely (no accounts, no paid
plans — see docs/ARCHITECTURE.md); their router modules are kept (not deleted) for the
AWS deployment path."""

from __future__ import annotations

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from modelforge_db.records import UserRecord

from .auth import assert_local_auth_allowed, current_user
from .config import get_settings
from .errors import register_error_handlers
from .local_s3 import router as local_s3_router
from .middleware import MaxBodySizeMiddleware
from .pairing import PairingMiddleware, load_or_create_pairing_token
from .pna import PrivateNetworkAccessMiddleware
from .routers import catalog, datasets, jobs, models, system, uploads


def create_app() -> FastAPI:
    settings = get_settings()
    assert_local_auth_allowed(settings)  # fail at startup, not on the first request
    app = FastAPI(title=settings.app_name)
    register_error_handlers(app)
    app.add_middleware(MaxBodySizeMiddleware)
    # Generated (and printed, for a real `agent start`) at app-build time rather than on
    # the middleware's first request — a test or script that builds the app should be
    # able to read the token file immediately after `create_app()` returns.
    pairing_token = load_or_create_pairing_token(settings)
    app.state.pairing_token = pairing_token
    app.add_middleware(PairingMiddleware, settings=settings, token=pairing_token)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    # Must wrap (run after) CORSMiddleware in the ASGI stack so its header also lands on
    # CORSMiddleware's own preflight responses — see pna.py's module docstring.
    app.add_middleware(PrivateNetworkAccessMiddleware)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/me")
    async def me(user: UserRecord = Depends(current_user)) -> dict[str, str]:  # noqa: B008
        return {"userId": user.user_id, "email": user.email}

    app.include_router(uploads.router)
    app.include_router(models.router)
    app.include_router(datasets.router)
    app.include_router(catalog.router)
    app.include_router(jobs.router)
    app.include_router(system.router)
    # Mounted, not included: `local_s3_router`'s path params are S3 bucket/key shapes
    # (e.g. `/{bucket}/{key:path}`), not agent API routes — keeping it under its own
    # path prefix avoids any ambiguity with the routers above.
    app.include_router(local_s3_router, prefix="/_s3", include_in_schema=False)

    return app


app = create_app()
