"""The Portal shows every time in the Installation's zone (PORTAL_TIME_ZONE). Run: python3 portal/test_time_zone.py

The zone here is Asia/Tokyo, not the AIT Installation's Asia/Bangkok, so no test can pass by accident."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_db_file = tempfile.NamedTemporaryFile(delete=False, suffix=".db")
_db_file.close()
os.environ["AIT_DEMO_DB"] = _db_file.name
os.environ["PORTAL_TIME_ZONE"] = "Asia/Tokyo"
os.environ["PORTAL_SEARCHABLE_FIELDS"] = "tokenSub"
os.environ["CERTIFY_BASE_URL"] = "http://certify-nginx/v1/certify"
os.environ["CERTIFY_DID_URL"] = "http://certify-nginx/.well-known/did.json"
# The Portal's database settings: it refuses to start without them. Nothing here reads the database.
os.environ["CERTIFY_DB_HOST"] = "database"
os.environ["CERTIFY_DB_NAME"] = "inji_certify"
os.environ["CERTIFY_DB_USER"] = "certify_reader"
os.environ["CERTIFY_DB_PASSWORD"] = "not-used-here"

from fastapi.testclient import TestClient  # noqa: E402

from portal import db, requests as req_workflow, times  # noqa: E402
from portal.fixtures import list_students  # noqa: E402
from portal.main import app  # noqa: E402

req_workflow.list_transcripts = lambda registration_no: []

STUDENT = list_students()[1]  # single-degree
DEGREE = STUDENT["degrees"][0]["degreeId"]
TOKYO = ZoneInfo("Asia/Tokyo")


def _tokyo_minute() -> str:
    return datetime.now(TOKYO).strftime("%Y-%m-%d %H:%M")


def test_the_request_queue_shows_times_in_the_installations_zone() -> None:
    db.reset_db()
    student, registrar = TestClient(app), TestClient(app)
    student.post("/student/login", data={"persona_id": STUDENT["id"]})
    before = _tokyo_minute()
    student.post("/student/request", data={"degree_id": DEGREE})
    registrar.post("/registrar/login", data={"persona_id": "registrar-001"})
    pending_page = registrar.get("/registrar").text
    registrar.post(f"/registrar/requests/{STUDENT['id']}/{DEGREE}/approve")
    after = _tokyo_minute()

    for page in (pending_page, registrar.get("/registrar").text, student.get("/student").text):
        shown = re.findall(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}) JST", page)
        assert shown, page
        assert all(t in (before, after) for t in shown), (shown, before, after)


def test_a_ledger_issue_date_without_a_zone_is_read_as_utc_and_shown_in_the_installations_zone() -> None:
    db.reset_db()
    # The real ledger's issueDate has no zone (2026-12-02 credential-tracking probe); Certify stores it in UTC.
    # The staff page's issue dates are tested through its search, against a fake Certify: portal/test_search.py.
    issued = [{"credentialId": "x", "issueDate": "2026-12-02T08:03:58.642", "revoked": False}]
    req_workflow.list_transcripts = lambda registration_no: issued
    try:
        student = TestClient(app)
        student.post("/student/login", data={"persona_id": STUDENT["id"]})
        page = student.get("/student").text
        assert "2026-12-02 17:03 JST" in page, page
    finally:
        req_workflow.list_transcripts = lambda registration_no: []


def _start_portal(zone: str | None) -> subprocess.CompletedProcess[str]:
    """Load the Portal's app the way uvicorn does (portal.main:app), in a fresh process."""
    env = {k: v for k, v in os.environ.items() if k != "PORTAL_TIME_ZONE"}
    if zone is not None:
        env["PORTAL_TIME_ZONE"] = zone
    return subprocess.run(
        [sys.executable, "-c", "import portal.main"], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60
    )


def test_the_portal_refuses_to_start_without_a_zone_naming_the_setting() -> None:
    started = _start_portal(None)
    assert started.returncode != 0 and "PORTAL_TIME_ZONE is not set" in started.stderr, started.stderr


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


def main() -> None:
    test_the_request_queue_shows_times_in_the_installations_zone()
    test_a_ledger_issue_date_without_a_zone_is_read_as_utc_and_shown_in_the_installations_zone()
    test_the_portal_refuses_to_start_without_a_zone_naming_the_setting()
    test_the_portal_refuses_to_start_with_an_invalid_zone_naming_the_setting()
    test_the_time_module_refuses_a_time_without_a_zone()
    print("portal/test_time_zone.py: all tests passed")


if __name__ == "__main__":
    main()
