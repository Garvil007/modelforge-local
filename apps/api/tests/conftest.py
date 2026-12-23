"""Test-session env setup: an isolated SQLite/storage root per test run, and the
pairing-token requirement disabled (see app/pairing.py and config.py's
`disable_pairing`) so the many router tests that build their own fake dependency
graphs don't all need to carry a real bearer token.

Must run before `app.main` is imported by any test module — conftest.py is collected
before test modules, and `app.main` builds its module-level `app` singleton at import
time.
"""

from __future__ import annotations

import os
import tempfile

_TEST_STORAGE_ROOT = tempfile.mkdtemp(prefix="modelforge-api-tests-")
os.environ.setdefault("MF_STORAGE_ROOT", _TEST_STORAGE_ROOT)
os.environ.setdefault("MF_DISABLE_PAIRING", "1")
os.environ.setdefault("MF_AUTH_MODE", "local")
os.environ.setdefault("MF_ENVIRONMENT", "local")
