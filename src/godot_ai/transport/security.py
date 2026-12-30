"""Authenticated, finite-work ASGI boundary."""

from __future__ import annotations

import asyncio
import hmac
import json
from http import HTTPStatus
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from godot_ai.transport import status_proof
from godot_ai.transport.capability import validate_capability

MAX_HTTP_BODY_BYTES = 4 * 1024 * 1024
MAX_LEASE_BODY_BYTES = 8 * 1024
BODY_TIMEOUT_SECONDS = 15.0
MAX_HTTP_CONCURRENCY = 64
MCP_PROTOCOL_VERSION = b"2026-07-28"

_ERRORS = {
    "TRANSPORT_AUTH_REQUIRED": (
        HTTPStatus.UNAUTHORIZED,
        "A valid Godot AI transport capability is required.",
        (
            (b"www-authenticate", b'Bearer realm="godot-ai"'),
            ## Tells a prober this backend can prove itself without the bearer.
            (
                status_proof.SUPPORT_HEADER.encode("ascii"),
                status_proof.PROOF_VERSION.encode("ascii"),
            ),
        ),
    ),
    "TRANSPORT_OVERLOADED": (
        HTTPStatus.SERVICE_UNAVAILABLE,
        "Godot AI HTTP concurrency limit reached; retry later.",
        ((b"retry-after", b"1"),),
    ),
    "INVALID_CONTENT_LENGTH": (
        HTTPStatus.BAD_REQUEST,
        "Invalid or ambiguous Content-Length.",
        (),
    ),
    "REQUEST_BODY_TOO_LARGE": (
        HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
        "Request body exceeds its transport limit.",
        (),
    ),
    "REQUEST_BODY_TIMEOUT": (
        HTTPStatus.REQUEST_TIMEOUT,
        "Request body was not received before the deadline.",
        (),
    ),
}


async def _reject(send: Send, code: str) -> None:
    status, message, extra = _ERRORS[code]
    body = json.dumps({"error": {"code": code, "message": message}}, separators=(",", ":")).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                (b"cache-control", b"no-store"),
                (b"connection", b"close"),
                *extra,
            ],
        }
    )
    await send({"type": "http.response.body", "body": body, "more_body": False})


def _headers(scope: Scope, name: bytes) -> list[bytes]:
    return [value for key, value in scope.get("headers", ()) if key.lower() == name]


class _Wrapper:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    def __getattr__(self, name: str) -> Any:
        return getattr(self.app, name)


class CapabilityAuthMiddleware(_Wrapper):
    def __init__(self, app: ASGIApp, capability: str) -> None:
        super().__init__(app)
        self._capability = validate_capability(capability)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        values = _headers(scope, b"authorization")
        scheme = supplied = ""
        try:
            scheme, space, supplied = values[0].decode("ascii").partition(" ")
            well_formed = len(values) == 1 and space == " " and supplied == supplied.strip()
        except (IndexError, UnicodeDecodeError):
            well_formed = False
        if well_formed and scheme.lower() == "bearer":
            if hmac.compare_digest(supplied, self._capability):
                await self.app(scope, receive, send)
                return
        elif well_formed and scheme.lower() == status_proof.AUTH_SCHEME.lower():
            challenge = self._proven_status_challenge(scope, supplied)
            if challenge is not None:
                await self.app(scope, receive, self._proving_send(send, challenge))
                return
        await _reject(send, "TRANSPORT_AUTH_REQUIRED")

    def _proven_status_challenge(self, scope: Scope, supplied: str) -> str | None:
        """The request's challenge when its proof is valid for the status route.

        The proof stands in for the bearer on ``GET /godot-ai/status`` only, so
        a captured proof can never authorize a tool call or a lease (#1339).
        """

        if scope.get("method") != "GET" or scope.get("path") != status_proof.STATUS_PATH:
            return None
        challenges = _headers(scope, status_proof.CHALLENGE_HEADER.encode("ascii"))
        try:
            challenge = challenges[0].decode("ascii") if len(challenges) == 1 else ""
        except UnicodeDecodeError:
            return None
        if not status_proof.valid_challenge(challenge) or not status_proof.valid_proof(supplied):
            return None
        expected = status_proof.request_proof(self._capability, challenge)
        return challenge if hmac.compare_digest(supplied, expected) else None

    def _proving_send(self, send: Send, challenge: str) -> Send:
        """Hold the response until its body is complete, then sign both.

        The status document is a few hundred bytes, so the buffer is bounded
        by the route itself.
        """

        start: Message | None = None
        body = bytearray()

        async def proving_send(message: Message) -> None:
            nonlocal start
            if message["type"] == "http.response.start":
                start = message
                return
            if message["type"] != "http.response.body" or start is None:
                await send(message)
                return
            body.extend(message.get("body", b""))
            if message.get("more_body", False):
                return
            proof = status_proof.response_proof(self._capability, challenge, bytes(body))
            headers = [
                (key, value)
                for key, value in start.get("headers", ())
                if key.lower() not in (b"content-length", b"transfer-encoding")
            ]
            headers.append((b"content-length", str(len(body)).encode("ascii")))
            headers.append(
                (status_proof.RESPONSE_PROOF_HEADER.encode("ascii"), proof.encode("ascii"))
            )
            await send({**start, "headers": headers})
            await send({"type": "http.response.body", "body": bytes(body), "more_body": False})

        return proving_send


