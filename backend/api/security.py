"""Pure ASGI security middleware for QueryMate FastAPI deployments (M13 Stage 2).

Provides opt-in, backward-compatible controls designed for controlled cloud demo
exposure (all preserve existing local development defaults when disabled):
- ``RequestBodySizeLimitMiddleware``: Rejects oversized request bodies (both
  declared ``Content-Length`` and streamed chunks) with HTTP ``413``.
- ``AccessGateAndRateLimitMiddleware``:
  - Optional shared server-side demo access gate using constant-time
    ``Authorization: Bearer <token>`` comparison (never exposed to browser JS).
  - Bounded in-memory per-client sliding-window rate limiting for expensive
    API endpoints (``POST /api/v1/query``, ``GET /api/v1/schema``) and
    authentication-failure throttling (HTTP ``429`` with ``Retry-After``).

Note: The in-memory limiter is process-local (suitable for a single Render
instance). Multi-instance deployments require a shared gateway or Redis store.
"""

from collections import OrderedDict, deque
from collections.abc import Callable
import hashlib
import hmac
import ipaddress
import logging
import math
import threading
import time

from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from backend.api.errors import build_error_response, resolve_request_id
from backend.config import Settings
from backend.models.api import APIErrorCode

logger = logging.getLogger("querymate.api.security")

_WINDOW_SECONDS = 60.0
_PROTECTED_PATH_PREFIXES: tuple[str, ...] = ("/api/v1/",)


class _PayloadTooLargeError(Exception):
    """Internal control-flow signal when streamed request bytes exceed limit."""


