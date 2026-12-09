"""The Portal's read-only database role, certify_reader, on a real Postgres. Run: python3 src/portal/test_reader_role.py

deploy/base/certify_reader.sql creates and updates the role; scripts/reader-role-check.sh is the role check the guide and
CI run. Needs psql and a Postgres superuser through PGHOST, PGPORT, PGUSER and PGPASSWORD (portal/ledger_test_db.py)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from portal import ledger_test_db as pg  # noqa: E402

CHECK = pg.REPO / "scripts" / "reader-role-check.sh"
ASSERTIONS = (
    "current_user is certify_reader",
    "SELECT of the granted ledger columns works",
    "SELECT of certify.credential_config is refused",
    "INSERT into certify.ledger is refused",
    "CREATE TEMP TABLE is refused",
)


def role_check(password: str) -> subprocess.CompletedProcess[str]:
    """The role check with the psql on PATH, reaching the server through PGHOST and PGPORT, as CI runs it."""
    env = {**os.environ, "CERTIFY_DB_PASSWORD": password}
    return subprocess.run(["bash", str(CHECK), "psql"], env=env, capture_output=True, text=True, timeout=120)


def test_the_role_check_passes_every_assertion_on_a_fresh_database() -> None:
    pg.load()
    checked = role_check(pg.READER_PASSWORD)
    assert checked.returncode == 0, checked.stdout + checked.stderr
    for assertion in ASSERTIONS:
        assert f"PASS {assertion}" in checked.stdout, (assertion, checked.stdout)
    assert checked.stdout.rstrip().endswith("RESULT PASS"), checked.stdout


def main() -> None:
    test_the_role_check_passes_every_assertion_on_a_fresh_database()
    print("portal/test_reader_role.py: all tests passed")


if __name__ == "__main__":
    main()
