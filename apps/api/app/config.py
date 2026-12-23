"""App settings, loaded from env vars / .env with safe local-agent defaults.

As of the local-first migration (see docs/ARCHITECTURE.md), this process runs as the
user's own local agent, not a Lambda: `auth_mode`/`environment` default to the local,
no-cloud-account path, and `aws_endpoint_url` defaults to this same process's own
in-process S3-compatible shim (`app/local_s3.py`) rather than a real AWS endpoint or
LocalStack. The Cognito/queue-URL/presign-expiry fields are kept (not deleted — see
root CLAUDE.md) for the AWS deployment path until it's fully retired."""

from __future__ import annotations

import os
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MF_", env_file=".env", extra="ignore")

    app_name: str = "ModelForge Agent"
    environment: str = "local"

    # Cognito — values come from the AuthStack's CfnOutputs (see infra/stacks/auth_stack.py).
    # Unused by the local agent (auth_mode defaults to "local"); kept for the AWS path.
    cognito_user_pool_id: str = ""
    cognito_region: str = "us-east-1"
    cognito_client_id: str = ""

    auth_mode: str = "local"  # "local" bypasses Cognito — see auth.py's hard-fail guard.
    local_dev_user_id: str = "local-dev-user"
    local_dev_user_email: str = "dev@localhost"
    local_dev_plan: str = "free"

    # The agent's own address and the in-process S3-compatible shim it exposes for
    # workers/StorageService to read/write local files through the unmodified boto3
    # call sites (see app/local_s3.py's module docstring for why).
    agent_port: int = 8420
    agent_host: str = "127.0.0.1"
    storage_root: str = str(Path.home() / ".modelforge")
    aws_region: str = "us-east-1"
    aws_endpoint_url: str = ""  # computed from agent_port if unset — see model_post_init
    s3_public_endpoint_url: str = ""
    uploads_bucket: str = "mf-uploads"
    results_bucket: str = "mf-results"
    system_jobs_queue_url: str = ""
    cpu_jobs_queue_url: str = ""
    gpu_jobs_queue_url: str = ""

    # Frontend origins allowed to talk to this agent over CORS — the public Vercel
    # deployment plus local dev servers. No wildcard (see docs/LOCAL_AGENT_SECURITY.md).
    allowed_origins: list[str] = [
        "http://localhost:5173",
        "http://localhost:4173",
    ]

    # Test-only escape hatch for the pairing-token requirement (see app/pairing.py) —
    # router tests build many fake dependency graphs and shouldn't all need to thread a
    # real token through every TestClient call. Only ever set by apps/api/tests/conftest.py;
    # guarded the same way auth_mode="local" is, so it can't accidentally apply outside
    # a developer's own machine/CI.
    disable_pairing: bool = False

    # Upload part URLs need to stay valid long enough for a slow connection to push a
    # large model through all its parts, but 6h was needlessly generous for how long a
    # leaked URL (logged by a proxy, cached by a browser extension, etc.) would stay
    # exploitable; 2h is still comfortable headroom for a multi-GB upload.
    presign_expiry_seconds: int = 2 * 3600
    download_presign_expiry_seconds: int = 300
    upload_part_size_bytes: int = 100 * 1024 * 1024
    hf_timeout_seconds: float = 15.0
    hf_token_kms_key_id: str = "alias/modelforge-hf-tokens"

    # Stripe/billing — unused by the local agent (no accounts, no paid plans; see
    # docs/ARCHITECTURE.md's billing row). Kept for the AWS path until it's removed.
    stripe_price_lookup_key_pro: str = "modelforge_pro_monthly"
    web_base_url: str = "http://localhost:5173"

    def model_post_init(self, __context: object) -> None:
        if not self.aws_endpoint_url:
            self.aws_endpoint_url = f"http://{self.agent_host}:{self.agent_port}/_s3"
        # packages/db's DynamoDB-backed repositories (datasets, rate_limits, usage,
        # billing_events — not yet migrated to SQLite) read MF_AWS_ENDPOINT_URL
        # straight from os.environ (see packages/db/src/modelforge_db/client.py),
        # not from this Settings object. Without this, any of those still-mounted
        # code paths (datasets router, rate_limit() on uploads/jobs/models) that run
        # in *this* process — as opposed to the worker subprocess, which already
        # gets the same env var from app/dispatch.py's env_for_agent — would fall
        # through to boto3's default credential/endpoint resolution and silently
        # target a real AWS account instead of erroring or using the local shim.
        # Setting it here, once, for the agent's own process closes that gap.
        os.environ.setdefault("MF_AWS_ENDPOINT_URL", self.aws_endpoint_url)
        os.environ.setdefault("MF_AWS_REGION", self.aws_region)
        os.environ.setdefault("AWS_ACCESS_KEY_ID", "local")
        os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "local")


def get_settings() -> Settings:
    return Settings()
