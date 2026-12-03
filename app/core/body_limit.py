"""Bound request body memory use, including chunked uploads."""

from __future__ import annotations

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import error_response


class RequestBodyLimitMiddleware:
    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in {"POST", "PUT", "PATCH"}:
            await self.app(scope, receive, send)
            return
        lengths = [value for key, value in scope.get("headers", []) if key == b"content-length"]
        if len(lengths) > 1 or (lengths and not lengths[0].isdigit()):
            response = error_response(400, "Invalid Content-Length.")
            await response(scope, receive, send)
            return
        if lengths:
            length = lengths[0].lstrip(b"0") or b"0"
            maximum = str(self.max_bytes).encode("ascii")
            if len(length) > len(maximum) or (len(length) == len(maximum) and length > maximum):
                response = error_response(413, "Request body is too large.")
                await response(scope, receive, send)
                return
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            if message["type"] != "http.request":
                continue
            body.extend(message.get("body", b""))
            if len(body) > self.max_bytes:
                response = error_response(413, "Request body is too large.")
                await response(scope, receive, send)
                return
            if not message.get("more_body", False):
                break

        delivered = False

        async def replay() -> Message:
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        await self.app(scope, replay, send)
