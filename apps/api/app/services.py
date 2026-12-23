"""Upload policy, S3 storage wrapper, SQS enqueue, and ModelRecord->API serialization.

One module for Day 9's small set of cohesive helpers (all exist only to support the
uploads/models routers) rather than a deep services/ package — see coding-style.md on not
splitting before the repetition/complexity is real.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Literal

from modelforge_catalog import OPERATIONS, stages_for_operation
from modelforge_catalog.plans import PlanLimits, limits_for
from modelforge_catalog.system_jobs import SystemJobKind
from modelforge_catalog.system_jobs import build_message as build_system_job_message
from modelforge_catalog.uploads import classify_extension
from modelforge_db.records import DatasetRecord, JobEventRecord, JobRecord, ModelRecord

from . import local_s3, s3_signing
from .config import Settings
from .dispatch import env_for_agent, get_dispatcher

_OPERATIONS_BY_ID = {op.id: op for op in OPERATIONS}

MIN_S3_PART_BYTES = 5 * 1024 * 1024
MAX_S3_PARTS = 10_000
_UNSAFE_CHARS = re.compile(r"[^A-Za-z0-9._-]")


class FileTooLargeError(ValueError):
    def __init__(self, limit_bytes: int) -> None:
        super().__init__(f"file exceeds the plan limit of {limit_bytes} bytes")
        self.limit_bytes = limit_bytes


def sanitize_filename(filename: str) -> str:
    """Basename only, normalized, control chars and anything outside [A-Za-z0-9._-]
    replaced with "_", capped at 200 chars (extension kept). Never used for display —
    the original filename is stored separately for that."""
    base = filename.replace("\\", "/").rsplit("/", 1)[-1]
    base = unicodedata.normalize("NFKD", base).encode("ascii", "ignore").decode("ascii")
    base = _UNSAFE_CHARS.sub("_", base).strip("._") or "file"
    return base[:200]


@dataclass(frozen=True, slots=True)
class PartPlan:
    part_size: int
    total_parts: int


def part_plan(size: int, part_size: int) -> PartPlan:
    total = max(1, -(-size // part_size))  # ceil div, at least 1 part (empty/small files)
    if total > MAX_S3_PARTS:
        part_size = -(-size // MAX_S3_PARTS)
        part_size = max(part_size, MIN_S3_PART_BYTES)
        total = max(1, -(-size // part_size))
    return PartPlan(part_size=part_size, total_parts=total)


def classify_and_enforce_size(filename: str, size: int, plan: str) -> tuple[str, str | None]:
    """Returns (kind, format_hint). Raises UnsupportedFileTypeError or FileTooLargeError."""
    kind, format_hint = classify_extension(filename)
    limits: PlanLimits = limits_for(plan)
    limit = limits.max_model_bytes if kind == "model" else limits.max_dataset_bytes
    if size > limit:
        raise FileTooLargeError(limit)
    return kind, format_hint


def build_key(user_id: str, kind: str, entity_id: str, safe_name: str) -> str:
    folder = "models" if kind == "model" else "datasets"
    return f"users/{user_id}/{folder}/{entity_id}/{safe_name}"


class StorageService:
    """Local-filesystem object storage, fronted by the same bucket/key shape S3 used.

    Calls `app/local_s3.py`'s in-process helpers directly rather than going out over
    real HTTP via boto3 — this code runs in the *same process* as that module, so a
    network round-trip to itself would only add failure modes (and break under
    `TestClient`, which doesn't bind a real socket). The HTTP surface in
    `local_s3.py` still exists and still matters: it's what the browser's presigned
    part PUTs and the worker subprocess's own `boto3` calls actually use, since those
    run as different processes/clients that can't call Python functions in this one.

    The API never calls get_object — model bytes are only ever read by workers (see
    root CLAUDE.md)."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def create_multipart_upload(self, key: str, retention_tag: str) -> str:
        del retention_tag  # was an S3 object tag; nothing reads it locally
        return local_s3.create_multipart_upload_local(self._settings.uploads_bucket, key)

    def presign_part_urls(self, key: str, s3_upload_id: str, total_parts: int) -> list[str]:
        base = self._settings.s3_public_endpoint_url or self._settings.aws_endpoint_url
        bucket = self._settings.uploads_bucket
        urls = []
        for part_number in range(1, total_parts + 1):
            sig_qs = s3_signing.sign_url(
                "PUT",
                bucket,
                key,
                expires_in=self._settings.presign_expiry_seconds,
                upload_id=s3_upload_id,
                part_number=str(part_number),
            )
            urls.append(
                f"{base}/{bucket}/{key}"
                f"?uploadId={s3_upload_id}&partNumber={part_number}&{sig_qs}"
            )
        return urls

    def list_parts(self, key: str, s3_upload_id: str) -> list[dict[str, Any]]:
        del key  # the upload id alone identifies the multipart session on disk
        return local_s3.list_parts_local(self._settings.uploads_bucket, s3_upload_id)

    def complete(self, key: str, s3_upload_id: str, parts: list[dict[str, Any]]) -> int:
        del parts  # trusted disk state (see local_s3.complete_multipart_upload_local)
        return local_s3.complete_multipart_upload_local(
            self._settings.uploads_bucket, s3_upload_id, key
        )

    def abort(self, key: str, s3_upload_id: str) -> None:
        del key
        local_s3.abort_multipart_upload_local(self._settings.uploads_bucket, s3_upload_id)

    def delete(self, key: str) -> None:
        local_s3.delete_object_local(self._settings.uploads_bucket, key)

    def presign_download(self, bucket: str, key: str, *, expires_in: int) -> str:
        base = self._settings.s3_public_endpoint_url or self._settings.aws_endpoint_url
        sig_qs = s3_signing.sign_url("GET", bucket, key, expires_in=expires_in)
        return f"{base}/{bucket}/{key}?{sig_qs}"


class JobQueueService:
    """Dispatches jobs to a local worker subprocess instead of publishing to SQS for
    AWS Batch — see `app/dispatch.py`'s module docstring for why a subprocess, not an
    in-process call."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._dispatcher = get_dispatcher()

    def enqueue(self, kind: SystemJobKind, *, user_id: str, model_id: str) -> None:
        message = build_system_job_message(kind, user_id=user_id, model_id=model_id)
        self._dispatcher.dispatch_system_job(message, env_overrides=env_for_agent(self._settings))

    def enqueue_job(self, message: str, *, queue: Literal["cpu", "gpu"]) -> None:
        job_id = json.loads(message).get("jobId", "")
        self._dispatcher.dispatch(
            job_id, message, env_overrides=env_for_agent(self._settings)
        )


def serialize_model(record: ModelRecord) -> dict[str, Any]:
    details = record.details or {}
    return {
        "id": record.model_id,
        "filename": details.get("originalFilename", record.filename),
        "format": record.format,
        "family": record.family,
        "bits": record.bits,
        "params": record.param_count,
        "size": record.size_bytes,
        "inputs": details.get("inputs"),
        "metric": details.get("metric"),
        "validationFilename": details.get("validationFilename"),
        "source": details.get("source", "upload"),
        "repoId": details.get("repoId"),
        "createdAt": record.created_at,
        "status": record.status,
        "detectionError": details.get("detectionError"),
    }


def serialize_dataset(record: DatasetRecord) -> dict[str, Any]:
    return {
        "id": record.dataset_id,
        "filename": record.filename,
        "size": record.size_bytes,
        "kind": "dataset",
        "createdAt": record.created_at,
    }


def _stage_dicts(record: JobRecord, events: list[JobEventRecord]) -> list[dict[str, Any]]:
    """Reconstruct ApiJob's `stages: JobStage[]` from the operation's stage list plus the
    events actually written so far — the real-job equivalent of the mock's time-driven
    `buildStages`, but driven by what the worker reported."""
    operation = _OPERATIONS_BY_ID.get(record.operation_id)
    if operation is None:
        return []
    defs = stages_for_operation(operation, record.params)

    event_counts_by_stage: dict[str, int] = {}
    last_matched_index: int | None = None
    for event in events:
        for index, stage_def in enumerate(defs):
            if stage_def.label == event.stage:
                event_counts_by_stage[stage_def.label] = (
                    event_counts_by_stage.get(stage_def.label, 0) + 1
                )
                if last_matched_index is None or index >= last_matched_index:
                    last_matched_index = index
                break

    terminal_done = record.status == "succeeded"
    stages: list[dict[str, Any]] = []
    for index, stage_def in enumerate(defs):
        if last_matched_index is None:
            stage_status = "pending"
        elif index < last_matched_index or (index == last_matched_index and terminal_done):
            stage_status = "done"
        elif index == last_matched_index:
            stage_status = "active"
        else:
            stage_status = "pending"

        stage: dict[str, Any] = {"label": stage_def.label, "status": stage_status}
        if stage_def.epochs is not None:
            stage["totalEpochs"] = stage_def.epochs
            stage["epoch"] = min(event_counts_by_stage.get(stage_def.label, 0), stage_def.epochs)
        stages.append(stage)
    return stages


def serialize_job(record: JobRecord, events: list[JobEventRecord]) -> dict[str, Any]:
    return {
        "id": record.job_id,
        "modelId": record.model_id,
        "operationId": record.operation_id,
        "values": record.params,
        "status": record.status,
        "stages": _stage_dicts(record, events),
        "createdAt": record.created_at,
        "result": record.result,
        "error": record.error,
    }
