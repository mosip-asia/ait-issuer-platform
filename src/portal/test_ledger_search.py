"""Staff search reads Certify's ledger table. Run: python3 src/portal/test_ledger_search.py

A real Postgres holds Certify's own schema and the reader role (portal/ledger_test_db.py); the Portal reads it as
certify_reader. Certify is faked at its HTTP boundary: its issuer metadata, the public status lists and the status call.
Every student and value here is made up. Needs psql and a Postgres superuser through PGHOST, PGPORT, PGUSER, PGPASSWORD.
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

from portal import db, fixtures  # noqa: E402
from portal.main import app  # noqa: E402

LIST = "5c1d0e7a-0000-4000-8000-000000000001"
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
    status_calls: list[dict] = []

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
        if self.path == "/.well-known/did.json":  # the student side's API search
            return self._send(200, {"verificationMethod": [{"publicKeyMultibase": "z6MkfakeIssuerKey"}]})
        if self.path == "/v1/certify/.well-known/openid-credential-issuer":
            return self._send(200, METADATA)
        prefix = "/v1/certify/credentials/status-list/"
        if self.path.startswith(prefix) and self.path[len(prefix):] == LIST:
            FakeCertify.status_list_fetches.append(LIST)
            return self._send(200, {"credentialSubject": {"encodedList": _encoded_list(REVOKED_INDEXES)}})
        self._send(404)

    def do_POST(self) -> None:  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/v1/certify/credentials/status":
            FakeCertify.status_calls.append(body)
            return self._send(200, {"credentialId": body["credentialId"]})
        if self.path == "/v1/certify/ledger-search":  # the student side still asks the API: it finds nothing here
            return self._send(204)
        self._send(404)


SERVER = ThreadingHTTPServer(("127.0.0.1", PORT), FakeCertify)
threading.Thread(target=SERVER.serve_forever, daemon=True).start()
pg.load()


def _sql_text(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _values(cid: str, ctype: str, issued: str, attrs: dict, index: int | None,
            issuer: str = "did:key:z6MkIssuer") -> str:
    """One ledger row as Certify 0.14 writes it, as an SQL VALUES tuple."""
    status = [] if index is None else [{"cr_dtimes": 1796198638718, "status_purpose": "revocation",
                                        "status_list_index": index, "status_list_credential_id": LIST}]
    return (f"({_sql_text('https://ait.example/credential/' + cid)}, {_sql_text(issuer)}, {_sql_text(issued)}, "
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
    FakeCertify.status_calls.clear()
    c = TestClient(app)
    c.post("/registrar/login", data={"persona_id": "registrar-001"})
    return c


def _tables(html: str) -> dict[str, str]:
    """Each results table's heading and the HTML up to the next one."""
    parts = html.split('<h3 class="configuration">')[1:]
    return {p.split("</h3>", 1)[0].strip(): p.split("</h3>", 1)[1] for p in parts}


def _ids(html: str) -> list[str]:
    """The credential IDs shown, in page order, without Certify's URL prefix."""
    return re.findall(r'<code class="credential-id">https://ait\.example/credential/([^<]*)</code>', html)


NARA = {"tokenSub": "st900001", "registrationNo": "st900001"}
SOMCHAI = {"tokenSub": "st900002", "registrationNo": "st900002"}


def test_part_of_a_value_in_any_case_finds_only_the_rows_that_contain_it() -> None:
    _ledger(
        _values("nara-1", TRANSCRIPT, "2026-12-02 08:03:58.642", NARA, 7),
        _values("somchai-1", TRANSCRIPT, "2026-12-02 09:00:00", SOMCHAI, 8),
        _values("nara-2", BADGE, "2026-12-01 01:00:00", NARA, None),
    )
    c = _registrar()
    r = c.get("/registrar", params={"field": "tokenSub", "value": "T900001"})
    assert r.status_code == 200, r.text
    assert sorted(_ids(r.text)) == ["nara-1", "nara-2"], _ids(r.text)
    r = c.get("/registrar", params={"field": "registrationNo", "value": "T90000"})
    assert sorted(_ids(r.text)) == ["nara-1", "nara-2", "somchai-1"], _ids(r.text)


def _row_html(html: str, cid: str) -> str:
    return html.split(f"/credential/{cid}<", 1)[1].split("</tr>", 1)[0]


def _headers(table: str) -> list[str]:
    head = table.split("<thead>", 1)[1].split("</thead>", 1)[0]
    return [h.strip() for h in re.findall(r"<th[^>]*>([^<]*)</th>", head) if h.strip()]


