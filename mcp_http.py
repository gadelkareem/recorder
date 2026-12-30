#!/usr/bin/env python3
"""The library's MCP server over HTTP, for AI clients on other computers in the home
network (stdio, `docker exec ... mcp_server.py`, only works on this PC).

Endpoint: http://<this PC>:8770/mcp   (streamable HTTP)
Every request needs the header  Authorization: Bearer <MCP_TOKEN>. There is no
other login, so MCP_TOKEN is required: without it this does not start. It is plain HTTP:
never forward the port on the router. The server is read-only (same tools as stdio).

MCP_TOKEN          the shared secret (put it in .env)
MCP_ALLOWED_HOSTS  Host headers accepted, comma separated (default "localhost:*,127.0.0.1:*")
MCP_PORT           default 8770
"""
from __future__ import annotations

import hmac
import json
import os
import sys

from mcp.server.transport_security import TransportSecuritySettings

from mcp_server import mcp

PORT = int(os.environ.get("MCP_PORT", "8770"))


class BearerToken:
    """Plain ASGI middleware (it must not buffer streamed responses)."""

    def __init__(self, app, token: str):
        self.app = app
        self.token = token.encode("utf-8")

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            given = dict(scope["headers"]).get(b"authorization", b"")
            scheme, _, value = given.partition(b" ")
            if scheme.lower() != b"bearer" or not hmac.compare_digest(value.strip(), self.token):
                body = json.dumps({"error": "unauthorized"}).encode()
                await send({"type": "http.response.start", "status": 401,
                            "headers": [(b"content-type", b"application/json"),
                                        (b"www-authenticate", b"Bearer"),
                                        (b"content-length", str(len(body)).encode())]})
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)


def build_app(token: str):
    hosts = [h.strip() for h in os.environ.get(
        "MCP_ALLOWED_HOSTS", "localhost:*,127.0.0.1:*").split(",") if h.strip()]
    security = TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=hosts,
                                         allowed_origins=[])
    return BearerToken(mcp.streamable_http_app(transport_security=security), token)


def main() -> int:
    token = os.environ.get("MCP_TOKEN", "").strip()
    if len(token) < 24:
        print("MCP_TOKEN is missing or shorter than 24 characters; not starting.", file=sys.stderr)
        return 2
    import uvicorn  # not in the test environment

    uvicorn.run(build_app(token), host="0.0.0.0", port=PORT, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
