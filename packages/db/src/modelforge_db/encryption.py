"""Envelope encryption for secrets (e.g. the user's Hugging Face token).

`KmsEncryptor` is the AWS-era implementation, unused by the local agent but kept (not
deleted — see root CLAUDE.md's no-blind-deletion rule) until the AWS path is fully
removed. `LocalFernetEncryptor` is what the local agent uses instead: a key file under
the agent's storage root, `0600` permissions, read once per process."""

from __future__ import annotations

import base64
import os
import stat
from dataclasses import dataclass
from pathlib import Path

from .client import get_kms_client


@dataclass(frozen=True)
class KmsEncryptor:
    key_id: str

    def encrypt(self, plaintext: str) -> str:
        response = get_kms_client().encrypt(
            KeyId=self.key_id, Plaintext=plaintext.encode("utf-8")
        )
        return base64.b64encode(response["CiphertextBlob"]).decode("ascii")

    def decrypt(self, ciphertext_b64: str) -> str:
        blob = base64.b64decode(ciphertext_b64)
        response = get_kms_client().decrypt(CiphertextBlob=blob)
        return response["Plaintext"].decode("utf-8")


def _local_key_path() -> Path:
    root = os.environ.get("MF_STORAGE_ROOT", str(Path.home() / ".modelforge"))
    return Path(root) / "secret.key"


def _load_or_create_local_key() -> bytes:
    from cryptography.fernet import Fernet

    path = _local_key_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return path.read_bytes()
    key = Fernet.generate_key()
    path.write_bytes(key)
    try:
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)  # 0600 — owner read/write only
    except OSError:
        pass  # best-effort on platforms without POSIX chmod semantics (e.g. some Windows FS)
    return key


@dataclass(frozen=True)
class LocalFernetEncryptor:
    """Encrypts secrets at rest in the local SQLite DB with a key file under the
    agent's storage root, instead of KMS. Same `encrypt`/`decrypt` shape as
    `KmsEncryptor` so `UserRepository.set_hf_token`/`get_hf_token` don't change."""

    def _fernet(self) -> "object":
        from cryptography.fernet import Fernet

        return Fernet(_load_or_create_local_key())

    def encrypt(self, plaintext: str) -> str:
        return self._fernet().encrypt(plaintext.encode("utf-8")).decode("ascii")  # type: ignore[attr-defined]

    def decrypt(self, ciphertext_b64: str) -> str:
        return self._fernet().decrypt(ciphertext_b64.encode("ascii")).decode("utf-8")  # type: ignore[attr-defined]
