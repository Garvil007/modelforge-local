"""Local job dispatch: runs a conversion/compression job as a real worker subprocess
on the user's own machine, instead of publishing an SQS message for AWS Batch to pick
up.

`workers/core/runner.py` already has a one-shot entrypoint for exactly this shape —
built originally for AWS Batch, whose container command passes the SQS message body as
`sys.argv[1]` (see that module's `__main__` block). Reusing it here means zero changes
to `workers/core/runner.py`, `consumer.py`, or any op in `workers/ops/*.py`: this
module only decides *how* that already-existing one-shot mode gets invoked locally.

A real subprocess (not an in-process thread) on the workers package's own virtualenv
is deliberate: op modules import heavy, sometimes GPL/AGPL-adjacent ML frameworks
(torch, tensorflow) that the agent process itself has no business depending on, and a
crashing op (a bad model file, an OOM) should not be able to take the agent's own HTTP
server down with it.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

_IS_WINDOWS = os.name == "nt"
# Group the worker subprocess under its own process group/session so a timeout can
# kill the whole tree (a stuck download spawned by the op, not just its direct
# child), not just the one PID `Popen` returned.
_GROUP_KWARGS: dict[str, Any] = (
    {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    if _IS_WINDOWS
    else {"start_new_session": True}
)


def _kill_process_tree(process: "subprocess.Popen[bytes]") -> None:
    if _IS_WINDOWS:
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(process.pid)],
            check=False,
            capture_output=True,
        )
    else:
        import signal

        try:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait()

from . import s3_signing

_WORKERS_DIR = (Path(__file__).resolve().parents[3] / "workers").resolve()

# A hung or runaway op (stuck download, an infinite loop in a bad model file) would
# otherwise hold a dispatcher semaphore slot forever — bounded by a total wall-clock
# timeout instead, past which the subprocess is killed outright.
_DEFAULT_JOB_TIMEOUT_SECONDS = 6 * 60 * 60


def _job_timeout_seconds() -> float:
    override = os.environ.get("MF_JOB_TIMEOUT_SECONDS")
    return float(override) if override else _DEFAULT_JOB_TIMEOUT_SECONDS


def _job_log_path(env: dict[str, str], job_id: str) -> Path:
    storage_root = Path(env.get("MF_STORAGE_ROOT", str(Path.home() / ".modelforge")))
    log_dir = storage_root / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    return log_dir / f"{job_id}.log"


def _workers_python() -> str:
    override = os.environ.get("MF_WORKERS_PYTHON")
    if override:
        return override
    venv_python = _WORKERS_DIR / ".venv" / (
        "Scripts/python.exe" if os.name == "nt" else "bin/python"
    )
    if venv_python.exists():
        return str(venv_python)
    return sys.executable  # fall back to the agent's own interpreter (e.g. in CI)


class LocalDispatcher:
    """Fire-and-forget subprocess dispatch, bounded by a max-concurrency semaphore so
    a burst of job creations can't spawn unbounded worker processes. Each job's own
    `JobRecord.status` (queued -> running -> succeeded/failed) is the source of truth
    for the frontend; this class only decides when to start the subprocess."""

    def __init__(self, max_concurrent: int = 2) -> None:
        self._semaphore = threading.Semaphore(max_concurrent)
        self._lock = threading.Lock()
        self._processes: dict[str, subprocess.Popen[bytes]] = {}

    def dispatch(self, job_id: str, message: str, *, env_overrides: dict[str, str]) -> None:
        thread = threading.Thread(
            target=self._run, args=(job_id, message, env_overrides), daemon=True
        )
        thread.start()

    def _run(self, job_id: str, message: str, env_overrides: dict[str, str]) -> None:
        with self._semaphore:
            env = {**os.environ, **env_overrides}
            log_path = _job_log_path(env, job_id)
            process = None
            try:
                with open(log_path, "wb") as log_file:
                    process = subprocess.Popen(  # noqa: S603 — fixed argv, no shell, no user-controlled command
                        [_workers_python(), "-m", "core.runner", message],
                        cwd=str(_WORKERS_DIR),
                        env=env,
                        stdout=log_file,
                        stderr=subprocess.STDOUT,
                        **_GROUP_KWARGS,
                    )
                    with self._lock:
                        self._processes[job_id] = process
                    try:
                        process.wait(timeout=_job_timeout_seconds())
                    except subprocess.TimeoutExpired:
                        _kill_process_tree(process)
            finally:
                with self._lock:
                    self._processes.pop(job_id, None)

    def is_running(self, job_id: str) -> bool:
        with self._lock:
            return job_id in self._processes

    def dispatch_system_job(self, message: str, *, env_overrides: dict[str, str]) -> None:
        """detect_format/import_hf — not a compression/conversion job, so it doesn't go
        through `core.runner`'s one-shot mode (which assumes a `JobMessage`, not a
        `SystemJobMessage`). Calls `core.consumer.handle_message` directly instead —
        the same function the SQS poll loop in `consumer.run_forever` calls, just
        invoked once via `-c` instead of waiting on a queue."""
        thread = threading.Thread(
            target=self._run_system, args=(message, env_overrides), daemon=True
        )
        thread.start()

    def _run_system(self, message: str, env_overrides: dict[str, str]) -> None:
        with self._semaphore:
            env = {**os.environ, **env_overrides}
            log_path = _job_log_path(env, f"system-{id(message):x}")
            with open(log_path, "wb") as log_file:
                process = subprocess.Popen(  # noqa: S603 — fixed argv, no shell, no user-controlled command
                    [
                        _workers_python(),
                        "-c",
                        "import sys\nfrom core import consumer\n"
                        "consumer.handle_message(sys.argv[1])\n",
                        message,
                    ],
                    cwd=str(_WORKERS_DIR),
                    env=env,
                    stdout=log_file,
                    stderr=subprocess.STDOUT,
                    **_GROUP_KWARGS,
                )
                try:
                    process.wait(timeout=_job_timeout_seconds())
                except subprocess.TimeoutExpired:
                    _kill_process_tree(process)


_dispatcher: LocalDispatcher | None = None


def get_dispatcher() -> LocalDispatcher:
    global _dispatcher
    if _dispatcher is None:
        _dispatcher = LocalDispatcher()
    return _dispatcher


def env_for_agent(settings: Any) -> dict[str, str]:
    """Environment the worker subprocess needs to reach the same SQLite DB and local S3
    shim as the agent that spawned it.

    `AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY`: every op module builds its own bare
    `boto3.client("s3", endpoint_url=...)` with no explicit credentials (see e.g.
    `workers/ops/fp_cast.py::_s3_client`), relying on boto3's normal credential chain.
    The local shim (`app/local_s3.py`) never checks them, but boto3 still refuses to
    *sign* a request with no credentials at all, so dummy ones are required even though
    nothing on the receiving end reads them.

    `AWS_SESSION_TOKEN`: this one *is* read on the receiving end (`app/s3_signing.py`).
    boto3's default credential chain picks up a session token from this env var with
    zero code changes in `workers/ops/*.py`, and sends it verbatim as the
    `X-Amz-Security-Token` header on every S3 request the worker makes — which is how
    the shim tells a legitimate worker subprocess apart from an arbitrary local
    process, without us needing to verify SigV4 signatures ourselves.
    """
    return {
        "MF_STORAGE_ROOT": settings.storage_root,
        "MF_AWS_ENDPOINT_URL": settings.aws_endpoint_url,
        "MF_AWS_REGION": settings.aws_region,
        "MF_UPLOADS_BUCKET": settings.uploads_bucket,
        "MF_RESULTS_BUCKET": settings.results_bucket,
        "AWS_ACCESS_KEY_ID": "local",
        "AWS_SECRET_ACCESS_KEY": "local",
        "AWS_SESSION_TOKEN": s3_signing.load_or_create_shim_secret(),
    }
