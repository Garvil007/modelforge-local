"""PairingMiddleware — the only auth boundary between a browser and the local agent.
conftest.py sets MF_DISABLE_PAIRING=1 for the rest of the suite, so this module builds
its own app instance with pairing deliberately left on.
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture
def paired_client() -> Iterator[tuple[TestClient, str]]:
    # get_settings() is `Settings()` with no caching, so it re-reads the environment
    # fresh on every create_app() call — these env mutations are what take effect.
    root = tempfile.mkdtemp(prefix="modelforge-pairing-tests-")
    os.environ["MF_STORAGE_ROOT"] = root
    os.environ["MF_DISABLE_PAIRING"] = "0"
    app = create_app()
    token = app.state.pairing_token
    client = TestClient(app)
    yield client, token
    os.environ["MF_DISABLE_PAIRING"] = "1"


def test_request_without_token_is_rejected(paired_client: tuple[TestClient, str]) -> None:
    client, _token = paired_client
    response = client.get("/jobs")
    assert response.status_code == 401
    assert response.json()["code"] == "agent_not_paired"


def test_request_with_wrong_token_is_rejected(paired_client: tuple[TestClient, str]) -> None:
    client, _token = paired_client
    response = client.get("/jobs", headers={"Authorization": "Bearer wrong-token"})
    assert response.status_code == 401


def test_request_with_correct_token_is_allowed(paired_client: tuple[TestClient, str]) -> None:
    client, token = paired_client
    response = client.get("/jobs", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200


def test_health_is_exempt_from_pairing(paired_client: tuple[TestClient, str]) -> None:
    client, _token = paired_client
    response = client.get("/health")
    assert response.status_code == 200
