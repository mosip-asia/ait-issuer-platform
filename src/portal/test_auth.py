"""Phase 2 auth tests (PLAN.md). Run: python3 portal/test_auth.py"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_db_file = tempfile.NamedTemporaryFile(delete=False, suffix=".db")
_db_file.close()
os.environ["PORTAL_DB"] = _db_file.name
os.environ["PORTAL_TIME_ZONE"] = "Asia/Bangkok"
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

from portal import db  # noqa: E402
from portal.fixtures import list_students  # noqa: E402
from portal.main import app  # noqa: E402

db.reset_db()
client = TestClient(app)

STUDENT_A = list_students()[0]
STUDENT_B = list_students()[1]


def _login_student(c: TestClient, student_id: str) -> None:
    r = c.post("/student/login", data={"persona_id": student_id}, follow_redirects=False)
    assert r.status_code == 303


def _login_registrar(c: TestClient) -> None:
    r = c.post("/registrar/login", data={"persona_id": "registrar-001"}, follow_redirects=False)
    assert r.status_code == 303


def test_student_login_shows_own_transcript_summary() -> None:
    c = TestClient(app)
    _login_student(c, STUDENT_A["id"])
    home = c.get("/student")
    assert home.status_code == 200
    assert STUDENT_A["fullName"] in home.text
    assert STUDENT_A["degrees"][0]["academicProgram"] in home.text


def test_registrar_login_shows_the_search_for_issued_credentials() -> None:
    c = TestClient(app)
    _login_registrar(c)
    home = c.get("/registrar")
    assert home.status_code == 200
    assert "Issued credentials" in home.text


def test_unknown_student_persona_rejected() -> None:
    c = TestClient(app)
    r = c.post("/student/login", data={"persona_id": "not-a-real-student"}, follow_redirects=False)
    assert r.status_code == 400
    unauth = c.get("/student", follow_redirects=False)
    assert unauth.status_code in (303, 307)
    follow = c.get("/student", follow_redirects=True)
    assert "/student/login" in follow.url.path


def test_student_without_session_redirects_to_login() -> None:
    c = TestClient(app)
    r = c.get("/student", follow_redirects=False)
    assert r.status_code in (303, 307)
    assert r.headers["location"].endswith("/student/login")


def test_cross_portal_isolation() -> None:
    c_student = TestClient(app)
    _login_student(c_student, STUDENT_A["id"])
    r = c_student.get("/registrar", follow_redirects=False)
    assert r.status_code in (303, 307)
    assert "/registrar/login" in r.headers["location"]

    c_reg = TestClient(app)
    _login_registrar(c_reg)
    r2 = c_reg.get("/student", follow_redirects=False)
    assert r2.status_code in (303, 307)
    assert "/student/login" in r2.headers["location"]


def test_two_students_separate_clients_see_own_data() -> None:
    c_a = TestClient(app)
    c_b = TestClient(app)
    _login_student(c_a, STUDENT_A["id"])
    _login_student(c_b, STUDENT_B["id"])
    text_a = c_a.get("/student").text
    text_b = c_b.get("/student").text
    assert STUDENT_A["fullName"] in text_a
    assert STUDENT_B["fullName"] not in text_a
    assert STUDENT_B["fullName"] in text_b
    assert STUDENT_A["fullName"] not in text_b


def main() -> None:
    test_student_login_shows_own_transcript_summary()
    test_registrar_login_shows_the_search_for_issued_credentials()
    test_unknown_student_persona_rejected()
    test_student_without_session_redirects_to_login()
    test_cross_portal_isolation()
    test_two_students_separate_clients_see_own_data()
    print("portal/test_auth.py: all tests passed")


if __name__ == "__main__":
    main()
