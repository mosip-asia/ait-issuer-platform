"""A real Postgres holding Certify's own schema and the Portal's reader role, for tests.

load() drops and recreates inji_certify from deploy/base/certify_init.sql (with psql, which runs its \\c), then runs
deploy/base/certify_reader.sql, as scripts/deploy.sh does. Tests then add made-up ledger rows as the superuser
(superuser()) and point the Portal at the database as certify_reader (reader_settings()).

It needs psql on PATH and a Postgres superuser through libpq's PGHOST, PGPORT, PGUSER and PGPASSWORD: CI's postgres
service sets them (.github/workflows/ci.yml). Never point it at a database you want to keep: load() drops inji_certify.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
INIT_SQL = REPO / "deploy" / "base" / "certify_init.sql"
READER_SQL = REPO / "deploy" / "base" / "certify_reader.sql"
DATABASE, READER = "inji_certify", "certify_reader"
# A made-up password for the reader role.
READER_PASSWORD = "reader-test-password"


def _server() -> str:
    host = os.environ.get("PGHOST")
    if not host:
        raise RuntimeError("PGHOST is not set: these tests need a Postgres superuser through PGHOST, PGPORT, PGUSER "
                           "and PGPASSWORD (CI's postgres service)")
    return host


def psql(*args: str, password: str | None = READER_PASSWORD) -> subprocess.CompletedProcess[str]:
    """psql as the superuser, with CERTIFY_DB_PASSWORD set to the password (unset when None)."""
    _server()
    env = {k: v for k, v in os.environ.items() if k != "CERTIFY_DB_PASSWORD"}
    if password is not None:
        env["CERTIFY_DB_PASSWORD"] = password
    return subprocess.run(["psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", *args], env=env, capture_output=True,
                          text=True, timeout=120)


def _checked(result: subprocess.CompletedProcess[str]) -> None:
    if result.returncode != 0:
        raise RuntimeError(f"psql failed ({result.returncode}): {result.stderr}")


def apply_reader_role(password: str | None = READER_PASSWORD) -> subprocess.CompletedProcess[str]:
    """Run certify_reader.sql the way scripts/deploy.sh does. The result is returned unchecked."""
    return psql("-d", DATABASE, "-f", str(READER_SQL), password=password)


def load(password: str = READER_PASSWORD) -> None:
    """A fresh inji_certify from certify_init.sql, with the reader role created by certify_reader.sql."""
    _checked(psql("-d", "postgres", "-c", f"DROP DATABASE IF EXISTS {DATABASE} WITH (FORCE)"))
    _checked(psql("-d", "postgres", "-c", f"DROP ROLE IF EXISTS {READER}"))
    _checked(psql("-d", "postgres", "-f", str(INIT_SQL)))
    _checked(apply_reader_role(password))


def superuser_sql(sql: str) -> None:
    """Run SQL in inji_certify as the superuser: made-up ledger rows, or a right given by hand."""
    _checked(psql("-d", DATABASE, "-c", sql))


def reader_settings(password: str = READER_PASSWORD) -> dict[str, str]:
    """The Portal's database settings for this server, as certify_reader."""
    return {"CERTIFY_DB_HOST": _server(), "CERTIFY_DB_NAME": DATABASE, "CERTIFY_DB_USER": READER,
            "CERTIFY_DB_PASSWORD": password}