class SlidingWindowRateLimiter:
    """Thread-safe bounded sliding-window rate limiter (process-local)."""

    def __init__(
        self,
        *,
        max_requests: int,
        window_seconds: float = _WINDOW_SECONDS,
        max_clients: int = 1000,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if max_requests < 1:
            raise ValueError("max_requests must be >= 1.")
        if window_seconds <= 0.0:
            raise ValueError("window_seconds must be > 0.")
        if max_clients < 1:
            raise ValueError("max_clients must be >= 1.")

        self._max_requests = max_requests
        self._window_seconds = window_seconds
        self._max_clients = max_clients
        self._clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._buckets: OrderedDict[str, deque[float]] = OrderedDict()

    def _prune_bucket(self, timestamps: deque[float], cutoff: float) -> None:
        while timestamps and timestamps[0] <= cutoff:
            timestamps.popleft()

    def _evict_if_full(self, cutoff: float) -> None:
        if len(self._buckets) < self._max_clients:
            return
        # 1. Drop expired buckets first.
        expired_keys = [
            key
            for key, q in self._buckets.items()
            if (not q) or q[-1] <= cutoff
        ]
        for key in expired_keys:
            self._buckets.pop(key, None)
        if len(self._buckets) < self._max_clients:
            return
        # 2. Prefer evicting non-limited buckets so key churn cannot easily reset
        #    actively throttled clients while staying strictly bounded.
        non_limited_keys = [
            key
            for key, q in self._buckets.items()
            if len(q) < self._max_requests
        ]
        for key in non_limited_keys:
            if len(self._buckets) < self._max_clients:
                return
            self._buckets.pop(key, None)
        # 3. Last resort when every bucket is actively limited: evict oldest.
        while len(self._buckets) >= self._max_clients:
            self._buckets.popitem(last=False)

    def _get_or_create_bucket(self, key: str, cutoff: float) -> deque[float]:
        existing = self._buckets.get(key)
        if existing is not None:
            self._prune_bucket(existing, cutoff)
            self._buckets.move_to_end(key)
            return existing
        self._evict_if_full(cutoff)
        fresh: deque[float] = deque()
        self._buckets[key] = fresh
        return fresh

    def check_and_record(self, client_key: str) -> tuple[bool, int]:
        """Consume one permit if under limit; returns ``(allowed, retry_after_s)``."""
        now = self._clock()
        cutoff = now - self._window_seconds
        with self._lock:
            bucket = self._get_or_create_bucket(client_key, cutoff)
            if len(bucket) >= self._max_requests:
                retry_after = max(1, math.ceil((bucket[0] + self._window_seconds) - now))
                return False, retry_after
            bucket.append(now)
            return True, 0

    def is_limited(self, client_key: str) -> tuple[bool, int]:
        """Check whether ``client_key`` has already exhausted its window."""
        now = self._clock()
        cutoff = now - self._window_seconds
        with self._lock:
            existing = self._buckets.get(client_key)
            if existing is None:
                return False, 0
            self._prune_bucket(existing, cutoff)
            if not existing:
                self._buckets.pop(client_key, None)
                return False, 0
            if len(existing) >= self._max_requests:
                retry_after = max(1, math.ceil((existing[0] + self._window_seconds) - now))
                return True, retry_after
            return False, 0

    def record(self, client_key: str) -> tuple[bool, int]:
        """Record an event (e.g., failed auth) and return ``(allowed, retry_after_s)``."""
        return self.check_and_record(client_key)


def _normalize_ip_literal(raw_value: str) -> str | None:
    """Validate and canonicalize an IPv4/IPv6 literal (blocks spelling bypasses)."""
    cleaned = raw_value.strip()
    if not cleaned:
        return None
    try:
        return str(ipaddress.ip_address(cleaned))
    except ValueError:
        return None


def _client_ref(client_key: str) -> str:
    """Return a short non-reversible SHA-256 fingerprint safe for security logs."""
    return hashlib.sha256(client_key.encode("utf-8", errors="replace")).hexdigest()[:12]


def _get_header_values(scope: Scope, header_name_lower: bytes) -> list[str]:
    return [
        raw_value.decode("latin-1").strip()
        for raw_name, raw_value in (scope.get("headers") or ())
        if raw_name.lower() == header_name_lower
    ]


def _extract_client_key(scope: Scope, *, trust_proxy_headers: bool) -> str:
    """Resolve client identifier without trusting spoofable leftmost XFF values."""
    if trust_proxy_headers:
        xff_parts: list[str] = []
        for raw_val in _get_header_values(scope, b"x-forwarded-for"):
            xff_parts.extend(
                part.strip() for part in raw_val.split(",") if part.strip()
            )
        if xff_parts:
            # Single trusted proxy (e.g., verified Render topology) appends the real
            # client IP at the end; reject malformed rightmost values rather than
            # accepting arbitrary attacker-chosen bucket keys.
            normalized_ip = _normalize_ip_literal(xff_parts[-1])
            if normalized_ip is not None:
                return normalized_ip
    client = scope.get("client")
    if client and isinstance(client[0], str) and client[0].strip():
        raw_client = client[0].strip()
        normalized_client = _normalize_ip_literal(raw_client)
        return normalized_client if normalized_client is not None else raw_client[:128]
    return "unknown"


def _extract_bearer_token(scope: Scope) -> tuple[str | None, str]:
    """Extract token from a single ``Authorization: Bearer <token>`` header.

    Fails closed when multiple ``Authorization`` headers are present.
    Returns ``(token, reason)`` where ``reason`` is safe for structured logs.
    """
    auth_values = _get_header_values(scope, b"authorization")
    if not auth_values:
        return None, "missing_authorization"
    if len(auth_values) > 1:
        return None, "multiple_authorization_headers"
    header_val = auth_values[0]
    parts = header_val.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None, "malformed_authorization"
    token = parts[1].strip()
    if not token:
        return None, "empty_bearer_token"
    if any(ord(ch) <= 32 or ord(ch) >= 127 for ch in token):
        return None, "invalid_bearer_characters"
    return token, "present"


def _is_protected_path(path: str) -> bool:
    return any(path.startswith(prefix) for prefix in _PROTECTED_PATH_PREFIXES)


def _log_security_event(
    event: str,
    *,
    scope: Scope,
    request_id: str,
    status_code: int,
    reason: str,
    client_key: str | None = None,
    retry_after: int | None = None,
) -> None:
    """Emit a concise, secret-free structured security warning log."""
    method = str(scope.get("method", "GET")).upper()
    path = str(scope.get("path", ""))[:200]
    client_tag = _client_ref(client_key) if client_key is not None else "n/a"
    extra: dict[str, object] = {
        "event": event,
        "request_id": request_id,
        "http_method": method,
        "path": path,
        "status_code": status_code,
        "reason": reason,
        "client_ref": client_tag,
    }
    if retry_after is not None:
        extra["retry_after_s"] = retry_after
    logger.warning(
        "Security event %s (request_id=%s, status=%s, method=%s, path=%s, reason=%s, client_ref=%s)",
        event,
        request_id,
        status_code,
        method,
        path,
        reason,
        client_tag,
        extra=extra,
    )


class RequestBodySizeLimitMiddleware:
    """Pure ASGI middleware enforcing a strict maximum HTTP request body size."""

    def __init__(self, app: ASGIApp, *, max_body_bytes: int) -> None:
        self.app = app
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "GET").upper()
        if method in ("GET", "HEAD", "OPTIONS"):
            await self.app(scope, receive, send)
            return

        cl_values = _get_header_values(scope, b"content-length")
        if len(cl_values) > 1:
            request = Request(scope)
            req_id = resolve_request_id(request)
            _log_security_event(
                "invalid_content_length",
                scope=scope,
                request_id=req_id,
                status_code=400,
                reason="multiple_content_length_headers",
            )
            response = build_error_response(
                400,
                APIErrorCode.INVALID_REQUEST,
                "Invalid Content-Length header.",
                request_id=req_id,
            )
            await response(scope, receive, send)
            return
        if len(cl_values) == 1:
            raw_cl = cl_values[0]
            if not (raw_cl and raw_cl.isascii() and raw_cl.isdigit()):
                request = Request(scope)
                req_id = resolve_request_id(request)
                _log_security_event(
                    "invalid_content_length",
                    scope=scope,
                    request_id=req_id,
                    status_code=400,
                    reason="malformed_content_length",
                )
                response = build_error_response(
                    400,
                    APIErrorCode.INVALID_REQUEST,
                    "Invalid Content-Length header.",
                    request_id=req_id,
                )
                await response(scope, receive, send)
                return
            content_length = int(raw_cl)
            if content_length > self.max_body_bytes:
                request = Request(scope)
                req_id = resolve_request_id(request)
                _log_security_event(
                    "payload_too_large",
                    scope=scope,
                    request_id=req_id,
                    status_code=413,
                    reason="content_length_exceeded",
                )
                response = build_error_response(
                    413,
                    APIErrorCode.PAYLOAD_TOO_LARGE,
                    f"Request body exceeds maximum allowed size of {self.max_body_bytes} bytes.",
                    request_id=req_id,
                )
                await response(scope, receive, send)
                return

        bytes_received = 0
        response_started = False

        async def _limited_receive() -> Message:
            nonlocal bytes_received
            message = await receive()
            if message["type"] == "http.request":
                chunk = message.get("body", b"")
                bytes_received += len(chunk)
                if bytes_received > self.max_body_bytes:
                    raise _PayloadTooLargeError()
            return message

        async def _tracked_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, _limited_receive, _tracked_send)
        except _PayloadTooLargeError:
            if response_started:
                raise
            request = Request(scope)
            req_id = resolve_request_id(request)
            _log_security_event(
                "payload_too_large",
                scope=scope,
                request_id=req_id,
                status_code=413,
                reason="streamed_body_exceeded",
            )
            response = build_error_response(
                413,
                APIErrorCode.PAYLOAD_TOO_LARGE,
                f"Request body exceeds maximum allowed size of {self.max_body_bytes} bytes.",
                request_id=req_id,
            )
            await response(scope, receive, send)


