"""The Portal shows every time in the Installation's zone (PORTAL_TIME_ZONE). Run: python3 portal/test_time_zone.py

The zone here is Asia/Tokyo, not the AIT Installation's Asia/Bangkok, so no test can pass by accident."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_db_file = tempfile.NamedTemporaryFile(delete=False, suffix=".db")
_db_file.close()
os.environ["PORTAL_DB"] = _db_file.name
os.environ["PORTAL_TIME_ZONE"] = "Asia/Tokyo"
os.environ["INJI_WEB_URL"] = "http://wallet.localhost"
os.environ["INJI_VERIFY_URL"] = "http://verifier.localhost"
os.environ["AUTH_SERVER_PUBLIC_URL"] = "http://auth.localhost/realms/ait"
os.environ["AUTH_SERVER_WALLET_CLIENT_ID"] = "wallet-demo"
os.environ["CERTIFY_BASE_URL"] = "http://certify-nginx/v1/certify"
os.environ["CERTIFY_DID_URL"] = "http://certify-nginx/.well-known/did.json"
# The Portal's database settings: it refuses to start without them. Nothing here reads the database.
os.environ["CERTIFY_DB_HOST"] = "database"
os.environ["CERTIFY_DB_NAME"] = "inji_certify"
os.environ["CERTIFY_DB_USER"] = "certify_reader"
os.environ["CERTIFY_DB_PASSWORD"] = "not-used-here"

from fastapi.testclient import TestClient  # noqa: E402

from portal import db, requests as req_workflow, times  # noqa: E402
from portal.credentials import CredentialRow  # noqa: E402
from portal.fixtures import single_degree_student  # noqa: E402
from portal.main import app  # noqa: E402

req_workflow.list_transcripts = lambda registration_no: []

SINGLE_DEGREE_STUDENT = single_degree_student()
DEGREE = SINGLE_DEGREE_STUDENT["degrees"][0]["degreeId"]
TOKYO = ZoneInfo("Asia/Tokyo")


def _tokyo_minute() -> str:
    return datetime.now(TOKYO).strftime("%Y-%m-%d %H:%M")


def test_the_request_queue_shows_times_in_the_installations_zone() -> None:
    db.reset_db()
    student, registrar = TestClient(app), TestClient(app)
    student.post("/student/login", data={"persona_id": SINGLE_DEGREE_STUDENT["id"]})
    before = _tokyo_minute()
    student.post("/student/request", data={"degree_id": DEGREE})
    registrar.post("/registrar/login", data={"persona_id": "registrar-001"})
    pending_page = registrar.get("/registrar").text
    registrar.post(f"/registrar/requests/{SINGLE_DEGREE_STUDENT['id']}/{DEGREE}/approve")
    after = _tokyo_minute()

    for page in (pending_page, registrar.get("/registrar").text, student.get("/student").text):
        shown = re.findall(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}) JST", page)
        assert shown, page
        assert all(t in (before, after) for t in shown), (shown, before, after)


def test_a_ledger_issue_date_without_a_zone_is_read_as_utc_and_shown_in_the_installations_zone() -> None:
    db.reset_db()
    # The real ledger's issueDate has no zone (2026-12-02 credential-tracking probe); Certify stores it in UTC.
    issued = [{"credentialId": "x", "issueDate": "2026-12-02T08:03:58.642", "revoked": False}]
    req_workflow.list_transcripts = lambda registration_no: issued
    try:
        student = TestClient(app)
        student.post("/student/login", data={"persona_id": SINGLE_DEGREE_STUDENT["id"]})
        page = student.get("/student").text
        assert "2026-12-02 17:03 JST" in page, page
    finally:
        req_workflow.list_transcripts = lambda registration_no: []


def _start_portal(zone: str | None, unset_setting: str = "") -> subprocess.CompletedProcess[str]:
    """Load the Portal's app the way uvicorn does (portal.main:app), in a fresh process."""
    env = {k: v for k, v in os.environ.items() if k not in ("PORTAL_TIME_ZONE", unset_setting)}
    if zone is not None:
        env["PORTAL_TIME_ZONE"] = zone
    return subprocess.run(
        [sys.executable, "-c", "import portal.main"], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60
    )


def test_the_portal_refuses_to_start_without_a_zone_naming_the_setting() -> None:
    started = _start_portal(None)
    assert started.returncode != 0 and "PORTAL_TIME_ZONE is not set" in started.stderr, started.stderr


def test_the_portal_refuses_to_start_without_its_request_database_naming_the_setting() -> None:
    started = _start_portal("Asia/Tokyo", unset_setting="PORTAL_DB")
    assert started.returncode != 0 and "PORTAL_DB is not set" in started.stderr, started.stderr


def test_the_portal_refuses_to_start_without_each_of_its_urls_naming_the_setting() -> None:
    for setting in ("INJI_WEB_URL", "INJI_VERIFY_URL", "AUTH_SERVER_PUBLIC_URL", "AUTH_SERVER_WALLET_CLIENT_ID"):
        started = _start_portal("Asia/Tokyo", unset_setting=setting)
        assert started.returncode != 0 and f"{setting} is not set" in started.stderr, (setting, started.stderr)


def test_the_portal_refuses_to_start_with_an_invalid_zone_naming_the_setting() -> None:
    started = _start_portal("Mars/Olympus_Mons")
    assert started.returncode != 0, started.stderr
    assert "PORTAL_TIME_ZONE='Mars/Olympus_Mons' is not an IANA time zone" in started.stderr, started.stderr


def test_the_time_module_refuses_a_time_without_a_zone() -> None:
    try:
        times.parse("2026-12-02T08:03:58")
    except ValueError as exc:
        assert "without a zone" in str(exc)
    else:
        raise AssertionError("a time without a zone was accepted")


def test_a_credential_row_refuses_an_issue_time_that_isnt_utc() -> None:
    for issued in (datetime(2026, 12, 2, 8, 3), datetime(2026, 12, 2, 17, 3, tzinfo=TOKYO)):
        try:
            CredentialRow("AIT Transcript", "x", issued, None)
        except ValueError as exc:
            assert "not UTC" in str(exc), exc
        else:
            raise AssertionError(f"a credential row took {issued!r}")
    CredentialRow("AIT Transcript", "x", datetime(2026, 12, 2, 8, 3, tzinfo=timezone.utc), None)


def main() -> None:
    test_the_request_queue_shows_times_in_the_installations_zone()
    test_a_ledger_issue_date_without_a_zone_is_read_as_utc_and_shown_in_the_installations_zone()
    test_the_portal_refuses_to_start_without_a_zone_naming_the_setting()
    test_the_portal_refuses_to_start_without_its_request_database_naming_the_setting()
    test_the_portal_refuses_to_start_without_each_of_its_urls_naming_the_setting()
    test_the_portal_refuses_to_start_with_an_invalid_zone_naming_the_setting()
    test_the_time_module_refuses_a_time_without_a_zone()
    test_a_credential_row_refuses_an_issue_time_that_isnt_utc()
    print("portal/test_time_zone.py: all tests passed")


if __name__ == "__main__":
    main()
