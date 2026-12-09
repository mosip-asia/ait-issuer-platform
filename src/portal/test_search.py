"""PR 30's staff search through Certify's API, kept dormant at /registrar/api-search for the revert: no page links
to it. Run: python3 portal/test_search.py

One fake Certify answers at its HTTP boundary, the way Certify 0.14 answers the Portal: the issuer metadata, the DID
document, ledger search and the public status lists. The zone is Asia/Tokyo, not an Installation's Asia/Bangkok, so no
time can pass by accident."""

from __future__ import annotations

import base64
import gzip
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


PORT = _free_port()
_db_file = tempfile.NamedTemporaryFile(delete=False, suffix=".db")
_db_file.close()
os.environ["AIT_DEMO_DB"] = _db_file.name
os.environ["PORTAL_TIME_ZONE"] = "Asia/Tokyo"
os.environ["PORTAL_SEARCHABLE_FIELDS"] = "tokenSub,registrationNo"
os.environ["CERTIFY_BASE_URL"] = f"http://127.0.0.1:{PORT}/v1/certify"
os.environ["CERTIFY_DID_URL"] = f"http://127.0.0.1:{PORT}/.well-known/did.json"
# The Portal's database settings: it refuses to start without them. No database is there: the staff search page a
# revoke returns to shows the database error, which no test here reads.
os.environ["CERTIFY_DB_HOST"] = "database"
os.environ["CERTIFY_DB_NAME"] = "inji_certify"
os.environ["CERTIFY_DB_USER"] = "certify_reader"
os.environ["CERTIFY_DB_PASSWORD"] = "not-used-here"
os.environ["NO_PROXY"] = "127.0.0.1"

from fastapi.testclient import TestClient  # noqa: E402

from portal import db, fixtures  # noqa: E402
from portal.main import app  # noqa: E402

API_SEARCH = "/registrar/api-search"
KEY = "z6MkfakeIssuerKey"
ISSUER = f"did:key:{KEY}"
LIST = "5c1d0e7a-0000-4000-8000-000000000001"

# What Certify publishes: two ldp_vc configurations (types in any order) and one in a format the Portal skips.
METADATA = {
    "credential_issuer": "http://issuer.localhost",
    "credential_configurations_supported": {
        "ait-transcript": {
            "format": "ldp_vc",
            "display": [{"name": "AIT Transcript", "locale": "en"}],
            "credential_definition": {"type": ["VerifiableCredential", "AitTranscriptCredential"]},
        },
        "example-badge": {
            "format": "ldp_vc",
            "display": [{"name": "Example Badge", "locale": "en"}],
            "credential_definition": {"type": ["VerifiableCredential", "ExampleBadgeCredential"]},
        },
        "example-sd-jwt": {"format": "vc+sd-jwt", "vct": "ExampleSdJwt", "display": [{"name": "Example SD-JWT"}]},
    },
}


def _row(cid: str, ctype: str, issued: str, attrs: dict[str, str], index: int | None) -> dict:
    """One ledger row and what ledger search answers for it (Certify 0.14's CredentialStatusResponse)."""
    return {
        "attrs": attrs,
        "answer": {
            "credentialId": f"https://ait.example/credential/{cid}",
            "issuerId": ISSUER,
            "credentialType": ctype,
            "issueDate": issued,
            "expirationDate": None,
            "statusListCredentialUrl": LIST if index is not None else None,
            "statusListIndex": index,
            "statusPurpose": "revocation" if index is not None else None,
        },
    }


TRANSCRIPT = "AitTranscriptCredential,VerifiableCredential"
BADGE = "ExampleBadgeCredential,VerifiableCredential"
NARA = {"tokenSub": "st900001", "registrationNo": "st900001"}
LEDGER = [
    _row("aaaa1111", TRANSCRIPT, "2026-12-02T08:03:58.642", NARA, 7),  # revoked
    _row("bbbb2222", TRANSCRIPT, "2026-12-02T09:10:00.001", NARA, 12),  # active
    _row("cccc3333", BADGE, "2026-11-30T23:30:00", NARA, None),  # issued without a status entry
    _row("dddd4444", BADGE, "2026-12-01T01:00:00", NARA, 3),  # active
    _row("eeee5555", TRANSCRIPT, "2026-12-01T00:00:00", {"tokenSub": "st900002"}, 9),  # someone else's
]
REVOKED_INDEXES = {7}