class AccessGateAndRateLimitMiddleware:
    """Pure ASGI middleware for optional shared demo auth and rate limiting."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        settings: Settings,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.app = app
        validated_token = settings.get_validated_api_access_token()
        self._access_token_bytes: bytes | None = (
            validated_token.get_secret_value().encode("utf-8")
            if validated_token is not None
            else None
        )
        self._rate_limit_enabled = settings.api_rate_limit_enabled
        self._trust_proxy_headers = settings.api_trust_proxy_headers
        self._query_limiter = SlidingWindowRateLimiter(
            max_requests=settings.api_rate_limit_query_per_minute,
            max_clients=settings.api_rate_limit_max_clients,
            clock=clock,
        )
        self._schema_limiter = SlidingWindowRateLimiter(
            max_requests=settings.api_rate_limit_schema_per_minute,
            max_clients=settings.api_rate_limit_max_clients,
            clock=clock,
        )
        self._auth_fail_limiter = SlidingWindowRateLimiter(
            max_requests=settings.api_rate_limit_auth_failures_per_minute,
            max_clients=settings.api_rate_limit_max_clients,
            clock=clock,
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "GET").upper()
        path = scope.get("path", "")

        # Always exempt health/docs endpoints and CORS preflight requests.
        if method == "OPTIONS" or not _is_protected_path(path):
            await self.app(scope, receive, send)
            return

        client_key = _extract_client_key(
            scope, trust_proxy_headers=self._trust_proxy_headers
        )

        # 1. Optional shared server-side demo access gate (constant-time compare).
        if self._access_token_bytes is not None:
            if self._rate_limit_enabled:
                limited, retry_after = self._auth_fail_limiter.is_limited(client_key)
                if limited:
                    request = Request(scope)
                    req_id = resolve_request_id(request)
                    _log_security_event(
                        "rate_limited",
                        scope=scope,
                        request_id=req_id,
                        status_code=429,
                        reason="auth_failures_throttled",
                        client_key=client_key,
                        retry_after=retry_after,
                    )
                    response = build_error_response(
                        429,
                        APIErrorCode.RATE_LIMITED,
                        "Too many failed authentication attempts. Please retry later.",
                        request_id=req_id,
                    )
                    response.headers["Retry-After"] = str(retry_after)
                    await response(scope, receive, send)
                    return

            presented, extract_reason = _extract_bearer_token(scope)
            valid = presented is not None and hmac.compare_digest(
                presented.encode("utf-8"),
                self._access_token_bytes,
            )
            if not valid:
                auth_reason = (
                    "invalid_token" if extract_reason == "present" else extract_reason
                )
                secret_values = (presented,) if presented else None
                if self._rate_limit_enabled:
                    allowed, retry_after = self._auth_fail_limiter.record(client_key)
                    if not allowed:
                        request = Request(scope)
                        req_id = resolve_request_id(request)
                        _log_security_event(
                            "rate_limited",
                            scope=scope,
                            request_id=req_id,
                            status_code=429,
                            reason="auth_failures_exceeded",
                            client_key=client_key,
                            retry_after=retry_after,
                        )
                        response = build_error_response(
                            429,
                            APIErrorCode.RATE_LIMITED,
                            "Too many failed authentication attempts. Please retry later.",
                            request_id=req_id,
                            secret_values=secret_values,
                        )
                        response.headers["Retry-After"] = str(retry_after)
                        await response(scope, receive, send)
                        return

                request = Request(scope)
                req_id = resolve_request_id(request)
                _log_security_event(
                    "unauthorized",
                    scope=scope,
                    request_id=req_id,
                    status_code=401,
                    reason=auth_reason,
                    client_key=client_key,
                )
                response = build_error_response(
                    401,
                    APIErrorCode.UNAUTHORIZED,
                    "Authentication is required to access this endpoint.",
                    request_id=req_id,
                    secret_values=secret_values,
                )
                response.headers["WWW-Authenticate"] = "Bearer"
                await response(scope, receive, send)
                return

        # 2. Optional per-client rate limiting for expensive endpoints.
        if self._rate_limit_enabled:
            limiter: SlidingWindowRateLimiter | None = None
            limit_scope = ""
            if method == "POST" and path.rstrip("/") == "/api/v1/query":
                limiter = self._query_limiter
                limit_scope = "query"
            elif method == "GET" and path.rstrip("/") == "/api/v1/schema":
                limiter = self._schema_limiter
                limit_scope = "schema"

            if limiter is not None:
                allowed, retry_after = limiter.check_and_record(client_key)
                if not allowed:
                    request = Request(scope)
                    req_id = resolve_request_id(request)
                    _log_security_event(
                        "rate_limited",
                        scope=scope,
                        request_id=req_id,
                        status_code=429,
                        reason=f"{limit_scope}_limit_exceeded",
                        client_key=client_key,
                        retry_after=retry_after,
                    )
                    response = build_error_response(
                        429,
                        APIErrorCode.RATE_LIMITED,
                        "Rate limit exceeded. Please wait before retrying.",
                        request_id=req_id,
                    )
                    response.headers["Retry-After"] = str(retry_after)
                    await response(scope, receive, send)
                    return

        await self.app(scope, receive, send)