def _state(html: str, cid: str) -> str:
    row = _row_html(html, cid)
    states = [s for s in ("Active", "Revoked", "Not revocable") if f">{s}<" in row or f"> {s}<" in row]
    assert len(states) == 1, row
    return states[0]


def _search(c: TestClient, value: str, field: str = "tokenSub", **page: str):
    return c.get("/registrar", params={"field": field, "value": value, **page})


def test_rows_are_newest_first_grouped_per_configuration_with_their_states() -> None:
    _ledger(
        _values("old", TRANSCRIPT, "2026-12-01 00:00:00", NARA, 7),
        _values("tie-low-id", TRANSCRIPT, "2026-12-02 00:00:00", NARA, 8),
        _values("tie-high-id", TRANSCRIPT, "2026-12-02 00:00:00", NARA, 9),
        _values("badge", BADGE, "2026-12-03 00:00:00", NARA, None),
        _values("newest", TRANSCRIPT, "2026-12-04 00:00:00", NARA, 10),
    )
    c = _registrar()
    r = _search(c, "st900001")
    tables = _tables(r.text)
    assert list(tables) == ["AIT Transcript", "Example Badge"], list(tables)  # Certify's order
    assert _ids(tables["AIT Transcript"]) == ["newest", "tie-high-id", "tie-low-id", "old"]
    assert _ids(tables["Example Badge"]) == ["badge"]
    assert _state(r.text, "old") == "Revoked"
    assert _state(r.text, "newest") == "Active"
    assert _state(r.text, "badge") == "Not revocable"
    assert FakeCertify.status_list_fetches == [LIST], FakeCertify.status_list_fetches  # once per page load


def test_a_row_of_another_issuer_id_is_found() -> None:
    _ledger(_values("other-issuer", TRANSCRIPT, "2026-12-02 00:00:00", NARA, 7, issuer="did:web:certify.example"))
    assert _ids(_search(_registrar(), "st900001").text) == ["other-issuer"]


def test_each_configurations_columns_are_the_indexed_keys_its_rows_carry_with_lists_joined() -> None:
    _ledger(
        _values("t1", TRANSCRIPT, "2026-12-02 00:00:00", {**NARA, "fullName": "Nara Madeup"}, 7),
        _values("t2", TRANSCRIPT, "2026-12-01 00:00:00", NARA, 8),
        _values("b1", BADGE, "2026-12-03 00:00:00", {"tokenSub": "st900001", "skills": ["Rust", "SQL"], "level": 3},
                None),
    )
    r = _search(_registrar(), "st900001")
    tables = _tables(r.text)
    assert _headers(tables["AIT Transcript"]) == ["Credential ID", "Issued", "State", "fullName", "registrationNo",
                                                   "tokenSub"], _headers(tables["AIT Transcript"])
    assert _headers(tables["Example Badge"]) == ["Credential ID", "Issued", "State", "level", "skills", "tokenSub"]
    assert "<td>Nara Madeup</td>" in _row_html(r.text, "t1")
    assert "<td></td>" in _row_html(r.text, "t2")  # t2 has no fullName
    assert "<td>Rust, SQL</td>" in _row_html(r.text, "b1") and "<td>3</td>" in _row_html(r.text, "b1")


def test_backslash_percent_and_underscore_are_matched_literally() -> None:
    _ledger(
        _values("underscore", TRANSCRIPT, "2026-12-01 00:00:06", {"tokenSub": "a_b"}, None),
        _values("any-char", TRANSCRIPT, "2026-12-01 00:00:05", {"tokenSub": "axb"}, None),
        _values("percent", TRANSCRIPT, "2026-12-01 00:00:04", {"tokenSub": "50%"}, None),
        _values("no-percent", TRANSCRIPT, "2026-12-01 00:00:03", {"tokenSub": "500"}, None),
        _values("backslash", TRANSCRIPT, "2026-12-01 00:00:02", {"tokenSub": "c\\d"}, None),
        _values("no-backslash", TRANSCRIPT, "2026-12-01 00:00:01", {"tokenSub": "cd"}, None),
    )
    c = _registrar()
    assert _ids(_search(c, "a_b").text) == ["underscore"]
    assert _ids(_search(c, "0%").text) == ["percent"]
    assert _ids(_search(c, "c\\d").text) == ["backslash"]
    assert _ids(_search(c, "\\").text) == ["backslash"]