def _encoded_list(revoked: set[int], size_bytes: int = 2048) -> str:
    bits = bytearray(size_bytes)
    for i in revoked:
        bits[i // 8] |= 1 << (7 - i % 8)
    return "u" + base64.urlsafe_b64encode(gzip.compress(bytes(bits))).decode().rstrip("=")


class FakeCertify(BaseHTTPRequestHandler):
    searches: list[dict] = []
    status_list_fetches: list[str] = []
    status_calls: list[dict] = []
    status_answer: tuple[int, object] = (200, {"credentialId": "x"})  # what the status call answers next
    search_answer: tuple[int, object] | None = None  # an error ledger search answers next, or None to search

    def log_message(self, *args: object) -> None:
        pass

    def _send(self, status: int, body: object | None = None) -> None:
        data = json.dumps(body).encode() if body is not None else b""
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/.well-known/did.json":
            return self._send(200, {"id": "did:web:issuer.localhost", "verificationMethod": [{"publicKeyMultibase": KEY}]})
        if self.path == "/v1/certify/.well-known/openid-credential-issuer":
            return self._send(200, METADATA)
        prefix = "/v1/certify/credentials/status-list/"
        if self.path.startswith(prefix):
            list_id = self.path[len(prefix):]
            FakeCertify.status_list_fetches.append(list_id)
            if list_id != LIST:
                return self._send(404, {"errors": [{"errorCode": "status_list_not_found"}]})
            return self._send(200, {"type": ["VerifiableCredential", "BitstringStatusListCredential"],
                                    "credentialSubject": {"type": "BitstringStatusList", "statusPurpose": "revocation",
                                                          "encodedList": _encoded_list(REVOKED_INDEXES)}})
        self._send(404)

    def do_POST(self) -> None:  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/v1/certify/credentials/status":
            FakeCertify.status_calls.append(body)
            return self._send(*FakeCertify.status_answer)
        if self.path != "/v1/certify/ledger-search":
            return self._send(404)
        FakeCertify.searches.append(body)
        if FakeCertify.search_answer is not None:
            return self._send(*FakeCertify.search_answer)
        wanted = body.get("indexedAttributesEquals") or {}
        if not wanted:
            return self._send(400, {"errors": [{"errorCode": "invalid_search_criteria"}]})
        found = [
            r["answer"] for r in LEDGER
            if r["answer"]["issuerId"] == body.get("issuerId")
            and r["answer"]["credentialType"] == body.get("credentialType")
            and all(r["attrs"].get(k) == v for k, v in wanted.items())
        ]
        self._send(200, found) if found else self._send(204)


class Certify:
    """The fake Certify, which a test can take down and bring back on the same port."""

    def __init__(self) -> None:
        self.server: ThreadingHTTPServer | None = None

    def up(self) -> None:
        self.server = ThreadingHTTPServer(("127.0.0.1", PORT), FakeCertify)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def down(self) -> None:
        assert self.server is not None
        self.server.shutdown()
        self.server.server_close()
        self.server = None

    def forget(self) -> None:
        FakeCertify.searches.clear()
        FakeCertify.status_list_fetches.clear()
        FakeCertify.status_calls.clear()
        FakeCertify.status_answer = (200, {"credentialId": "x"})
        FakeCertify.search_answer = None


CERTIFY = Certify()
CERTIFY.up()


def _registrar() -> TestClient:
    db.reset_db()
    CERTIFY.forget()
    c = TestClient(app)
    c.post("/registrar/login", data={"persona_id": "registrar-001"})
    return c


def _tables(html: str) -> dict[str, str]:
    """Each results table's heading and the HTML up to the next one."""
    parts = html.split('<h3 class="configuration">')[1:]
    return {p.split("</h3>", 1)[0].strip(): p.split("</h3>", 1)[1] for p in parts}


def _state(table: str, cid: str) -> str:
    row = table.split(cid, 1)[1].split("</tr>", 1)[0]
    states = [s for s in ("Active", "Revoked", "Not revocable") if f">{s}<" in row or f"> {s}<" in row]
    assert len(states) == 1, row
    return states[0]


def test_a_search_shows_one_table_per_configuration_with_its_rows_and_states() -> None:
    c = _registrar()
    r = c.get(API_SEARCH, params={"field": "tokenSub", "value": "st900001"})
    assert r.status_code == 200, r.text
    tables = _tables(r.text)
    assert list(tables) == ["AIT Transcript", "Example Badge"], list(tables)
    transcript, badge = tables["AIT Transcript"], tables["Example Badge"]
    assert "aaaa1111" in transcript and "bbbb2222" in transcript and "eeee5555" not in transcript
    assert "cccc3333" in badge and "dddd4444" in badge and "aaaa1111" not in badge
    assert _state(transcript, "aaaa1111") == "Revoked"
    assert _state(transcript, "bbbb2222") == "Active"
    assert _state(badge, "cccc3333") == "Not revocable"
    assert _state(badge, "dddd4444") == "Active"


def test_each_configurations_type_string_the_issuer_and_the_field_and_value_reach_the_ledger_search() -> None:
    c = _registrar()
    c.get(API_SEARCH, params={"field": "registrationNo", "value": "st900001"})
    assert FakeCertify.searches == [
        {"issuerId": ISSUER, "credentialType": "AitTranscriptCredential,VerifiableCredential",
         "indexedAttributesEquals": {"registrationNo": "st900001"}},
        {"issuerId": ISSUER, "credentialType": "ExampleBadgeCredential,VerifiableCredential",
         "indexedAttributesEquals": {"registrationNo": "st900001"}},
    ], FakeCertify.searches


def test_each_status_list_is_fetched_once_per_page_load() -> None:
    c = _registrar()
    c.get(API_SEARCH, params={"field": "tokenSub", "value": "st900001"})
    assert FakeCertify.status_list_fetches == [LIST], FakeCertify.status_list_fetches
    c.get(API_SEARCH, params={"field": "tokenSub", "value": "st900001"})
    assert FakeCertify.status_list_fetches == [LIST, LIST], FakeCertify.status_list_fetches


def test_a_field_not_in_the_setting_is_refused_and_no_search_is_sent() -> None:
    c = _registrar()
    r = c.get(API_SEARCH, params={"field": "fullName", "value": "Nara"})
    assert r.status_code == 400
    assert "isn&#39;t a searchable field" in r.text or "isn't a searchable field" in r.text, r.text
    assert FakeCertify.searches == []


def test_an_empty_result_says_found_nothing() -> None:
    c = _registrar()
    r = c.get(API_SEARCH, params={"field": "tokenSub", "value": "st999999"})
    assert r.status_code == 200
    assert list(_tables(r.text)) == ["AIT Transcript", "Example Badge"]
    assert r.text.count("Found nothing") == 2, r.text
    assert "Couldn" not in r.text
    assert "matches the exact value" in r.text


def test_an_unreachable_certify_says_so_and_not_found_nothing() -> None:
    c = _registrar()
    CERTIFY.down()
    try:
        r = c.get(API_SEARCH, params={"field": "tokenSub", "value": "st900001"})
    finally:
        CERTIFY.up()
    assert r.status_code == 200
    assert r.text.count("reach Certify") == 1, r.text  # one outage, one error
    assert "Found nothing" not in r.text
    assert _tables(r.text) == {}


def test_a_search_certify_answers_with_an_error_shows_its_answer_and_not_that_it_cant_be_reached() -> None:
    c = _registrar()
    FakeCertify.search_answer = (500, {"errors": [{"errorCode": "unknown_error_xyz"}]})
    r = c.get(API_SEARCH, params=SEARCH)
    assert r.status_code == 200
    assert "unknown_error_xyz" in r.text and "HTTP 500" in r.text, r.text
    assert "reach Certify" not in r.text, r.text
    assert "Found nothing" not in r.text
    assert _tables(r.text) == {}


def test_the_student_page_shows_certifys_error_answer() -> None:
    db.reset_db()
    CERTIFY.forget()
    student = TestClient(app)
    student.post("/student/login", data={"persona_id": fixtures.list_students()[0]["id"]})
    FakeCertify.search_answer = (500, {"errors": [{"errorCode": "unknown_error_xyz"}]})
    r = student.get("/student")
    assert r.status_code == 200, r.text
    assert "unknown_error_xyz" in r.text, r.text
    assert "reach Certify" not in r.text, r.text


def test_the_student_page_keeps_its_own_cant_reach_certify_message() -> None:
    db.reset_db()
    CERTIFY.forget()
    student = TestClient(app)
    student.post("/student/login", data={"persona_id": fixtures.list_students()[1]["id"]})  # one degree
    CERTIFY.down()
    try:
        r = student.get("/student")
    finally:
        CERTIFY.up()
    assert r.status_code == 200, r.text
    assert r.text.count("Could not reach Certify") == 1, r.text


def test_a_certify_that_publishes_no_ldp_vc_configuration_is_named_and_nothing_is_searched() -> None:
    c = _registrar()
    published = METADATA["credential_configurations_supported"]
    METADATA["credential_configurations_supported"] = {"example-sd-jwt": published["example-sd-jwt"]}
    try:
        r = c.get(API_SEARCH, params=SEARCH)
    finally:
        METADATA["credential_configurations_supported"] = published
    assert r.status_code == 200
    assert "publishes no ldp_vc credential configuration" in r.text, r.text
    assert FakeCertify.searches == []
    assert "Found nothing" not in r.text


def test_issue_dates_render_in_the_configured_zone() -> None:
    c = _registrar()
    r = c.get(API_SEARCH, params={"field": "tokenSub", "value": "st900001"})
    transcript = _tables(r.text)["AIT Transcript"]
    # The ledger's 2026-12-02T08:03:58.642 has no zone: Certify stores UTC. Tokyo is UTC+9.
    row = transcript.split("aaaa1111", 1)[1].split("</tr>", 1)[0]
    assert "2026-12-02 17:03 JST" in row, row
    badge = _tables(r.text)["Example Badge"]
    row = badge.split("cccc3333", 1)[1].split("</tr>", 1)[0]
    assert "2026-12-01 08:30 JST" in row, row


def test_each_issue_date_carries_its_utc_value_for_sorting_and_the_page_has_a_credential_id_filter() -> None:
    c = _registrar()
    r = c.get(API_SEARCH, params={"field": "tokenSub", "value": "st900001"})
    tables = _tables(r.text)
    # The displayed text is Tokyo time with a zone label; the sort value is the ledger's UTC instant.
    assert 'data-sort="2026-12-02T08:03:58.642+00:00"' in _row_html(tables["AIT Transcript"], "aaaa1111")
    assert 'data-sort="2026-11-30T23:30:00.000+00:00"' in _row_html(tables["Example Badge"], "cccc3333")
    assert r.text.count('id="credential-filter"') == 1
    # With no results there is nothing to filter.
    assert 'id="credential-filter"' not in c.get("/registrar").text


SEARCH = {"field": "tokenSub", "value": "st900001"}


def _row_html(html: str, cid: str) -> str:
    return html.split(cid, 1)[1].split("</tr>", 1)[0]


def _action_form(html: str, cid: str, action: str) -> dict[str, str]:
    """The hidden fields of the row's Revoke or Restore form, as the browser would send them."""
    row = _row_html(html, cid)
    forms = [f for f in row.split("<form")[1:] if f'value="{action}"' in f]
    assert len(forms) == 1, f"{cid} should offer {action} exactly once: {row}"
    fields = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)"', forms[0]))
    return {**fields, "action": action}  # the clicked button's name and value


