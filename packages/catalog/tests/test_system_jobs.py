"""Tests for system_jobs.build_message/parse_message.

Regression test for a real bug found during the AWS->local-first migration's end-to-end
verification: build_message once serialized its dataclass with asdict() (snake_case keys)
while parse_message read camelCase keys, so every message build_message produced was
rejected by parse_message. The worker subprocess exited with that exception silently
(piped stdout/stderr, nothing surfaced to the API), leaving the model stuck in "checking"
forever with no visible error. See docs/MIGRATION_PROGRESS.md for the full story.
"""

from __future__ import annotations

import json

import pytest

from modelforge_catalog.system_jobs import (
    InvalidSystemJobMessageError,
    SystemJobMessage,
    build_message,
    parse_message,
)


def test_build_message_round_trips_through_parse_message() -> None:
    raw = build_message("detect_format", user_id="user-1", model_id="model-1")
    parsed = parse_message(raw)
    assert parsed.kind == "detect_format"
    assert parsed.user_id == "user-1"
    assert parsed.model_id == "model-1"
    assert parsed.version == 1


def test_build_message_emits_camel_case_on_the_wire() -> None:
    raw = build_message("import_hf", user_id="user-1", model_id="model-1")
    body = json.loads(raw)
    assert set(body) == {"kind", "userId", "modelId", "enqueuedAt", "version"}


def test_build_message_rejects_unknown_kind() -> None:
    with pytest.raises(InvalidSystemJobMessageError):
        build_message("not_a_real_kind", user_id="user-1", model_id="model-1")  # type: ignore[arg-type]


def test_parse_message_rejects_snake_case_keys() -> None:
    """The exact shape the old, broken build_message produced — must stay rejected,
    not silently accepted, or a future regression here would go unnoticed again."""
    broken = json.dumps(
        {
            "kind": "detect_format",
            "user_id": "user-1",
            "model_id": "model-1",
            "enqueued_at": "2026-01-01T00:00:00+00:00",
            "version": 1,
        }
    )
    with pytest.raises(InvalidSystemJobMessageError):
        parse_message(broken)


def test_parse_message_rejects_wrong_version() -> None:
    raw = json.dumps(
        {
            "kind": "detect_format",
            "userId": "user-1",
            "modelId": "model-1",
            "enqueuedAt": "2026-01-01T00:00:00+00:00",
            "version": 2,
        }
    )
    with pytest.raises(InvalidSystemJobMessageError):
        parse_message(raw)


def test_system_job_message_is_frozen() -> None:
    message = SystemJobMessage(
        kind="detect_format",
        user_id="user-1",
        model_id="model-1",
        enqueued_at="2026-01-01T00:00:00+00:00",
    )
    with pytest.raises(AttributeError):
        message.user_id = "other"  # type: ignore[misc]