def _many(count: int, ctype: str = TRANSCRIPT, start_second: int = 0, prefix: str = "n") -> list[str]:
    """count rows for one made-up student, one second apart, oldest first: ids n000, n001, ..., status index i."""
    return [_values(f"{prefix}{i:03d}", ctype,
                    f"2026-12-01 00:{(start_second + i) // 60:02d}:{(start_second + i) % 60:02d}", NARA, i)
            for i in range(count)]


def _link(html: str, name: str) -> dict[str, str] | None:
    """The query of the page's Older or Newer link, or None when it has none."""
    found = re.search(rf'<a href="/registrar\?([^"]*)">{name}</a>', html)
    return dict(parse_qsl(found.group(1).replace("&amp;", "&"))) if found else None


def test_exactly_100_matches_are_one_page() -> None:
    _ledger(*_many(100))
    r = _search(_registrar(), "st900001")
    assert len(_ids(r.text)) == 100
    assert _link(r.text, "Older") is None and _link(r.text, "Newer") is None


def test_101_matches_page_by_key_with_no_cap_and_no_repeat() -> None:
    _ledger(*_many(101))
    c = _registrar()
    first = _search(c, "st900001")
    assert _ids(first.text) == [f"n{i:03d}" for i in range(100, 0, -1)], _ids(first.text)[:3]
    older = _link(first.text, "Older")
    assert older is not None and _link(first.text, "Newer") is None
    second = c.get("/registrar", params=older)
    assert _ids(second.text) == ["n000"], _ids(second.text)
    assert _link(second.text, "Older") is None
    back = c.get("/registrar", params=_link(second.text, "Newer"))
    assert _ids(back.text) == _ids(first.text)


def test_a_row_added_between_pages_is_neither_repeated_nor_skipped() -> None:
    _ledger(*_many(101))
    c = _registrar()
    first = _search(c, "st900001")
    pg.superuser_sql("INSERT INTO certify.ledger (credential_id, issuer_id, issuance_date, credential_type, "
                     "indexed_attributes) VALUES ('https://ait.example/credential/late', 'x', '2026-12-09', "
                     f"'{TRANSCRIPT}', '{json.dumps(NARA)}')")
    second = c.get("/registrar", params=_link(first.text, "Older"))
    assert _ids(second.text) == ["n000"], _ids(second.text)


def test_configurations_split_across_pages_show_only_the_tables_with_rows_on_the_page() -> None:
    _ledger(*_many(3, BADGE, prefix="b"), *_many(100, TRANSCRIPT, start_second=10, prefix="t"))  # badges oldest
    c = _registrar()
    first = _search(c, "st900001")
    assert list(_tables(first.text)) == ["AIT Transcript"], list(_tables(first.text))
    second = c.get("/registrar", params=_link(first.text, "Older"))
    assert list(_tables(second.text)) == ["Example Badge"], list(_tables(second.text))
    assert len(_ids(second.text)) == 3


def test_a_broken_page_key_is_refused() -> None:
    _ledger(*_many(3))
    r = _search(_registrar(), "st900001", older="not-a-key")
    assert r.status_code == 400 and "page link is broken" in r.text, r.text
    assert _ids(r.text) == []


def test_issue_dates_render_in_the_configured_zone_and_sort_by_their_utc_instant() -> None:
    _ledger(_values("nara-1", TRANSCRIPT, "2026-12-02 08:03:58.642", NARA, 7))
    row = _row_html(_search(_registrar(), "st900001").text, "nara-1")
    assert "2026-12-02 17:03 JST" in row, row  # the ledger stores UTC without a zone; Tokyo is UTC+9
    assert 'data-sort="2026-12-02T08:03:58.642+00:00"' in row, row


def test_a_row_of_a_type_no_configuration_has_shows_as_an_unknown_configuration_with_its_type() -> None:
    _ledger(_values("gone", "RemovedCredential,VerifiableCredential", "2026-12-02 00:00:00", NARA, None))
    tables = _tables(_search(_registrar(), "st900001").text)
    assert list(tables) == ["Unknown configuration (RemovedCredential,VerifiableCredential)"], list(tables)


def test_finding_nothing_says_so() -> None:
    _ledger(_values("nara-1", TRANSCRIPT, "2026-12-02 00:00:00", NARA, 7))
    r = _search(_registrar(), "st999")
    assert r.status_code == 200
    assert 'Found nothing: no credential has tokenSub containing "st999"' in r.text, r.text
    assert "can't be read" not in r.text and _tables(r.text) == {}