def _offers(table: str, cid: str) -> list[str]:
    return re.findall(r'name="action" value="(\w+)"', _row_html(table, cid))


def test_an_active_row_offers_revoke_a_revoked_row_restore_and_a_not_revocable_row_neither() -> None:
    c = _registrar()
    r = c.get(API_SEARCH, params=SEARCH)
    transcript, badge = _tables(r.text)["AIT Transcript"], _tables(r.text)["Example Badge"]
    assert _offers(transcript, "bbbb2222") == ["revoke"]
    assert _offers(transcript, "aaaa1111") == ["restore"]
    not_revocable = _row_html(badge, "cccc3333")
    assert _offers(badge, "cccc3333") == [] and "<form" not in not_revocable
    # Both actions ask the browser to confirm before the form is sent.
    assert _row_html(transcript, "bbbb2222").count("confirm(") == 1
    assert _row_html(transcript, "aaaa1111").count("confirm(") == 1


def _search_of(location: str) -> dict[str, str]:
    path, _, query = location.partition("?")
    assert path == API_SEARCH, location  # back on the page the form came from
    return {k: v for k, v in parse_qsl(query) if k in ("field", "value")}


def _act(c: TestClient, cid: str, action: str):
    page = c.get(API_SEARCH, params=SEARCH).text
    CERTIFY.forget()
    fields = _action_form(page, cid, action)
    return c.post("/registrar/credentials/status", data=fields, follow_redirects=False)


