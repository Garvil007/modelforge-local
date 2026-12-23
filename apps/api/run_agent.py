"""Local agent entrypoint: builds the app, prints the pairing token/connection info
once at startup (per spec section 2B — "prints it once so the user can enter it into
the web UI"), then runs uvicorn. `scripts/start-agent.sh`/`.ps1` call this instead of
`uvicorn app.main:app` directly so that banner always shows.
"""

from __future__ import annotations

import uvicorn

from app.config import get_settings
from app.main import create_app


def main() -> None:
    settings = get_settings()
    app = create_app()
    token = app.state.pairing_token

    print()
    print("=" * 60)
    print(f"  ModelForge agent starting on http://{settings.agent_host}:{settings.agent_port}")
    print(f"  Storage directory: {settings.storage_root}")
    print()
    print("  Pairing token (enter this in the web UI's Settings page):")
    print(f"    {token}")
    print()
    print(f"  Also saved to: {settings.storage_root}/agent.token")
    print("=" * 60)
    print()

    uvicorn.run(app, host=settings.agent_host, port=settings.agent_port)


if __name__ == "__main__":
    main()
