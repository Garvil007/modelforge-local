"""Private Network Access (PNA) response header.

A public HTTPS page (the Vercel-hosted frontend) fetching a private-address target
(this agent, at `127.0.0.1`) is a cross-origin-to-private request. Chrome gates that
behind a preflight that includes `Access-Control-Request-Private-Network: true`; the
response must echo `Access-Control-Allow-Private-Network: true` or the browser blocks
the real request even though plain CORS already allowed the origin. Firefox/Safari
don't enforce PNA yet, so this header is a no-op there — harmless either way.

Plain ASGI middleware (not BaseHTTPMiddleware) so it runs on every response, including
the ones `CORSMiddleware` already built for a preflight, without re-buffering bodies.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable


class PrivateNetworkAccessMiddleware:
    def __init__(self, app: Callable[..., Awaitable[None]]) -> None:
        self._app = app

    async def __call__(self, scope: dict, receive: Callable, send: Callable) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        async def send_with_pna_header(message: dict) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.append((b"access-control-allow-private-network", b"true"))
                message = {**message, "headers": headers}
            await send(message)

        await self._app(scope, receive, send_with_pna_header)