class BoundedHTTPMiddleware(_Wrapper):
    def __init__(
        self,
        app: ASGIApp,
        *,
        mcp_path: str = "/mcp",
        max_concurrency: int = MAX_HTTP_CONCURRENCY,
        max_body_bytes: int = MAX_HTTP_BODY_BYTES,
        max_lease_body_bytes: int = MAX_LEASE_BODY_BYTES,
        body_timeout_seconds: float = BODY_TIMEOUT_SECONDS,
    ) -> None:
        limits = (
            max_concurrency,
            max_body_bytes,
            max_lease_body_bytes,
            body_timeout_seconds,
        )
        if any(value <= 0 for value in limits):
            raise ValueError("HTTP limits must be positive")
        super().__init__(app)
        self.mcp_path = mcp_path.rstrip("/") or "/"
        self.max_concurrency = int(max_concurrency)
        self.max_body_bytes = int(max_body_bytes)
        self.max_lease_body_bytes = int(max_lease_body_bytes)
        self.body_timeout_seconds = float(body_timeout_seconds)
        self._active = 0
        self._active_subscriptions = 0

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        subscription = (
            (str(scope.get("path", "")).rstrip("/") or "/") == self.mcp_path
            and scope.get("method") == "POST"
            and _headers(scope, b"mcp-method") == [b"subscriptions/listen"]
        )
        active = self._active_subscriptions if subscription else self._active
        if active >= self.max_concurrency:
            await _reject(send, "TRANSPORT_OVERLOADED")
            return

        if subscription:
            self._active_subscriptions += 1
        else:
            self._active += 1
        try:
            replay = await self._bounded_body(scope, receive, send)
            if replay is not None:
                if (str(scope.get("path", "")).rstrip("/") or "/") == self.mcp_path and scope.get(
                    "method"
                ) == "POST":
                    versions = _headers(scope, b"mcp-protocol-version")
                    if len(versions) != 1 or versions[0] != MCP_PROTOCOL_VERSION:
                        # Consume the bounded body before closing the TCP connection.
                        await self._reject_version(send, versions)
                        return
                await self.app(scope, replay, send)
        finally:
            if subscription:
                self._active_subscriptions -= 1
            else:
                self._active -= 1

    @staticmethod
    async def _reject_version(send: Send, versions: list[bytes]) -> None:
        ambiguous = len(versions) != 1
        requested = versions[0].decode("ascii", errors="replace") if not ambiguous else None
        error = {
            "code": -32020 if ambiguous else -32022,
            "message": (
                "Exactly one MCP-Protocol-Version header is required."
                if ambiguous
                else "Godot AI requires MCP 2026-07-28. Upgrade the client; "
                "legacy handshakes are unsupported."
            ),
        }
        if not ambiguous:
            error["data"] = {"supported": ["2026-07-28"], "requested": requested}
        body = json.dumps({"jsonrpc": "2.0", "id": None, "error": error}).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 400,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                    (b"connection", b"close"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body, "more_body": False})

    async def _bounded_body(self, scope: Scope, receive: Receive, send: Send) -> Receive | None:
        limit = (
            self.max_lease_body_bytes
            if str(scope.get("path", "")).startswith("/godot-ai/lease/")
            else self.max_body_bytes
        )
        declared = _headers(scope, b"content-length")
        try:
            raw_length = declared[0].decode("ascii") if len(declared) == 1 else ""
            if len(declared) > 1 or (declared and not raw_length.isdigit()):
                raise ValueError
        except (UnicodeDecodeError, ValueError):
            await _reject(send, "INVALID_CONTENT_LENGTH")
            return None
        if declared:
            normalized_length = raw_length.lstrip("0") or "0"
            limit_text = str(limit)
            if len(normalized_length) > len(limit_text) or (
                len(normalized_length) == len(limit_text) and normalized_length > limit_text
            ):
                await _reject(send, "REQUEST_BODY_TOO_LARGE")
                return None

        body = bytearray()
        queued: list[Message] = []
        try:
            async with asyncio.timeout(self.body_timeout_seconds):
                while True:
                    message = await receive()
                    if message["type"] != "http.request":
                        queued.append(message)
                        break
                    chunk = message.get("body", b"")
                    if len(body) + len(chunk) > limit:
                        await _reject(send, "REQUEST_BODY_TOO_LARGE")
                        return None
                    body.extend(chunk)
                    if not message.get("more_body", False):
                        queued.append(
                            {"type": "http.request", "body": bytes(body), "more_body": False}
                        )
                        break
        except TimeoutError:
            await _reject(send, "REQUEST_BODY_TIMEOUT")
            return None

        async def replay() -> Message:
            return queued.pop() if queued else await receive()

        return replay
