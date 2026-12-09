"""The "All" page lists every issued credential from Certify's ledger table. Run: python3 src/portal/test_all_credentials.py

A real Postgres holds Certify's own schema and the reader role (portal/ledger_test_db.py); the Portal reads it as
certify_reader. Certify is faked at its HTTP boundary: its issuer metadata and the public status lists. Every student and
value here is made up. Needs psql and a Postgres superuser through PGHOST, PGPORT, PGUSER, PGPASSWORD.
The zone is Asia/Tokyo, not an Installation's Asia/Bangkok, so no time can pass by accident."""

from __future__ import annotations

import base64
import gzip
import json
import os
import re
import socket
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from portal import ledger_test_db as pg  # noqa: E402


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
os.environ.update(pg.reader_settings())
os.environ["NO_PROXY"] = "127.0.0.1"

from fastapi.testclient import TestClient  # noqa: E402

from portal import db  # noqa: E402
from portal.main import app  # noqa: E402

PAGE = "/registrar/credentials"
LIST = "5c1d0e7a-0000-4000-8000-000000000002"
TRANSCRIPT = "AitTranscriptCredential,VerifiableCredential"
BADGE = "ExampleBadgeCredential,VerifiableCredential"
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
    },
}
REVOKED_INDEXES = {7}


def _encoded_list(revoked: set[int], size_bytes: int = 2048) -> str:
    bits = bytearray(size_bytes)
    for i in revoked:
        bits[i // 8] |= 1 << (7 - i % 8)
    return "u" + base64.urlsafe_b64encode(gzip.compress(bytes(bits))).decode().rstrip("=")


class FakeCertify(BaseHTTPRequestHandler):
    status_list_fetches: list[str] = []
    metadata_down = False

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
        if self.path == "/v1/certify/.well-known/openid-credential-issuer":
            return self._send(503) if FakeCertify.metadata_down else self._send(200, METADATA)
        prefix = "/v1/certify/credentials/status-list/"
        if self.path.startswith(prefix) and self.path[len(prefix):] == LIST:
            FakeCertify.status_list_fetches.append(LIST)
            return self._send(200, {"credentialSubject": {"encodedList": _encoded_list(REVOKED_INDEXES)}})
        self._send(404)


SERVER = ThreadingHTTPServer(("127.0.0.1", PORT), FakeCertify)
threading.Thread(target=SERVER.serve_forever, daemon=True).start()
pg.load()


def _sql_text(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _values(cid: str, ctype: str, issued: str, attrs: dict, index: int | None) -> str:
    """One ledger row as Certify 0.14 writes it, as an SQL VALUES tuple."""
    status = [] if index is None else [{"cr_dtimes": 1796198638718, "status_purpose": "revocation",
                                        "status_list_index": index, "status_list_credential_id": LIST}]
    return (f"({_sql_text('https://ait.example/credential/' + cid)}, 'did:key:z6MkIssuer', {_sql_text(issued)}, "
            f"{_sql_text(ctype)}, {_sql_text(json.dumps(attrs))}, {_sql_text(json.dumps(status))})")


def _ledger(*values: str) -> None:
    """The ledger holds exactly these rows, in this insert order."""
    sql = "TRUNCATE certify.ledger RESTART IDENTITY;"
    if values:
        sql += ("INSERT INTO certify.ledger (credential_id, issuer_id, issuance_date, credential_type, "
                "indexed_attributes, credential_status_details) VALUES " + ", ".join(values) + ";")
    pg.superuser_sql(sql)


def _registrar() -> TestClient:
    db.reset_db()
    FakeCertify.status_list_fetches.clear()
    c = TestClient(app)
    c.post("/registrar/login", data={"persona_id": "registrar-001"})
    return c


def _ids(html: str) -> list[str]:
    """The credential IDs shown, in page order, without Certify's URL prefix."""
    return re.findall(r'<code class="credential-id">https://ait\.example/credential/([^<]*)</code>', html)


def _cells(html: str, cid: str) -> list[str]:
    """The text of each cell in the credential's row, tags and surrounding space removed."""
    [row] = [tr for tr in re.findall(r"<tr>(.*?)</tr>", html, re.S) if f"/credential/{cid}<" in tr]
    return [re.sub(r"<[^>]*>", "", td).strip() for td in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]


def _headers(html: str) -> list[str]:
    head = html.split("<thead>", 1)[1].split("</thead>", 1)[0]
    return [h.strip() for h in re.findall(r"<th[^>]*>([^<]*)</th>", head)]


NARA = {"tokenSub": "st900001", "registrationNo": "st900001", "fullName": "Nara Madeup"}
SOMCHAI = {"tokenSub": "st900002", "registrationNo": "st900002"}


def test_every_credential_of_every_configuration_shows_in_one_table_newest_first() -> None:
    _ledger(
        _values("nara-old", TRANSCRIPT, "2026-12-01 00:00:00", NARA, 7),
        _values("tie-low-id", TRANSCRIPT, "2026-12-02 00:00:00", SOMCHAI, 8),
        _values("tie-high-id", BADGE, "2026-12-02 00:00:00", {"tokenSub": "st900002"}, None),
        _values("newest", TRANSCRIPT, "2026-12-02 08:03:58.642", NARA, 9),
    )
    r = _registrar().get(PAGE)
    assert r.status_code == 200, r.text
    assert r.text.count("<table") == 1, r.text
    assert _headers(r.text) == ["Configuration", "Credential ID", "Issued", "State", "tokenSub", "registrationNo"]
    assert _ids(r.text) == ["newest", "tie-high-id", "tie-low-id", "nara-old"], _ids(r.text)
    assert _cells(r.text, "newest") == ["AIT Transcript", "https://ait.example/credential/newest", "2026-12-02 17:03 JST",
                                        "Active", "st900001", "st900001"], _cells(r.text, "newest")
    assert _cells(r.text, "tie-high-id")[0] == "Example Badge"
    assert _cells(r.text, "tie-high-id")[3:] == ["Not revocable", "st900002", ""]  # no registrationNo: empty
    assert _cells(r.text, "nara-old")[3] == "Revoked"
    assert FakeCertify.status_list_fetches == [LIST], FakeCertify.status_list_fetches  # once per page load


def _many(count: int, ctype: str = TRANSCRIPT, prefix: str = "n") -> list[str]:
    """count rows, one second apart, oldest first: ids n000, n001, ..., status index i."""
    return [_values(f"{prefix}{i:03d}", ctype, f"2026-12-01 00:{i // 60:02d}:{i % 60:02d}", NARA, i)
            for i in range(count)]


def _link(html: str, name: str) -> dict[str, str] | None:
    """The query of the page's Older or Newer link, or None when it has none."""
    found = re.search(rf'<a href="{PAGE}\?([^"]*)">{name}</a>', html)
    return dict(parse_qsl(found.group(1).replace("&amp;", "&"))) if found else None


def test_an_empty_ledger_says_nothing_was_issued() -> None:
    _ledger()
    r = _registrar().get(PAGE)
    assert r.status_code == 200, r.text
    assert "No credential has been issued yet." in r.text, r.text
    assert _ids(r.text) == [] and "<table" not in r.text
    assert _link(r.text, "Older") is None and _link(r.text, "Newer") is None


def test_exactly_100_credentials_are_one_page() -> None:
    _ledger(*_many(100))
    r = _registrar().get(PAGE)
    assert len(_ids(r.text)) == 100
    assert _link(r.text, "Older") is None and _link(r.text, "Newer") is None


def test_101_credentials_page_by_key_both_ways() -> None:
    _ledger(*_many(101))
    c = _registrar()
    first = c.get(PAGE)
    assert _ids(first.text) == [f"n{i:03d}" for i in range(100, 0, -1)], _ids(first.text)[:3]
    assert _link(first.text, "Newer") is None
    second = c.get(PAGE, params=_link(first.text, "Older"))
    assert _ids(second.text) == ["n000"], _ids(second.text)
    assert _link(second.text, "Older") is None
    back = c.get(PAGE, params=_link(second.text, "Newer"))
    assert _ids(back.text) == _ids(first.text)
    assert _link(back.text, "Newer") is None


def test_a_credential_issued_between_pages_is_neither_repeated_nor_skipped() -> None:
    _ledger(*_many(101))
    c = _registrar()
    first = c.get(PAGE)
    pg.superuser_sql("INSERT INTO certify.ledger (credential_id, issuer_id, issuance_date, credential_type, "
                     "indexed_attributes) VALUES ('https://ait.example/credential/late', 'x', '2026-12-09', "
                     f"'{TRANSCRIPT}', '{json.dumps(NARA)}')")
    second = c.get(PAGE, params=_link(first.text, "Older"))
    assert _ids(second.text) == ["n000"], _ids(second.text)
    newest = c.get(PAGE, params=_link(c.get(PAGE, params=_link(second.text, "Newer")).text, "Newer"))
    assert _ids(newest.text) == ["late"], _ids(newest.text)  # the new one waits on the page before the first


def test_a_broken_page_key_is_refused() -> None:
    _ledger(*_many(3))
    r = _registrar().get(PAGE, params={"older": "not-a-key"})
    assert r.status_code == 400 and "That page link is broken" in r.text, r.text
    assert _ids(r.text) == []


def test_the_credential_id_search_covers_the_whole_table_in_any_case() -> None:
    _ledger(*_many(101))
    c = _registrar()
    assert "n000" not in _ids(c.get(PAGE).text)  # not on page 1
    r = c.get(PAGE, params={"credential_id": " N000 "})
    assert r.status_code == 200, r.text
    assert _ids(r.text) == ["n000"], _ids(r.text)
    assert 'name="credential_id" value="N000"' in r.text, r.text  # the box keeps what was searched
    nothing = c.get(PAGE, params={"credential_id": "n_00"})  # _ is matched literally, not as any one character
    assert _ids(nothing.text) == [], _ids(nothing.text)
    assert 'Found nothing: no credential ID contains "n_00".' in nothing.text, nothing.text
    assert "No credential has been issued yet." not in nothing.text


def test_the_credential_id_search_pages_by_key_and_keeps_the_search() -> None:
    _ledger(*_many(101), _values("other", TRANSCRIPT, "2026-11-01 00:00:00", SOMCHAI, None))
    c = _registrar()
    first = c.get(PAGE, params={"credential_id": "CREDENTIAL/N"})
    assert len(_ids(first.text)) == 100
    older = _link(first.text, "Older")
    assert older is not None and older["credential_id"] == "CREDENTIAL/N", older
    second = c.get(PAGE, params=older)
    assert _ids(second.text) == ["n000"], _ids(second.text)  # "other" doesn't match
    assert _link(second.text, "Older") is None


def main() -> None:
    test_every_credential_of_every_configuration_shows_in_one_table_newest_first()
    test_an_empty_ledger_says_nothing_was_issued()
    test_exactly_100_credentials_are_one_page()
    test_101_credentials_page_by_key_both_ways()
    test_a_credential_issued_between_pages_is_neither_repeated_nor_skipped()
    test_a_broken_page_key_is_refused()
    test_the_credential_id_search_covers_the_whole_table_in_any_case()
    test_the_credential_id_search_pages_by_key_and_keeps_the_search()
    print("portal/test_all_credentials.py: all tests passed")


if __name__ == "__main__":
    main()
