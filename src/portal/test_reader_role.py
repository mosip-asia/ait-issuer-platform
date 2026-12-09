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
    "a wrong password is refused",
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


def test_rerunning_the_role_file_with_a_changed_password_updates_the_role() -> None:
    pg.load()
    applied = pg.apply_reader_role("a-changed-password")
    assert applied.returncode == 0, applied.stderr
    assert role_check("a-changed-password").returncode == 0
    old = role_check(pg.READER_PASSWORD)
    assert old.returncode != 0 and "FAIL current_user is certify_reader" in old.stdout, old.stdout
    assert old.stdout.rstrip().endswith("RESULT FAIL"), old.stdout


def test_a_password_with_quotes_and_spaces_reaches_the_role_unchanged() -> None:
    pg.load()
    password = "it's a \"pass\\word\"; DROP ROLE x; --"
    applied = pg.apply_reader_role(password)
    assert applied.returncode == 0, applied.stderr
    assert role_check(password).returncode == 0


def test_the_role_check_fails_on_a_role_that_can_write_and_rerunning_the_role_file_takes_the_right_back() -> None:
    pg.load()
    pg.superuser_sql("GRANT INSERT ON certify.ledger TO certify_reader")
    widened = role_check(pg.READER_PASSWORD)
    assert widened.returncode != 0 and "FAIL INSERT into certify.ledger is refused" in widened.stdout, widened.stdout
    assert pg.apply_reader_role().returncode == 0
    assert role_check(pg.READER_PASSWORD).returncode == 0


def test_the_role_check_inserts_nothing_even_when_the_role_can_write() -> None:
    pg.load()
    pg.superuser_sql("GRANT INSERT, SELECT ON certify.ledger TO certify_reader; "
                     "GRANT USAGE ON SEQUENCE certify.ledger_id_seq TO certify_reader")
    assert role_check(pg.READER_PASSWORD).returncode != 0
    counted = pg.psql("-d", pg.DATABASE, "-t", "-A", "-c", "SELECT count(*) FROM certify.ledger")
    assert counted.stdout.strip() == "0", counted.stdout + counted.stderr


def test_the_role_file_refuses_to_run_without_a_password_naming_the_setting() -> None:
    pg.load()
    for password in (None, ""):
        applied = pg.apply_reader_role(password)
        assert applied.returncode != 0 and "CERTIFY_DB_PASSWORD is not set" in applied.stderr, (password, applied.stderr)
    assert role_check(pg.READER_PASSWORD).returncode == 0


def main() -> None:
    test_the_role_check_passes_every_assertion_on_a_fresh_database()
    test_rerunning_the_role_file_with_a_changed_password_updates_the_role()
    test_a_password_with_quotes_and_spaces_reaches_the_role_unchanged()
    test_the_role_check_fails_on_a_role_that_can_write_and_rerunning_the_role_file_takes_the_right_back()
    test_the_role_check_inserts_nothing_even_when_the_role_can_write()
    test_the_role_file_refuses_to_run_without_a_password_naming_the_setting()
    print("portal/test_reader_role.py: all tests passed")


if __name__ == "__main__":
    main()