def test_revoke_sends_status_true_for_the_chosen_credential_only_and_shows_the_notice() -> None:
    c = _registrar()
    r = _act(c, "bbbb2222", "revoke")
    assert r.status_code == 303
    assert [(x["credentialId"], x["status"]) for x in FakeCertify.status_calls] == [
        ("https://ait.example/credential/bbbb2222", True)], FakeCertify.status_calls
    assert _search_of(r.headers["location"]) == SEARCH, r.headers["location"]
    back = c.get(r.headers["location"])
    assert _state(_tables(back.text)["AIT Transcript"], "bbbb2222") == "Active"  # the same search's rows
    assert "0 to 60 seconds from now" in back.text, back.text
    # The notice stays on the page: no toast that fades out or removes itself.
    assert "toast" not in back.text and "setTimeout" not in back.text, back.text
    assert "happen" not in back.text


def test_restore_sends_status_false_for_the_chosen_credential_only_and_shows_the_notice() -> None:
    c = _registrar()
    r = _act(c, "aaaa1111", "restore")
    assert r.status_code == 303
    assert [(x["credentialId"], x["status"]) for x in FakeCertify.status_calls] == [
        ("https://ait.example/credential/aaaa1111", False)], FakeCertify.status_calls
    assert "0 to 60 seconds from now" in c.get(r.headers["location"]).text


