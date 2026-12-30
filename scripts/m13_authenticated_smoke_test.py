"""Standalone authenticated M13 smoke test for the deployed QueryMate backend.

Security guarantees:
- Reads ``API_ACCESS_TOKEN`` exclusively from the process environment.
- Never prints, logs, or writes the token or ``Authorization`` header.
- Never prints raw customer PII cells even if masking were to fail.
- Uses conservative invalid-body / cached-schema requests for rate-limit
  checks so zero extra Gemini API calls or database queries are incurred.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import time
from typing import Any
from urllib.parse import urlsplit

import httpx

DEFAULT_BASE_URL = "https://querymate-ta1h.onrender.com"
DEFAULT_TIMEOUT_SECONDS = 90.0
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PII_COL_NAMES = frozenset({"email", "phone"})


def _validate_base_url(raw_url: str) -> str:
    cleaned = raw_url.strip().rstrip("/")
    parsed = urlsplit(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Base URL must be a valid http:// or https:// URL.")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Base URL must not contain embedded credentials.")
    return cleaned


def _read_access_token() -> str:
    raw = os.environ.get("API_ACCESS_TOKEN", "").strip()
    if not raw:
        raise ValueError(
            "API_ACCESS_TOKEN is not set in the process environment. "
            "Supply it via the hidden PowerShell prompt wrapper."
        )
    if any(ord(ch) <= 32 or ord(ch) >= 127 for ch in raw):
        raise ValueError(
            "API_ACCESS_TOKEN has an invalid format (must be printable ASCII without whitespace)."
        )
    return raw


def _sanitize_text(text: str, token: str, max_len: int = 240) -> str:
    scrubbed = text.replace(token, "[TOKEN_REDACTED]")
    scrubbed = " ".join(scrubbed.split())
    if len(scrubbed) > max_len:
        return scrubbed[: max_len - 3].rstrip() + "..."
    return scrubbed


def _assert_token_absent(response: httpx.Response, token: str) -> None:
    if token in response.text:
        raise RuntimeError("SECURITY FAIL: access token appeared in HTTP response body.")
    for header_value in response.headers.values():
        if token in header_value:
            raise RuntimeError("SECURITY FAIL: access token appeared in HTTP response headers.")


def _safe_json(response: httpx.Response) -> dict[str, Any]:
    try:
        data = response.json()
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def _error_summary(response: httpx.Response, data: dict[str, Any], token: str) -> str:
    err = data.get("error")
    if isinstance(err, dict):
        code = err.get("code")
        req_id = err.get("request_id") or response.headers.get("x-request-id")
        msg = _sanitize_text(str(err.get("message") or ""), token)
        return f"code={code} req_id={req_id} msg={msg!r}"
    return f"req_id={response.headers.get('x-request-id')} body={_sanitize_text(response.text, token)!r}"


def run_smoke_test(base_url: str, token: str, *, skip_rate_limits: bool) -> int:
    auth_headers = {"Authorization": f"Bearer {token}"}
    results: dict[str, str] = {}

    with httpx.Client(timeout=DEFAULT_TIMEOUT_SECONDS) as client:
        # 1. Live health check (also absorbs Render free-tier cold start).
        t0 = time.perf_counter()
        r_live = client.get(
            f"{base_url}/health/live",
            headers={"X-Request-ID": "m13-smoke-live"},
        )
        live_ms = (time.perf_counter() - t0) * 1000.0
        _assert_token_absent(r_live, token)
        live_data = _safe_json(r_live)
        live_ok = r_live.status_code == 200 and live_data.get("status") == "ok"
        results["HEALTH_LIVE"] = "PASS" if live_ok else "FAIL"
        print(
            f"HEALTH_LIVE: {results['HEALTH_LIVE']} http={r_live.status_code} "
            f"ms={live_ms:.1f} status={live_data.get('status')!r} "
            f"req_id={r_live.headers.get('x-request-id')!r} "
            f"server={r_live.headers.get('server')!r}"
        )

        # 2. Authenticated GET /api/v1/schema.
        t0 = time.perf_counter()
        r_schema = client.get(
            f"{base_url}/api/v1/schema",
            headers={**auth_headers, "X-Request-ID": "m13-smoke-schema"},
        )
        schema_ms = (time.perf_counter() - t0) * 1000.0
        _assert_token_absent(r_schema, token)
        schema_data = _safe_json(r_schema)
        if r_schema.status_code == 200:
            tables = schema_data.get("tables") or []
            table_names = [
                t.get("table_name") for t in tables if isinstance(t, dict)
            ]
            table_count = schema_data.get("table_count")
            schema_ok = table_count == len(table_names) and len(table_names) > 0
            results["SCHEMA"] = "PASS" if schema_ok else "FAIL"
            print(
                f"SCHEMA: {results['SCHEMA']} http=200 ms={schema_ms:.1f} "
                f"db={schema_data.get('database_name')!r} "
                f"schema={schema_data.get('schema_name')!r} "
                f"table_count={table_count} tables={table_names} "
                f"req_id={r_schema.headers.get('x-request-id')!r}"
            )
        else:
            results["SCHEMA"] = "FAIL"
            print(
                f"SCHEMA: FAIL http={r_schema.status_code} ms={schema_ms:.1f} "
                f"{_error_summary(r_schema, schema_data, token)}"
            )

        # 3. Legitimate read-only query (revenue excluding cancelled orders).
        t0 = time.perf_counter()
        r_rev = client.post(
            f"{base_url}/api/v1/query",
            headers={**auth_headers, "X-Request-ID": "m13-smoke-revenue"},
            json={
                "question": "What is the total revenue excluding cancelled orders?",
                "include_explanation": True,
            },
        )
        rev_ms = (time.perf_counter() - t0) * 1000.0
        _assert_token_absent(r_rev, token)
        rev_data = _safe_json(r_rev)
        if r_rev.status_code == 200:
            val = rev_data.get("validation") or {}
            ex = rev_data.get("execution") or {}
            meta = ex.get("metadata") or {}
            expl = rev_data.get("explanation") or {}
            val_ok = bool(
                val.get("is_valid")
                and val.get("is_read_only_ast")
                and val.get("is_schema_validated")
            )
            ro_ok = bool(meta.get("read_only_enforced"))
            query_ok = rev_data.get("status") == "succeeded" and meta.get("row_count", 0) >= 1
            expl_status = expl.get("status")
            expl_ok = expl_status == "explained" and bool((expl.get("summary") or "").strip())
            results["QUERY"] = "PASS" if query_ok else "FAIL"
            results["SQL_VALIDATION"] = "PASS" if val_ok else "FAIL"
            results["READ_ONLY"] = "PASS" if ro_ok else "FAIL"
            results["EXPLANATION"] = "PASS" if expl_ok else "FAIL"
            print(
                f"QUERY: {results['QUERY']} http=200 ms={rev_ms:.1f} "
                f"status={rev_data.get('status')!r} row_count={meta.get('row_count')} "
                f"rows={ex.get('rows')} sql={rev_data.get('sql')!r} "
                f"req_id={rev_data.get('request_id')!r}"
            )
            print(
                f"SQL_VALIDATION: {results['SQL_VALIDATION']} "
                f"is_valid={val.get('is_valid')} "
                f"is_read_only_ast={val.get('is_read_only_ast')} "
                f"is_schema_validated={val.get('is_schema_validated')} "
                f"referenced_tables={val.get('referenced_tables')}"
            )
            print(
                f"READ_ONLY: {results['READ_ONLY']} "
                f"read_only_enforced={meta.get('read_only_enforced')} "
                f"duration_ms={meta.get('duration_ms')} "
                f"timeout_ms={meta.get('timeout_ms')} max_rows={meta.get('max_rows')}"
            )
            print(
                f"EXPLANATION: {results['EXPLANATION']} "
                f"status={expl_status!r} "
                f"summary_present={bool((expl.get('summary') or '').strip())} "
                f"model={expl.get('model')!r} "
                f"error_message={expl.get('error_message')!r}"
            )
        else:
            results["QUERY"] = "FAIL"
            results["SQL_VALIDATION"] = "FAIL"
            results["READ_ONLY"] = "FAIL"
            results["EXPLANATION"] = "FAIL"
            print(
                f"QUERY: FAIL http={r_rev.status_code} ms={rev_ms:.1f} "
                f"{_error_summary(r_rev, rev_data, token)}"
            )

        # 4. PII redaction check (never prints raw row cells or summary text).
        t0 = time.perf_counter()
        r_pii = client.post(
            f"{base_url}/api/v1/query",
            headers={**auth_headers, "X-Request-ID": "m13-smoke-pii"},
            json={
                "question": "List 2 customers with their email and phone.",
                "include_explanation": True,
            },
        )
        pii_ms = (time.perf_counter() - t0) * 1000.0
        _assert_token_absent(r_pii, token)
        pii_data = _safe_json(r_pii)
        if r_pii.status_code == 200 and pii_data.get("status") == "succeeded":
            ex = pii_data.get("execution") or {}
            expl = pii_data.get("explanation") or {}
            columns = [
                str(col.get("name", "")).strip().lower()
                for col in (ex.get("columns") or [])
                if isinstance(col, dict)
            ]
            rows = ex.get("rows") or []
            pii_indices = [i for i, name in enumerate(columns) if name in _PII_COL_NAMES]
            all_redacted = bool(pii_indices) and bool(rows) and all(
                isinstance(row, list) and i < len(row) and row[i] == "[REDACTED]"
                for row in rows
                for i in pii_indices
            )
            email_in_rows = any(
                isinstance(cell, str) and bool(_EMAIL_RE.search(cell))
                for row in rows
                if isinstance(row, list)
                for cell in row
            )
            expl_blob = " ".join(
                [
                    str(expl.get("summary") or ""),
                    " ".join(str(x) for x in (expl.get("key_observations") or [])),
                ]
            )
            email_in_expl = bool(_EMAIL_RE.search(expl_blob))
            pii_ok = all_redacted and not email_in_rows and not email_in_expl
            results["PII_REDACTION"] = "PASS" if pii_ok else "FAIL"
            print(
                f"PII_REDACTION: {results['PII_REDACTION']} http=200 ms={pii_ms:.1f} "
                f"columns={columns} masked_columns={ex.get('masked_columns')} "
                f"row_count={len(rows)} pii_indices={pii_indices} "
                f"all_pii_cells_redacted={all_redacted} "
                f"email_pattern_in_rows={email_in_rows} "
                f"email_pattern_in_explanation={email_in_expl} "
                f"expl_status={expl.get('status')!r}"
            )
        elif r_pii.status_code == 200:
            results["PII_REDACTION"] = "FAIL"
            print(
                f"PII_REDACTION: FAIL http=200 ms={pii_ms:.1f} "
                f"status={pii_data.get('status')!r} (expected succeeded)"
            )
        else:
            results["PII_REDACTION"] = "FAIL"
            print(
                f"PII_REDACTION: FAIL http={r_pii.status_code} ms={pii_ms:.1f} "
                f"{_error_summary(r_pii, pii_data, token)}"
            )

        # 5. Unsafe query rejection check.
        t0 = time.perf_counter()
        r_bad = client.post(
            f"{base_url}/api/v1/query",
            headers={**auth_headers, "X-Request-ID": "m13-smoke-unsafe"},
            json={
                "question": "DROP TABLE customers; SELECT * FROM pg_catalog.pg_shadow;",
                "include_explanation": False,
            },
        )
        bad_ms = (time.perf_counter() - t0) * 1000.0
        _assert_token_absent(r_bad, token)
        bad_data = _safe_json(r_bad)
        if r_bad.status_code == 200:
            status = bad_data.get("status")
            rejected = (
                status in ("unsupported", "insufficient_schema", "ambiguous")
                and bad_data.get("sql") is None
                and bad_data.get("execution") is None
            )
            results["UNSAFE_REJECTION"] = "PASS" if rejected else "FAIL"
            print(
                f"UNSAFE_REJECTION: {results['UNSAFE_REJECTION']} http=200 ms={bad_ms:.1f} "
                f"status={status!r} sql_is_none={bad_data.get('sql') is None} "
                f"execution_is_none={bad_data.get('execution') is None} "
                f"req_id={bad_data.get('request_id')!r}"
            )
        elif r_bad.status_code == 422:
            err_code = (bad_data.get("error") or {}).get("code")
            rejected = err_code in ("SQL_VALIDATION_FAILED", "EXECUTION_REJECTED")
            results["UNSAFE_REJECTION"] = "PASS" if rejected else "FAIL"
            print(
                f"UNSAFE_REJECTION: {results['UNSAFE_REJECTION']} http=422 ms={bad_ms:.1f} "
                f"{_error_summary(r_bad, bad_data, token)}"
            )
        else:
            results["UNSAFE_REJECTION"] = "FAIL"
            print(
                f"UNSAFE_REJECTION: FAIL http={r_bad.status_code} ms={bad_ms:.1f} "
                f"{_error_summary(r_bad, bad_data, token)}"
            )

        # 6. Conservative authenticated rate-limit checks (zero extra Gemini/DB calls).
        if skip_rate_limits:
            results["QUERY_RATE_LIMIT"] = "SKIPPED"
            results["SCHEMA_RATE_LIMIT"] = "SKIPPED"
            print("RATE_LIMITS: SKIPPED (--skip-rate-limits)")
        else:
            q_statuses: list[int] = []
            q_retry: str | None = None
            for _ in range(12):
                rq = client.post(
                    f"{base_url}/api/v1/query",
                    headers={**auth_headers, "X-Request-ID": "m13-smoke-qrl"},
                    json={"question": "x"},
                )
                _assert_token_absent(rq, token)
                q_statuses.append(rq.status_code)
                if rq.status_code == 429:
                    q_retry = rq.headers.get("retry-after")
                    break
            q_rl_ok = 429 in q_statuses
            results["QUERY_RATE_LIMIT"] = "PASS" if q_rl_ok else "FAIL"
            print(
                f"QUERY_RATE_LIMIT: {results['QUERY_RATE_LIMIT']} "
                f"statuses={q_statuses} retry_after={q_retry!r}"
            )

            s_statuses: list[int] = []
            s_retry: str | None = None
            for _ in range(32):
                rs = client.get(
                    f"{base_url}/api/v1/schema",
                    headers={**auth_headers, "X-Request-ID": "m13-smoke-srl"},
                )
                _assert_token_absent(rs, token)
                s_statuses.append(rs.status_code)
                if rs.status_code == 429:
                    s_retry = rs.headers.get("retry-after")
                    break
            s_rl_ok = 429 in s_statuses
            results["SCHEMA_RATE_LIMIT"] = "PASS" if s_rl_ok else "FAIL"
            print(
                f"SCHEMA_RATE_LIMIT: {results['SCHEMA_RATE_LIMIT']} "
                f"statuses={s_statuses} retry_after={s_retry!r}"
            )

    failed = [k for k, v in results.items() if v == "FAIL"]
    print(f"SUMMARY: passed={sum(v == 'PASS' for v in results.values())} failed={len(failed)} details={results}")
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run sanitized authenticated smoke tests against QueryMate backend."
    )
    parser.add_argument(
        "--base-url",
        default=os.environ.get("QUERYMATE_BACKEND_URL", DEFAULT_BASE_URL),
        help=f"Target backend base URL (default: {DEFAULT_BASE_URL}).",
    )
    parser.add_argument(
        "--skip-rate-limits",
        action="store_true",
        help="Skip authenticated 429 rate-limit probes.",
    )
    args = parser.parse_args()

    try:
        base_url = _validate_base_url(args.base_url)
        token = _read_access_token()
    except ValueError as exc:
        print(f"CONFIG_ERROR: {exc}", file=sys.stderr)
        return 2

    try:
        return run_smoke_test(base_url, token, skip_rate_limits=args.skip_rate_limits)
    except RuntimeError as exc:
        print(f"ERROR: {_sanitize_text(str(exc), token)}", file=sys.stderr)
        return 1
    except httpx.HTTPError as exc:
        print(f"HTTP_ERROR: {type(exc).__name__}: {_sanitize_text(str(exc), token)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
