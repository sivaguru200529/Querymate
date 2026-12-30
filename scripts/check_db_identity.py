"""Temporary read-only diagnostic to verify QueryMate's active PostgreSQL identity.

Reuses the existing SQLAlchemy engine (``backend.database.get_engine()``), runs
strictly read-only queries inside a rolled-back transaction, and prints ONLY:
- ``database_user`` (``SELECT current_user;``)
- ``database_name`` (``SELECT current_database();``)
- ``ssl_in_use`` (client-side libpq ``pgconn.ssl_in_use`` boolean, or ``null``)

Security guarantees:
- Zero HTTP route exposure (not registered in ``backend.main``).
- Never prints or returns ``DATABASE_URL``, passwords, hosts, ports, or versions.
- Scrubs database errors via ``backend.database.wrap_database_error``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

# Ensure repository root is importable when invoked as a script.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from backend.config import DatabaseConfigError
from backend.database import dispose_engine, get_engine, wrap_database_error


def _detect_ssl_in_use(connection: Any) -> bool | None:
    """Return client-side libpq TLS status for psycopg3 connections when available."""
    raw_proxy = getattr(connection, "connection", None)
    driver_conn = getattr(raw_proxy, "driver_connection", None)
    if driver_conn is None:
        driver_conn = raw_proxy
    pgconn = getattr(driver_conn, "pgconn", None)
    ssl_flag = getattr(pgconn, "ssl_in_use", None)
    if isinstance(ssl_flag, bool):
        return ssl_flag
    if isinstance(ssl_flag, int):
        return bool(ssl_flag)
    return None


def inspect_database_identity(engine: Engine | None = None) -> dict[str, Any]:
    """Return ``database_user``, ``database_name``, and ``ssl_in_use`` safely."""
    target_engine = engine
    try:
        if target_engine is None:
            target_engine = get_engine()
        with target_engine.connect() as conn:
            tx = conn.begin()
            try:
                conn.exec_driver_sql("SET TRANSACTION READ ONLY")
                db_user = conn.execute(text("SELECT current_user;")).scalar_one()
                db_name = conn.execute(text("SELECT current_database();")).scalar_one()
                ssl_in_use = _detect_ssl_in_use(conn)
            finally:
                try:
                    tx.rollback()
                except Exception:
                    pass
        return {
            "database_user": str(db_user),
            "database_name": str(db_name),
            "ssl_in_use": ssl_in_use,
        }
    except (DatabaseConfigError, SQLAlchemyError) as exc:
        raise wrap_database_error(exc, engine=target_engine) from None


def main() -> int:
    try:
        result = inspect_database_identity()
    except Exception as exc:
        print(
            json.dumps(
                {
                    "error": "Database identity diagnostic failed.",
                    "error_type": type(exc).__name__,
                }
            ),
            file=sys.stderr,
        )
        return 1
    finally:
        dispose_engine()

    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())