def test_the_status_call_names_the_credentials_status_list_entry() -> None:
    c = _registrar()
    _act(c, "bbbb2222", "revoke")
    entry = FakeCertify.status_calls[0]["credentialStatus"]
    assert entry["statusListIndex"] == 12 and entry["statusPurpose"] == "revocation"
    assert entry["type"] == "BitstringStatusListEntry"
    assert entry["statusListCredential"].endswith(f"/credentials/status-list/{LIST}"), entry
    assert entry["id"] == entry["statusListCredential"] + "#12", entry


def test_a_refused_status_call_shows_certifys_answer_says_nothing_changed_and_no_notice() -> None:
    c = _registrar()
    page = c.get(API_SEARCH, params=SEARCH).text
    fields = _action_form(page, "bbbb2222", "revoke")
    FakeCertify.status_answer = (400, {"errors": [{"errorCode": "credential_already_revoked_xyz"}]})
    r = c.post("/registrar/credentials/status", data=fields, follow_redirects=False)
    back = c.get(r.headers["location"])
    assert "credential_already_revoked_xyz" in back.text, back.text
    assert "didn&#39;t happen" in back.text or "didn't happen" in back.text
    assert "0 to 60 seconds" not in back.text
    assert _search_of(r.headers["location"]) == SEARCH  # back on the same search


def test_an_unreachable_certify_says_the_change_did_not_happen_and_no_notice() -> None:
    c = _registrar()
    page = c.get(API_SEARCH, params=SEARCH).text
    fields = _action_form(page, "bbbb2222", "revoke")
    CERTIFY.down()
    try:
        r = c.post("/registrar/credentials/status", data=fields, follow_redirects=False)
    finally:
        CERTIFY.up()
    back = c.get(r.headers["location"])
    assert "didn&#39;t happen" in back.text or "didn't happen" in back.text, back.text
    assert "0 to 60 seconds" not in back.text


def test_an_action_other_than_revoke_or_restore_is_refused_and_no_status_call_is_sent() -> None:
    c = _registrar()
    page = c.get(API_SEARCH, params=SEARCH).text
    fields = {**_action_form(page, "bbbb2222", "revoke"), "action": "delete"}
    CERTIFY.forget()
    r = c.post("/registrar/credentials/status", data=fields, follow_redirects=False)
    assert FakeCertify.status_calls == [], FakeCertify.status_calls
    back = c.get(r.headers["location"])
    assert "didn&#39;t happen" in back.text or "didn't happen" in back.text, back.text
    assert "0 to 60 seconds" not in back.text