def _database_down() -> None:
    pg.superuser_sql("ALTER ROLE certify_reader NOLOGIN")


def _database_up() -> None:
    pg.superuser_sql("ALTER ROLE certify_reader LOGIN")


def test_an_unreadable_database_says_so_and_the_request_queue_still_renders() -> None:
    _ledger(_values("nara-1", TRANSCRIPT, "2026-12-02 00:00:00", NARA, 7))
    c = _registrar()
    student = fixtures.list_students()[1]
    s = TestClient(app)
    s.post("/student/login", data={"persona_id": student["id"]})
    s.post("/student/request", data={"degree_id": fixtures.list_degrees(student)[0]["degreeId"]})
    _database_down()
    try:
        r = _search(c, "st900001")
    finally:
        _database_up()
    assert r.status_code == 200
    assert r.text.count("The credential list can't be read right now") == 1, r.text
    assert "Found nothing" not in r.text and "reach Certify" not in r.text
    assert "Pending (1)" in r.text and student["id"] in r.text, r.text


def test_a_field_not_in_the_setting_is_refused_without_reading_the_database() -> None:
    c = _registrar()
    _database_down()  # a query would show the database error
    try:
        r = _search(c, "Nara", field="fullName")
    finally:
        _database_up()
    assert r.status_code == 400
    assert "isn&#39;t a searchable field" in r.text, r.text
    assert "can't be read" not in r.text


def _action_form(html: str, cid: str, action: str) -> dict[str, str]:
    """The hidden fields of the row's Revoke or Restore form, as the browser would send them."""
    forms = [f for f in _row_html(html, cid).split("<form")[1:] if f'value="{action}"' in f]
    assert len(forms) == 1, f"{cid} should offer {action} exactly once"
    fields = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)"', forms[0]))
    return {**fields, "action": action}


def test_revoke_and_restore_from_a_search_row_send_the_ledgers_status_entry_and_return_to_the_same_page() -> None:
    _ledger(*_many(101))  # n007 is revoked (REVOKED_INDEXES); n050 is active
    c = _registrar()
    page = c.get("/registrar", params=_link(_search(c, "st900001").text, "Older"))  # page 2: n000
    first = c.get("/registrar", params=_link(page.text, "Newer"))
    for cid, action, status in (("n050", "revoke", True), ("n007", "restore", False)):
        FakeCertify.status_calls.clear()
        r = c.post("/registrar/credentials/status", data=_action_form(first.text, cid, action), follow_redirects=False)
        assert r.status_code == 303
        [call] = FakeCertify.status_calls
        assert call["credentialId"] == f"https://ait.example/credential/{cid}" and call["status"] is status, call
        entry = call["credentialStatus"]
        assert entry["statusListIndex"] == int(cid[1:]) and entry["statusPurpose"] == "revocation", entry
        assert entry["statusListCredential"].endswith(f"/credentials/status-list/{LIST}"), entry
        back = c.get(r.headers["location"])
        assert "0 to 60 seconds from now" in back.text, back.text
        assert _ids(back.text) == _ids(first.text)  # the same search, on the same page


def main() -> None:
    test_part_of_a_value_in_any_case_finds_only_the_rows_that_contain_it()
    test_rows_are_newest_first_grouped_per_configuration_with_their_states()
    test_a_row_of_another_issuer_id_is_found()
    test_each_configurations_columns_are_the_indexed_keys_its_rows_carry_with_lists_joined()
    test_backslash_percent_and_underscore_are_matched_literally()
    test_exactly_100_matches_are_one_page()
    test_101_matches_page_by_key_with_no_cap_and_no_repeat()
    test_a_row_added_between_pages_is_neither_repeated_nor_skipped()
    test_configurations_split_across_pages_show_only_the_tables_with_rows_on_the_page()
    test_a_broken_page_key_is_refused()
    test_issue_dates_render_in_the_configured_zone_and_sort_by_their_utc_instant()
    test_a_row_of_a_type_no_configuration_has_shows_as_an_unknown_configuration_with_its_type()
    test_finding_nothing_says_so()
    test_an_unreadable_database_says_so_and_the_request_queue_still_renders()
    test_a_field_not_in_the_setting_is_refused_without_reading_the_database()
    test_revoke_and_restore_from_a_search_row_send_the_ledgers_status_entry_and_return_to_the_same_page()
    print("portal/test_ledger_search.py: all tests passed")


if __name__ == "__main__":
    main()
