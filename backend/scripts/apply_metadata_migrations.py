"""Controlled CLI runner for QueryMate metadata SQL migrations (M14 Stage 3.5.1).

Usage (administrative credentials supplied ONLY via private environment vars):
    METADATA_ADMIN_DATABASE_URL="postgresql+psycopg://..." \\
        python -m backend.scripts.apply_metadata_migrations --status

    METADATA_ADMIN_DATABASE_URL="postgresql+psycopg://..." \\
    METADATA_APP_PASSWORD="..." \\
        python -m backend.scripts.apply_metadata_migrations --apply

    METADATA_ADMIN_DATABASE_URL="postgresql+psycopg://..." \\
        python -m backend.scripts.apply_metadata_migrations --rollback --confirm-rollback

Safety guarantees:
- Never reads or falls back to DATABASE_URL or querymate_app.
- Never runs automatically at FastAPI startup.
- Verifies connected database identity and refuses non-admin runtime roles.
- Passes METADATA_APP_PASSWORD strictly via parameterized transaction-local
  ``set_config('querymate.meta_app_password', %s, true)`` (never interpolated
  into SQL strings and never printed or logged).
- Reports explicit migration state: NOT_APPLIED, ALREADY_APPLIED, APPLIED, FAILED.
"""

import argparse
import os
from pathlib import Path
import sys
from urllib.parse import urlsplit, urlunsplit

import psycopg
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "database" / "migrations"
APPLY_SQL_PATH = MIGRATIONS_DIR / "001_create_query_persistence.sql"
ROLLBACK_SQL_PATH = MIGRATIONS_DIR / "001_rollback_query_persistence.sql"
MIGRATION_VERSION = "001"


def _normalize_libpq_url(raw_url: str) -> str:
    """Convert SQLAlchemy ``postgresql+psycopg://`` URL to libpq ``postgresql://``."""
    cleaned = raw_url.strip()
    if not cleaned:
        raise ValueError("METADATA_ADMIN_DATABASE_URL is required.")
    try:
        parsed_sa = make_url(cleaned)
    except ArgumentError:
        raise ValueError("METADATA_ADMIN_DATABASE_URL has an invalid format.") from None
    if parsed_sa.drivername not in ("postgresql+psycopg", "postgresql"):
        raise ValueError(
            "METADATA_ADMIN_DATABASE_URL must use postgresql+psycopg or postgresql."
        )
    if not parsed_sa.host or not parsed_sa.database:
        raise ValueError(
            "METADATA_ADMIN_DATABASE_URL must specify both host and database."
        )
    username = (parsed_sa.username or "").strip().split(".", 1)[0].lower()
    if username in ("querymate_app", "querymate_meta_app"):
        raise ValueError(
            "Refusing to run migrations with runtime role "
            f"'{username}'. Provide an administrative migration role."
        )

    parts = urlsplit(cleaned)
    scheme = "postgresql"
    return urlunsplit((scheme, parts.netloc, parts.path, parts.query, parts.fragment))


def _check_migration_status(conn: psycopg.Connection) -> str:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT EXISTS (
                SELECT 1
                FROM information_schema.tables
                WHERE table_schema = 'querymate_meta'
                  AND table_name = 'schema_migrations'
            )
            """
        )
        has_table = bool(cur.fetchone()[0])
        if not has_table:
            return "NOT_APPLIED"
        cur.execute(
            "SELECT 1 FROM querymate_meta.schema_migrations WHERE version = %s",
            (MIGRATION_VERSION,),
        )
        return "ALREADY_APPLIED" if cur.fetchone() is not None else "NOT_APPLIED"


def _verify_admin_identity(conn: psycopg.Connection) -> tuple[str, str]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT current_database(), current_user,
                   has_database_privilege(current_user, current_database(), 'CREATE')
            """
        )
        db_name, user_name, can_create = cur.fetchone()
    if str(user_name).lower() in ("querymate_app", "querymate_meta_app"):
        raise RuntimeError(
            f"Connected role '{user_name}' is a runtime role and cannot run migrations."
        )
    if not can_create:
        raise RuntimeError(
            f"Connected role '{user_name}' lacks CREATE privilege on database '{db_name}'."
        )
    return str(db_name), str(user_name)


def _strip_outer_tx_statements(sql_text: str) -> str:
    """Remove standalone BEGIN;/COMMIT; lines when script manages transaction directly."""
    filtered: list[str] = []
    for line in sql_text.splitlines():
        stripped = line.strip().upper()
        if stripped in ("BEGIN;", "COMMIT;"):
            continue
        filtered.append(line)
    return "\n".join(filtered)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Apply or inspect QueryMate metadata persistence migrations."
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--status", action="store_true", help="Check migration status.")
    group.add_argument("--apply", action="store_true", help="Apply migration 001.")
    group.add_argument("--rollback", action="store_true", help="Rollback migration 001.")
    parser.add_argument(
        "--confirm-rollback",
        action="store_true",
        help="Explicitly confirm dropping querymate_meta tables during rollback.",
    )
    args = parser.parse_args(argv)

    if args.rollback and not args.confirm_rollback:
        print("FAILED: --rollback requires --confirm-rollback.", file=sys.stderr)
        return 2

    raw_admin_url = os.environ.get("METADATA_ADMIN_DATABASE_URL", "")
    try:
        libpq_url = _normalize_libpq_url(raw_admin_url)
    except ValueError as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 2

    try:
        with psycopg.connect(libpq_url, autocommit=False, connect_timeout=10) as conn:
            db_name, user_name = _verify_admin_identity(conn)
            status = _check_migration_status(conn)
            conn.rollback()

            print(f"IDENTITY database={db_name} user={user_name}")
            if args.status:
                print(f"MIGRATION_001_STATUS={status}")
                return 0

            if args.apply:
                if status == "ALREADY_APPLIED":
                    print("MIGRATION_001_STATUS=ALREADY_APPLIED")
                    return 0
                sql_body = _strip_outer_tx_statements(
                    APPLY_SQL_PATH.read_text(encoding="utf-8")
                )
                meta_password = os.environ.get("METADATA_APP_PASSWORD", "").strip()
                try:
                    with conn.cursor() as cur:
                        if meta_password:
                            cur.execute(
                                "SELECT set_config('querymate.meta_app_password', %s, true)",
                                (meta_password,),
                            )
                        cur.execute(sql_body, prepare=False)
                    conn.commit()
                    print("MIGRATION_001_STATUS=APPLIED")
                    return 0
                except Exception as exc:
                    conn.rollback()
                    print(f"MIGRATION_001_STATUS=FAILED error_type={type(exc).__name__}", file=sys.stderr)
                    return 1

            if args.rollback:
                if status == "NOT_APPLIED":
                    print("MIGRATION_001_STATUS=NOT_APPLIED")
                    return 0
                sql_body = _strip_outer_tx_statements(
                    ROLLBACK_SQL_PATH.read_text(encoding="utf-8")
                )
                try:
                    with conn.cursor() as cur:
                        cur.execute(sql_body, prepare=False)
                    conn.commit()
                    print("MIGRATION_001_STATUS=ROLLED_BACK")
                    return 0
                except Exception as exc:
                    conn.rollback()
                    print(f"MIGRATION_001_STATUS=FAILED error_type={type(exc).__name__}", file=sys.stderr)
                    return 1
    except Exception as exc:
        print(f"FAILED error_type={type(exc).__name__}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