def test_the_api_search_needs_a_registrar_and_no_page_links_to_it() -> None:
    db.reset_db()
    CERTIFY.forget()
    r = TestClient(app).get(API_SEARCH, params=SEARCH, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/registrar/login"
    assert FakeCertify.searches == []
    c = _registrar()
    for page in ("/registrar", API_SEARCH):  # its own revoke forms name it, to return there, but nothing links it
        assert f'href="{API_SEARCH}' not in c.get(page, params=SEARCH).text, page
    assert API_SEARCH not in c.get("/registrar").text


def test_the_status_route_returns_only_to_a_search_page_never_to_another_url() -> None:
    c = _registrar()
    page = c.get(API_SEARCH, params=SEARCH).text
    fields = {**_action_form(page, "bbbb2222", "revoke"), "return_to": "https://elsewhere.example/registrar"}
    CERTIFY.forget()
    r = c.post("/registrar/credentials/status", data=fields, follow_redirects=False)
    assert "elsewhere" not in r.headers.get("location", ""), r.headers
    assert FakeCertify.status_calls == [], FakeCertify.status_calls


def test_the_status_route_needs_a_registrar() -> None:
    db.reset_db()
    CERTIFY.forget()
    r = TestClient(app).post("/registrar/credentials/status", follow_redirects=False,
                             data={"credential_id": "x", "action": "revoke", "status_list": LIST, "status_index": "1",
                                  "status_purpose": "revocation", "return_to": "/registrar", **SEARCH})
    assert r.status_code == 303 and r.headers["location"] == "/registrar/login"
    assert FakeCertify.status_calls == []


def _start_portal_without(setting: str) -> subprocess.CompletedProcess[str]:
    """Load the Portal's app the way uvicorn does (portal.main:app), in a fresh process, without the setting."""
    env = {k: v for k, v in os.environ.items() if k != setting}
    return subprocess.run([sys.executable, "-c", "import portal.main"], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=60)


def test_the_portal_refuses_to_start_without_searchable_fields_naming_the_setting() -> None:
    started = _start_portal_without("PORTAL_SEARCHABLE_FIELDS")
    assert started.returncode != 0 and "PORTAL_SEARCHABLE_FIELDS is not set" in started.stderr, started.stderr


def test_the_portal_refuses_to_start_without_certifys_urls_naming_the_setting() -> None:
    for setting in ("CERTIFY_BASE_URL", "CERTIFY_DID_URL"):
        started = _start_portal_without(setting)
        assert started.returncode != 0 and f"{setting} is not set" in started.stderr, (setting, started.stderr)


def test_the_portal_refuses_to_start_without_a_database_setting_naming_it() -> None:
    for setting in ("CERTIFY_DB_HOST", "CERTIFY_DB_NAME", "CERTIFY_DB_USER", "CERTIFY_DB_PASSWORD"):
        started = _start_portal_without(setting)
        assert started.returncode != 0 and f"{setting} is not set" in started.stderr, (setting, started.stderr)


def main() -> None:
    test_a_search_shows_one_table_per_configuration_with_its_rows_and_states()
    test_each_configurations_type_string_the_issuer_and_the_field_and_value_reach_the_ledger_search()
    test_each_status_list_is_fetched_once_per_page_load()
    test_a_field_not_in_the_setting_is_refused_and_no_search_is_sent()
    test_an_empty_result_says_found_nothing()
    test_an_unreachable_certify_says_so_and_not_found_nothing()
    test_a_search_certify_answers_with_an_error_shows_its_answer_and_not_that_it_cant_be_reached()
    test_the_student_page_shows_certifys_error_answer()
    test_the_student_page_keeps_its_own_cant_reach_certify_message()
    test_a_certify_that_publishes_no_ldp_vc_configuration_is_named_and_nothing_is_searched()
    test_issue_dates_render_in_the_configured_zone()
    test_each_issue_date_carries_its_utc_value_for_sorting_and_the_page_has_a_credential_id_filter()
    test_the_portal_refuses_to_start_without_searchable_fields_naming_the_setting()
    test_the_portal_refuses_to_start_without_certifys_urls_naming_the_setting()
    test_the_portal_refuses_to_start_without_a_database_setting_naming_it()
    test_an_active_row_offers_revoke_a_revoked_row_restore_and_a_not_revocable_row_neither()
    test_revoke_sends_status_true_for_the_chosen_credential_only_and_shows_the_notice()
    test_restore_sends_status_false_for_the_chosen_credential_only_and_shows_the_notice()
    test_the_status_call_names_the_credentials_status_list_entry()
    test_a_refused_status_call_shows_certifys_answer_says_nothing_changed_and_no_notice()
    test_an_unreachable_certify_says_the_change_did_not_happen_and_no_notice()
    test_an_action_other_than_revoke_or_restore_is_refused_and_no_status_call_is_sent()
    test_the_status_route_returns_only_to_a_search_page_never_to_another_url()
    test_the_status_route_needs_a_registrar()
    test_the_api_search_needs_a_registrar_and_no_page_links_to_it()
    print("portal/test_search.py: all tests passed")


if __name__ == "__main__":
    main()
