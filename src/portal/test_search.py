"""Staff search issued credentials through Certify's API. Run: python3 portal/test_search.py

One fake Certify answers at its HTTP boundary, the way Certify 0.14 answers the Portal: the issuer metadata, the DID
document, ledger search and the public status lists. The zone is Asia/Tokyo, not an Installation's Asia/Bangkok, so no
time can pass by accident."""

from __future__ import annotations

import base64
import gzip
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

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
os.environ["NO_PROXY"] = "127.0.0.1"

from fastapi.testclient import TestClient  # noqa: E402

from portal import db  # noqa: E402
from portal.main import app  # noqa: E402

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
        if self.path != "/v1/certify/ledger-search":
            return self._send(404)
        FakeCertify.searches.append(body)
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
    r = c.get("/registrar", params={"field": "tokenSub", "value": "st900001"})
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
    c.get("/registrar", params={"field": "registrationNo", "value": "st900001"})
    assert FakeCertify.searches == [
        {"issuerId": ISSUER, "credentialType": "AitTranscriptCredential,VerifiableCredential",
         "indexedAttributesEquals": {"registrationNo": "st900001"}},
        {"issuerId": ISSUER, "credentialType": "ExampleBadgeCredential,VerifiableCredential",
         "indexedAttributesEquals": {"registrationNo": "st900001"}},
    ], FakeCertify.searches


def test_each_status_list_is_fetched_once_per_page_load() -> None:
    c = _registrar()
    c.get("/registrar", params={"field": "tokenSub", "value": "st900001"})
    assert FakeCertify.status_list_fetches == [LIST], FakeCertify.status_list_fetches
    c.get("/registrar", params={"field": "tokenSub", "value": "st900001"})
    assert FakeCertify.status_list_fetches == [LIST, LIST], FakeCertify.status_list_fetches


def test_a_field_not_in_the_setting_is_refused_and_no_search_is_sent() -> None:
    c = _registrar()
    r = c.get("/registrar", params={"field": "fullName", "value": "Nara"})
    assert r.status_code == 400
    assert "isn&#39;t a searchable field" in r.text or "isn't a searchable field" in r.text, r.text
    assert FakeCertify.searches == []


def test_an_empty_result_says_found_nothing() -> None:
    c = _registrar()
    r = c.get("/registrar", params={"field": "tokenSub", "value": "st999999"})
    assert r.status_code == 200
    assert list(_tables(r.text)) == ["AIT Transcript", "Example Badge"]
    assert r.text.count("Found nothing") == 2, r.text
    assert "Couldn" not in r.text
    assert "matches the exact value" in r.text


def test_an_unreachable_certify_says_so_and_not_found_nothing() -> None:
    c = _registrar()
    CERTIFY.down()
    try:
        r = c.get("/registrar", params={"field": "tokenSub", "value": "st900001"})
    finally:
        CERTIFY.up()
    assert r.status_code == 200
    assert "reach Certify" in r.text, r.text
    assert "Found nothing" not in r.text
    assert _tables(r.text) == {}


def test_issue_dates_render_in_the_configured_zone() -> None:
    c = _registrar()
    r = c.get("/registrar", params={"field": "tokenSub", "value": "st900001"})
    transcript = _tables(r.text)["AIT Transcript"]
    # The ledger's 2026-12-02T08:03:58.642 has no zone: Certify stores UTC. Tokyo is UTC+9.
    row = transcript.split("aaaa1111", 1)[1].split("</tr>", 1)[0]
    assert "2026-12-02 17:03 JST" in row, row
    badge = _tables(r.text)["Example Badge"]
    row = badge.split("cccc3333", 1)[1].split("</tr>", 1)[0]
    assert "2026-12-01 08:30 JST" in row, row


def test_the_portal_refuses_to_start_without_searchable_fields_naming_the_setting() -> None:
    env = {k: v for k, v in os.environ.items() if k != "PORTAL_SEARCHABLE_FIELDS"}
    started = subprocess.run([sys.executable, "-c", "import portal.main"], cwd=ROOT, env=env,
                             capture_output=True, text=True, timeout=60)
    assert started.returncode != 0 and "PORTAL_SEARCHABLE_FIELDS is not set" in started.stderr, started.stderr


def main() -> None:
    test_a_search_shows_one_table_per_configuration_with_its_rows_and_states()
    test_each_configurations_type_string_the_issuer_and_the_field_and_value_reach_the_ledger_search()
    test_each_status_list_is_fetched_once_per_page_load()
    test_a_field_not_in_the_setting_is_refused_and_no_search_is_sent()
    test_an_empty_result_says_found_nothing()
    test_an_unreachable_certify_says_so_and_not_found_nothing()
    test_issue_dates_render_in_the_configured_zone()
    test_the_portal_refuses_to_start_without_searchable_fields_naming_the_setting()
    print("portal/test_search.py: all tests passed")


if __name__ == "__main__":
    main()
