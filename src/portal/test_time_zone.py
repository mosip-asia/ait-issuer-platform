"""The Portal shows every time in the Installation's zone (PORTAL_TIME_ZONE). Run: python3 portal/test_time_zone.py

The zone here is Asia/Tokyo, not the AIT Installation's Asia/Bangkok, so no test can pass by accident."""

from __future__ import annotations

import os
import re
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

from fastapi.testclient import TestClient  # noqa: E402

from portal import certify_client, db  # noqa: E402
from portal.fixtures import list_students  # noqa: E402
from portal.main import app  # noqa: E402

certify_client.list_credentials = lambda registration_no: []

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
    issued = [{"credentialId": "x", "issueDate": "2026-12-02T08:03:58.642", "revoked": False, "revocable": False}]
    certify_client.list_credentials = lambda registration_no: issued
    try:
        student, registrar = TestClient(app), TestClient(app)
        student.post("/student/login", data={"persona_id": STUDENT["id"]})
        registrar.post("/registrar/login", data={"persona_id": "registrar-001"})
        for page in (student.get("/student").text, registrar.get("/registrar").text):
            assert "2026-12-02 17:03 JST" in page, page
    finally:
        certify_client.list_credentials = lambda registration_no: []


def main() -> None:
    test_the_request_queue_shows_times_in_the_installations_zone()
    test_a_ledger_issue_date_without_a_zone_is_read_as_utc_and_shown_in_the_installations_zone()
    print("portal/test_time_zone.py: all tests passed")


if __name__ == "__main__":
    main()
