"""Offline unit tests for M13 Stage 2 deployment configuration & security middleware."""

from concurrent.futures import ThreadPoolExecutor
import pathlib
from typing import Any

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
import pytest

from backend.api.dependencies import (
    get_nl2sql_service,
    get_query_executor,
    get_result_explainer,
    get_schema_introspector,
    get_sql_validator,
)
from backend.api.errors import DEFAULT_REQUEST_ID_HEADER
from backend.api.security import (
    AccessGateAndRateLimitMiddleware,
    RequestBodySizeLimitMiddleware,
    SlidingWindowRateLimiter,
)
from backend.config import SecurityConfigError, Settings
from backend.main import create_app


class _FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _make_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "_env_file": None,
        "database_url": SecretStr(
            "postgresql+psycopg://app_user:fake_pw@localhost:5432/querymate_db"
        ),
        "google_api_key": None,
        "gemini_model": None,
        "api_cors_origins": (),
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


class TestCORSEnvParsingAndAuthHeader:
    def test_json_array_and_csv_and_blank_env_parsing(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(
            "API_CORS_ORIGINS", '["https://app.vercel.app/", "https://demo.example.com"]'
        )
        assert Settings(_env_file=None).api_cors_origins == (
            "https://app.vercel.app",
            "https://demo.example.com",
        )

        monkeypatch.setenv(
            "API_CORS_ORIGINS",
            " https://one.vercel.app/ , https://two.vercel.app , https://one.vercel.app ",
        )
        assert Settings(_env_file=None).api_cors_origins == (
            "https://one.vercel.app",
            "https://two.vercel.app",
        )

        monkeypatch.setenv("API_CORS_ORIGINS", "   ")
        assert Settings(_env_file=None).api_cors_origins == ()

    @pytest.mark.parametrize(
        "bad_env",
        [
            '["https://ok.vercel.app", "*"]',
            "https://ok.vercel.app, *",
            "https://*.vercel.app",
            "https://",
            "https://user:pass@ok.vercel.app",
            "https://ok.vercel.app/path",
            "https://ok.vercel.app?x=1",
            "https://ok.vercel.app#frag",
            "https://ok.vercel.app:notaport",
            '["not-json"',
            '{"origin": "https://ok.vercel.app"}',
            "[123]",
            "ftp://bad.example.com",
        ],
    )
    def test_invalid_cors_env_values_rejected(
        self, monkeypatch: pytest.MonkeyPatch, bad_env: str
    ) -> None:
        monkeypatch.setenv("API_CORS_ORIGINS", bad_env)
        with pytest.raises(ValidationError):
            Settings(_env_file=None)

    def test_cors_preflight_allows_authorization_header(self) -> None:
        app = create_app(
            settings=_make_settings(api_cors_origins=("https://app.vercel.app",))
        )
        with TestClient(app) as client:
            resp = client.options(
                "/api/v1/query",
                headers={
                    "Origin": "https://app.vercel.app",
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "Authorization, Content-Type",
                },
            )
        assert resp.status_code == 200
        assert resp.headers.get("access-control-allow-origin") == "https://app.vercel.app"
        allow_headers = (resp.headers.get("access-control-allow-headers") or "").lower()
        assert "authorization" in allow_headers
        assert "content-type" in allow_headers


class TestAccessTokenValidation:
    def test_unset_or_blank_token_disables_gate(self) -> None:
        assert _make_settings(API_ACCESS_TOKEN=None).get_validated_api_access_token() is None
        assert _make_settings(API_ACCESS_TOKEN="   ").get_validated_api_access_token() is None

    def test_short_or_whitespace_token_rejected_without_echoing(self) -> None:
        short = "too-short-key"
        with pytest.raises(SecurityConfigError) as exc_short:
            _make_settings(API_ACCESS_TOKEN=short).get_validated_api_access_token()
        assert short not in str(exc_short.value)

        with_space = "valid_prefix_token with space"
        with pytest.raises(SecurityConfigError) as exc_space:
            _make_settings(API_ACCESS_TOKEN=with_space).get_validated_api_access_token()
        assert with_space not in str(exc_space.value)

        non_ascii = "valid_prefix_token_éééé"
        with pytest.raises(SecurityConfigError) as exc_ascii:
            _make_settings(API_ACCESS_TOKEN=non_ascii).get_validated_api_access_token()
        assert non_ascii not in str(exc_ascii.value)

        with_ctrl = "valid_prefix_token\x00extra"
        with pytest.raises(SecurityConfigError) as exc_ctrl:
            _make_settings(API_ACCESS_TOKEN=with_ctrl).get_validated_api_access_token()
        assert with_ctrl not in str(exc_ctrl.value)

    def test_valid_token_redacted_in_repr(self) -> None:
        token = "ValidDemoSecretToken_1234567890"
        settings = _make_settings(API_ACCESS_TOKEN=token)
        assert token not in repr(settings)
        assert settings.get_validated_api_access_token() is not None


class TestAccessGateMiddleware:
    def test_disabled_by_default_preserves_local_dev_behavior(self) -> None:
        fake_introspector = _FakeIntrospector()
        app = create_app(settings=_make_settings())
        app.dependency_overrides[get_schema_introspector] = lambda: fake_introspector
        with TestClient(app) as client:
            resp = client.get("/api/v1/schema")
        assert resp.status_code == 200

    def test_gate_protects_api_v1_and_exempts_health_docs_and_preflight(self) -> None:
        token = "SuperSecretDemoToken_9876543210"
        settings = _make_settings(
            API_ACCESS_TOKEN=token,
            api_cors_origins=("https://app.vercel.app",),
        )
        fake_introspector = _FakeIntrospector()
        app = create_app(settings=settings)
        app.dependency_overrides[get_schema_introspector] = lambda: fake_introspector

        with TestClient(app) as client:
            # Exempt endpoints stay reachable without Authorization
            assert client.get("/health/live").status_code == 200
            assert client.get("/openapi.json").status_code == 200
            preflight = client.options(
                "/api/v1/schema",
                headers={
                    "Origin": "https://app.vercel.app",
                    "Access-Control-Request-Method": "GET",
                    "Access-Control-Request-Headers": "Authorization",
                },
            )
            assert preflight.status_code == 200

            # Missing / malformed / wrong tokens rejected safely with CORS + X-Request-ID
            missing = client.get(
                "/api/v1/schema",
                headers={"Origin": "https://app.vercel.app"},
            )
            assert missing.status_code == 401
            assert missing.json()["error"]["code"] == "UNAUTHORIZED"
            assert missing.headers.get("www-authenticate") == "Bearer"
            assert missing.headers.get("access-control-allow-origin") == "https://app.vercel.app"
            assert DEFAULT_REQUEST_ID_HEADER in missing.headers

            basic = client.get(
                "/api/v1/schema",
                headers={"Authorization": "Basic abcdef"},
            )
            assert basic.status_code == 401

            wrong_value = "WrongPresentedSecret_ABCDE"
            wrong = client.get(
                "/api/v1/schema",
                headers={"Authorization": f"Bearer {wrong_value}"},
            )
            assert wrong.status_code == 401
            assert wrong_value not in wrong.text
            assert token not in wrong.text

            # Valid Bearer token passes cleanly (case-insensitive scheme + trim)
            ok = client.get(
                "/api/v1/schema",
                headers={"Authorization": f"bEaReR   {token}  "},
            )
            assert ok.status_code == 200

    def test_malformed_repeated_empty_headers_and_log_redaction(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        token = "SuperSecretDemoToken_LogRedaction_123"
        wrong_value = "WrongPresentedSecret_NoLog_456"
        settings = _make_settings(
            API_ACCESS_TOKEN=token,
            api_cors_origins=("https://app.vercel.app",),
        )
        app = create_app(settings=settings)
        app.dependency_overrides[get_schema_introspector] = lambda: _FakeIntrospector()

        caplog.set_level("WARNING", logger="querymate.api.security")
        with TestClient(app) as client:
            for bad_headers in (
                [("Authorization", "Bearer")],
                [("Authorization", "Bearer    ")],
                [("Authorization", f"Bearer {wrong_value}")],
                [
                    ("Authorization", f"Bearer {token}"),
                    ("Authorization", f"Bearer {wrong_value}"),
                ],
            ):
                resp = client.get("/api/v1/schema", headers=bad_headers)
                assert resp.status_code == 401
                assert resp.json()["error"]["code"] == "UNAUTHORIZED"
                assert resp.headers.get("www-authenticate") == "Bearer"
                assert DEFAULT_REQUEST_ID_HEADER in resp.headers
                assert token not in resp.text
                assert wrong_value not in resp.text
                assert "Traceback" not in resp.text
                assert "backend\\" not in resp.text and "backend/" not in resp.text

        assert len(caplog.records) == 4
        combined_logs = " ".join(rec.getMessage() for rec in caplog.records)
        assert token not in combined_logs
        assert wrong_value not in combined_logs
        assert "Bearer" not in combined_logs
        assert "testclient" not in combined_logs
        assert "client_ref=" in combined_logs

    def test_create_app_rejects_wildcard_subdomain_origin_if_bypassed(self) -> None:
        settings = _make_settings()
        object.__setattr__(settings, "api_cors_origins", ("https://*.vercel.app",))
        with pytest.raises(ValueError, match="Wildcard"):
            create_app(settings=settings)


class TestRateLimiterAndThrottling:
    def test_sliding_window_expiry_bounded_eviction_and_thread_safety(self) -> None:
        clock = _FakeClock()
        limiter = SlidingWindowRateLimiter(
            max_requests=2, window_seconds=60.0, max_clients=2, clock=clock
        )
        assert limiter.check_and_record("ip1") == (True, 0)
        assert limiter.check_and_record("ip1") == (True, 0)
        allowed, retry_after = limiter.check_and_record("ip1")
        assert allowed is False
        assert retry_after >= 1

        clock.advance(61.0)
        assert limiter.check_and_record("ip1") == (True, 0)

        # Bounded max_clients eviction keeps memory capped.
        limiter.check_and_record("ip2")
        limiter.check_and_record("ip3")
        assert len(limiter._buckets) == 2

        # Concurrent safety
        conc_limiter = SlidingWindowRateLimiter(max_requests=5, window_seconds=60.0)
        with ThreadPoolExecutor(max_workers=10) as pool:
            outcomes = list(pool.map(lambda _: conc_limiter.check_and_record("c")[0], range(20)))
        assert sum(outcomes) == 5

    def test_endpoint_rate_limiting_and_auth_failure_throttling(self) -> None:
        clock = _FakeClock()
        token = "ValidSharedDemoToken_1122334455"
        settings = _make_settings(
            API_ACCESS_TOKEN=token,
            api_rate_limit_enabled=True,
            api_rate_limit_schema_per_minute=2,
            api_rate_limit_auth_failures_per_minute=2,
            api_trust_proxy_headers=True,
        )

        mini = FastAPI()

        @mini.get("/api/v1/schema")
        def _schema() -> dict[str, str]:
            return {"ok": "yes"}

        mini.add_middleware(
            AccessGateAndRateLimitMiddleware, settings=settings, clock=clock
        )
        with TestClient(mini) as client:
            # Spoofed leftmost XFF (repeated headers & trailing empty entry) ignored;
            # rightmost non-empty client IP tracked.
            h_bad_1 = [
                ("Authorization", "Bearer wrong-1"),
                ("X-Forwarded-For", "1.1.1.1"),
                ("X-Forwarded-For", "203.0.113.10"),
            ]
            h_bad_2 = [
                ("Authorization", "Bearer wrong-2"),
                ("X-Forwarded-For", "2.2.2.2, 203.0.113.10,   "),
                ("X-Forwarded-For", "   "),
            ]
            h_good_same_ip = {
                "Authorization": f"Bearer {token}",
                "X-Forwarded-For": "3.3.3.3, 203.0.113.10",
            }
            assert client.get("/api/v1/schema", headers=h_bad_1).status_code == 401
            assert client.get("/api/v1/schema", headers=h_bad_2).status_code == 401
            throttled = client.get("/api/v1/schema", headers=h_good_same_ip)
            assert throttled.status_code == 429
            assert throttled.json()["error"]["code"] == "RATE_LIMITED"
            assert int(throttled.headers["retry-after"]) >= 1

            # Different client IP still gets its own schema bucket (limit 2).
            h_other = {
                "Authorization": f"Bearer {token}",
                "X-Forwarded-For": "203.0.113.20",
            }
            assert client.get("/api/v1/schema", headers=h_other).status_code == 200
            assert client.get("/api/v1/schema", headers=h_other).status_code == 200
            r3 = client.get("/api/v1/schema", headers=h_other)
            assert r3.status_code == 429
            assert r3.json()["error"]["code"] == "RATE_LIMITED"

            # After window expires, requests succeed again.
            clock.advance(61.0)
            assert client.get("/api/v1/schema", headers=h_other).status_code == 200

    def test_eviction_prefers_non_limited_buckets_over_throttled_attacker(self) -> None:
        clock = _FakeClock()
        limiter = SlidingWindowRateLimiter(
            max_requests=2, window_seconds=60.0, max_clients=3, clock=clock
        )
        # Attacker exhausts limit on bucket "attacker"
        assert limiter.check_and_record("attacker")[0] is True
        assert limiter.check_and_record("attacker")[0] is True
        assert limiter.is_limited("attacker")[0] is True

        # Non-limited noise keys fill remaining capacity and trigger churn
        assert limiter.check_and_record("noise-1")[0] is True
        assert limiter.check_and_record("noise-2")[0] is True
        assert limiter.check_and_record("noise-3")[0] is True
        assert len(limiter._buckets) == 3

        # Actively throttled bucket must NOT be evicted by non-limited churn
        assert limiter.is_limited("attacker")[0] is True

    def test_separate_endpoint_buckets_and_proxy_trust_default_and_ipv6_canonicalization(
        self,
    ) -> None:
        clock = _FakeClock()
        token = "ValidSeparateBucketToken_112233"

        # 1. Separate buckets: exhausting /query does not affect /schema
        sep_settings = _make_settings(
            API_ACCESS_TOKEN=token,
            api_rate_limit_enabled=True,
            api_rate_limit_query_per_minute=1,
            api_rate_limit_schema_per_minute=2,
            api_trust_proxy_headers=False,
        )
        mini = FastAPI()

        @mini.post("/api/v1/query")
        def _query() -> dict[str, str]:
            return {"ok": "query"}

        @mini.get("/api/v1/schema")
        def _schema() -> dict[str, str]:
            return {"ok": "schema"}

        mini.add_middleware(
            AccessGateAndRateLimitMiddleware, settings=sep_settings, clock=clock
        )
        with TestClient(mini) as client:
            h1 = {
                "Authorization": f"Bearer {token}",
                "X-Forwarded-For": "198.51.100.1",
            }
            h2 = {
                "Authorization": f"Bearer {token}",
                "X-Forwarded-For": "198.51.100.2",
            }
            # Query exhausted on direct client ("testclient") even when XFF differs
            assert client.post("/api/v1/query", json={}, headers=h1).status_code == 200
            r_q2 = client.post("/api/v1/query", json={}, headers=h2)
            assert r_q2.status_code == 429
            assert r_q2.json()["error"]["code"] == "RATE_LIMITED"
            assert int(r_q2.headers["retry-after"]) >= 1

            # Schema still has its own independent 2/min bucket
            assert client.get("/api/v1/schema", headers=h1).status_code == 200
            assert client.get("/api/v1/schema", headers=h1).status_code == 200
            assert client.get("/api/v1/schema", headers=h1).status_code == 429

        # 2. When proxy trust is enabled, IPv6 variants canonicalize to same bucket
        #    and malformed rightmost XFF falls back to direct client ("testclient").
        ipv6_settings = _make_settings(
            API_ACCESS_TOKEN=token,
            api_rate_limit_enabled=True,
            api_rate_limit_schema_per_minute=2,
            api_trust_proxy_headers=True,
        )
        mini6 = FastAPI()

        @mini6.get("/api/v1/schema")
        def _schema6() -> dict[str, str]:
            return {"ok": "schema6"}

        mini6.add_middleware(
            AccessGateAndRateLimitMiddleware, settings=ipv6_settings, clock=clock
        )
        with TestClient(mini6) as client:
            v6_full = {
                "Authorization": f"Bearer {token}",
                "X-Forwarded-For": "2001:0db8:0000:0000:0000:0000:0000:0001",
            }
            v6_short = {
                "Authorization": f"Bearer {token}",
                "X-Forwarded-For": "2001:db8::1",
            }
            assert client.get("/api/v1/schema", headers=v6_full).status_code == 200
            assert client.get("/api/v1/schema", headers=v6_short).status_code == 200
            assert client.get("/api/v1/schema", headers=v6_short).status_code == 429

            # Malformed rightmost XFF ignores attacker key and uses direct client
            bad_xff_1 = {
                "Authorization": f"Bearer {token}",
                "X-Forwarded-For": "203.0.113.5, not-an-ip-1",
            }
            bad_xff_2 = {
                "Authorization": f"Bearer {token}",
                "X-Forwarded-For": "203.0.113.6, not-an-ip-2",
            }
            bad_xff_3 = {
                "Authorization": f"Bearer {token}",
                "X-Forwarded-For": "203.0.113.7, not-an-ip-3",
            }
            assert client.get("/api/v1/schema", headers=bad_xff_1).status_code == 200
            assert client.get("/api/v1/schema", headers=bad_xff_2).status_code == 200
            assert client.get("/api/v1/schema", headers=bad_xff_3).status_code == 429


class TestRequestBodySizeLimitMiddleware:
    def test_content_length_and_invalid_headers_and_pass_through(self) -> None:
        app = create_app(
            settings=_make_settings(
                api_max_request_body_bytes=1024,
                api_cors_origins=("https://app.vercel.app",),
            )
        )
        # Override route dependencies so offline pass-through reaches FastAPI 422
        # validation without initializing PostgreSQL or Gemini services.
        app.dependency_overrides[get_schema_introspector] = lambda: object()
        app.dependency_overrides[get_nl2sql_service] = lambda: object()
        app.dependency_overrides[get_sql_validator] = lambda: object()
        app.dependency_overrides[get_query_executor] = lambda: object()
        app.dependency_overrides[get_result_explainer] = lambda: object()
        with TestClient(app) as client:
            # Oversized body rejected with 413 + standard envelope + CORS + X-Request-ID
            big_body = b'{"question": "' + (b"a" * 2048) + b'"}'
            resp = client.post(
                "/api/v1/query",
                content=big_body,
                headers={
                    "Content-Type": "application/json",
                    "Origin": "https://app.vercel.app",
                },
            )
            assert resp.status_code == 413
            assert resp.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"
            assert resp.headers.get("access-control-allow-origin") == "https://app.vercel.app"
            assert DEFAULT_REQUEST_ID_HEADER in resp.headers

            # Small invalid body passes middleware and reaches FastAPI 422 validation
            small = client.post(
                "/api/v1/query",
                json={"question": "x"},
            )
            assert small.status_code == 422

    @pytest.mark.anyio
    async def test_streamed_body_without_content_length_rejected_with_413(self) -> None:
        import json

        async def _echo_app(scope: Any, receive: Any, send: Any) -> None:
            while True:
                msg = await receive()
                if not msg.get("more_body", False):
                    break
            await send(
                {
                    "type": "http.response.start",
                    "status": 200,
                    "headers": [(b"content-type", b"application/json")],
                }
            )
            await send({"type": "http.response.body", "body": b'{"ok":true}'})

        mw = RequestBodySizeLimitMiddleware(_echo_app, max_body_bytes=100)
        chunks = [b"a" * 60, b"b" * 60]
        sent_messages: list[dict[str, Any]] = []

        async def _receive() -> dict[str, Any]:
            if chunks:
                body = chunks.pop(0)
                return {
                    "type": "http.request",
                    "body": body,
                    "more_body": bool(chunks),
                }
            return {"type": "http.request", "body": b"", "more_body": False}

        async def _send(msg: dict[str, Any]) -> None:
            sent_messages.append(msg)

        scope = {
            "type": "http",
            "method": "POST",
            "path": "/api/v1/query",
            "headers": [(b"content-type", b"application/json")],
            "state": {"request_id": "req_stream_413"},
        }
        await mw(scope, _receive, _send)
        assert sent_messages[0]["status"] == 413
        payload = json.loads(sent_messages[1]["body"].decode("utf-8"))
        assert payload["error"]["code"] == "PAYLOAD_TOO_LARGE"
        assert payload["error"]["request_id"] == "req_stream_413"

    @pytest.mark.anyio
    async def test_invalid_content_length_returns_400(self) -> None:
        async def _noop(scope: Any, receive: Any, send: Any) -> None:
            raise AssertionError("Downstream app must not execute")

        mw = RequestBodySizeLimitMiddleware(_noop, max_body_bytes=1024)
        sent: list[dict[str, Any]] = []

        async def _receive() -> dict[str, Any]:
            return {"type": "http.request", "body": b"", "more_body": False}

        async def _send(msg: dict[str, Any]) -> None:
            sent.append(msg)

        scope = {
            "type": "http",
            "method": "POST",
            "path": "/api/v1/query",
            "headers": [(b"content-length", b"not-a-number")],
            "state": {"request_id": "req_bad_cl"},
        }
        await mw(scope, _receive, _send)
        assert sent[0]["status"] == 400

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "headers",
        [
            [(b"content-length", b"-1")],
            [(b"content-length", b"+10")],
            [(b"content-length", b"1_000")],
            [(b"content-length", b"10, 10")],
            [(b"content-length", b"10"), (b"content-length", b"5000")],
            [(b"content-length", b"10"), (b"content-length", b"10")],
        ],
    )
    async def test_negative_malformed_and_repeated_content_length_return_400(
        self, headers: list[tuple[bytes, bytes]]
    ) -> None:
        async def _noop(scope: Any, receive: Any, send: Any) -> None:
            raise AssertionError("Downstream app must not execute")

        mw = RequestBodySizeLimitMiddleware(_noop, max_body_bytes=1024)
        sent: list[dict[str, Any]] = []

        async def _receive() -> dict[str, Any]:
            return {"type": "http.request", "body": b"", "more_body": False}

        async def _send(msg: dict[str, Any]) -> None:
            sent.append(msg)

        scope = {
            "type": "http",
            "method": "POST",
            "path": "/api/v1/query",
            "headers": headers,
            "state": {"request_id": "req_bad_cl_hdr"},
        }
        await mw(scope, _receive, _send)
        assert sent[0]["status"] == 400

    @pytest.mark.anyio
    async def test_body_size_exact_boundaries_and_uncorrupted_passthrough(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        import json

        received_bodies: list[bytes] = []

        async def _echo_app(scope: Any, receive: Any, send: Any) -> None:
            buf = bytearray()
            while True:
                msg = await receive()
                buf.extend(msg.get("body", b""))
                if not msg.get("more_body", False):
                    break
            received_bodies.append(bytes(buf))
            await send(
                {
                    "type": "http.response.start",
                    "status": 200,
                    "headers": [(b"content-type", b"application/json")],
                }
            )
            await send({"type": "http.response.body", "body": b'{"ok":true}'})

        limit = 100
        mw = RequestBodySizeLimitMiddleware(_echo_app, max_body_bytes=limit)
        caplog.set_level("WARNING", logger="querymate.api.security")

        async def _run(
            body: bytes, *, chunk_size: int | None = None, declared_cl: int | None = None
        ) -> list[dict[str, Any]]:
            sent: list[dict[str, Any]] = []
            parts = (
                [body[i : i + chunk_size] for i in range(0, len(body), chunk_size)]
                if chunk_size and body
                else [body]
            )

            async def _receive() -> dict[str, Any]:
                chunk = parts.pop(0) if parts else b""
                return {
                    "type": "http.request",
                    "body": chunk,
                    "more_body": bool(parts),
                }

            async def _send(msg: dict[str, Any]) -> None:
                sent.append(msg)

            headers: list[tuple[bytes, bytes]] = []
            if declared_cl is not None:
                headers.append((b"content-length", str(declared_cl).encode("ascii")))
            scope = {
                "type": "http",
                "method": "POST",
                "path": "/api/v1/query",
                "headers": headers,
                "state": {"request_id": "req_bound"},
            }
            await mw(scope, _receive, _send)
            return sent

        # 0 bytes, limit - 1, exact limit all pass intact
        for payload in (b"", b"a" * (limit - 1), b"b" * limit):
            out = await _run(payload, declared_cl=len(payload))
            assert out[0]["status"] == 200
            assert received_bodies[-1] == payload

        # Chunked exact limit passes intact
        exact_chunked = b"c" * limit
        out_exact = await _run(exact_chunked, chunk_size=33)
        assert out_exact[0]["status"] == 200
        assert received_bodies[-1] == exact_chunked

        # limit + 1 rejected with 413 (declared CL, chunked, and lying CL)
        over = b"d" * (limit + 1)
        for out_over in (
            await _run(over, declared_cl=len(over)),
            await _run(over, chunk_size=40),
            await _run(over, chunk_size=40, declared_cl=10),
        ):
            assert out_over[0]["status"] == 413
            parsed = json.loads(out_over[1]["body"].decode("utf-8"))
            assert parsed["error"]["code"] == "PAYLOAD_TOO_LARGE"
            assert parsed["error"]["request_id"] == "req_bound"

        # Structured security logs emitted without leaking body payload
        assert len(caplog.records) == 3
        assert "dddd" not in " ".join(r.getMessage() for r in caplog.records)


class TestDeploymentArtifactsIntegrity:
    def test_python_version_and_requirements_backend_subset(self) -> None:
        py_ver = pathlib.Path(".python-version").read_text(encoding="utf-8").strip()
        assert py_ver == "3.13.5"

        full_lines = {
            line.strip()
            for line in pathlib.Path("requirements.txt").read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        }
        backend_lines = [
            line.strip()
            for line in pathlib.Path("requirements-backend.txt").read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        assert len(backend_lines) == 55
        for line in backend_lines:
            assert "==" in line
            assert line in full_lines

        backend_names = {l.split("==", 1)[0].lower() for l in backend_lines}
        for excluded in ("streamlit", "pandas", "pyarrow", "numpy", "pytest", "langgraph"):
            assert excluded not in backend_names


class _FakeIntrospector:
    def introspect(self, schema_name: str | None = None, force_refresh: bool = False) -> Any:
        from datetime import datetime, timezone
        from backend.models.schema import DatabaseSchema

        return DatabaseSchema(
            database_name="querymate_db",
            schema_name=schema_name or "public",
            tables={},
            relationships=(),
            introspected_at=datetime(2026, 12, 28, 0, 0, tzinfo=timezone.utc),
        )