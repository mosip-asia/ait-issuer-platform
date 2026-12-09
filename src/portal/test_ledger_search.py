"""Staff search reads Certify's ledger table. Run: python3 src/portal/test_ledger_search.py

The Portal reads a real Postgres as certify_reader; Certify is faked at its HTTP boundary (portal/ledger_test_portal.py,
which needs psql and a Postgres superuser through PGHOST, PGPORT, PGUSER, PGPASSWORD). Every student and value here is
made up."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from portal.ledger_test_portal import (  # noqa: E402  (sets the Portal's settings before it loads)
    BADGE, LIST, NARA, SOMCHAI, TRANSCRIPT, FakeCertify, add_late_row, app, database_down, ids, ledger, link, many,
    registrar, values,
)
from fastapi.testclient import TestClient  # noqa: E402

from portal import fixtures  # noqa: E402


def _tables(html: str) -> dict[str, str]:
    """Each results table's heading and the HTML up to the next one."""
    parts = html.split('<h3 class="configuration">')[1:]
    return {p.split("</h3>", 1)[0].strip(): p.split("</h3>", 1)[1] for p in parts}


def ids(html: str) -> list[str]:
    """The credential IDs shown, in page order, without Certify's URL prefix."""
    return re.findall(r'<code class="credential-id">https://ait\.example/credential/([^<]*)</code>', html)


def test_part_of_a_value_in_any_case_finds_only_the_rows_that_contain_it() -> None:
    ledger(
        values("nara-1", TRANSCRIPT, "2026-12-02 08:03:58.642", NARA, 7),
        values("somchai-1", TRANSCRIPT, "2026-12-02 09:00:00", SOMCHAI, 8),
        values("nara-2", BADGE, "2026-12-01 01:00:00", NARA, None),
    )
    c = registrar()
    r = c.get("/registrar", params={"field": "tokenSub", "value": "T900001"})
    assert r.status_code == 200, r.text
    assert sorted(ids(r.text)) == ["nara-1", "nara-2"], ids(r.text)
    r = c.get("/registrar", params={"field": "registrationNo", "value": "T90000"})
    assert sorted(ids(r.text)) == ["nara-1", "nara-2", "somchai-1"], ids(r.text)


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
    ledger(
        values("old", TRANSCRIPT, "2026-12-01 00:00:00", NARA, 7),
        values("tie-low-id", TRANSCRIPT, "2026-12-02 00:00:00", NARA, 8),
        values("tie-high-id", TRANSCRIPT, "2026-12-02 00:00:00", NARA, 9),
        values("badge", BADGE, "2026-12-03 00:00:00", NARA, None),
        values("newest", TRANSCRIPT, "2026-12-04 00:00:00", NARA, 10),
    )
    c = registrar()
    r = _search(c, "st900001")
    tables = _tables(r.text)
    assert list(tables) == ["AIT Transcript", "Example Badge"], list(tables)  # Certify's order
    assert ids(tables["AIT Transcript"]) == ["newest", "tie-high-id", "tie-low-id", "old"]
    assert ids(tables["Example Badge"]) == ["badge"]
    assert _state(r.text, "old") == "Revoked"
    assert _state(r.text, "newest") == "Active"
    assert _state(r.text, "badge") == "Not revocable"
    assert FakeCertify.status_list_fetches == [LIST], FakeCertify.status_list_fetches  # once per page load


def test_a_row_of_another_issuer_id_is_found() -> None:
    ledger(values("other-issuer", TRANSCRIPT, "2026-12-02 00:00:00", NARA, 7, issuer="did:web:certify.example"))
    assert ids(_search(registrar(), "st900001").text) == ["other-issuer"]


def test_columns_are_the_searchable_fields_in_the_settings_order_then_the_other_indexed_keys_by_name() -> None:
    ledger(
        values("t1", TRANSCRIPT, "2026-12-02 00:00:00", {**NARA, "fullName": "Nara Madeup"}, 7),
        values("t2", TRANSCRIPT, "2026-12-01 00:00:00", NARA, 8),
        values("b1", BADGE, "2026-12-03 00:00:00", {"tokenSub": "st900001", "skills": ["Rust", "SQL"], "level": 3},
                None),
    )
    r = _search(registrar(), "st900001")
    tables = _tables(r.text)
    assert _headers(tables["AIT Transcript"]) == ["Credential ID", "Issued", "State", "tokenSub", "registrationNo",
                                                   "fullName"], _headers(tables["AIT Transcript"])
    assert _headers(tables["Example Badge"]) == ["Credential ID", "Issued", "State", "tokenSub", "level", "skills"]
    assert "<td>Nara Madeup</td>" in _row_html(r.text, "t1")
    assert "<td></td>" in _row_html(r.text, "t2")  # t2 has no fullName
    assert "<td>Rust, SQL</td>" in _row_html(r.text, "b1") and "<td>3</td>" in _row_html(r.text, "b1")


def test_a_value_is_matched_by_the_text_the_page_shows_a_list_joined_and_quotes_as_stored() -> None:
    ledger(
        values("list", TRANSCRIPT, "2026-12-03 00:00:00", {"tokenSub": ["st900001", "st900009"]}, None),
        values("list-quote", TRANSCRIPT, "2026-12-02 00:00:00", {"tokenSub": ['say "hi"', "st900005"]}, None),
        values("quote", TRANSCRIPT, "2026-12-01 00:00:00", {"tokenSub": 'Nara "Nui" Madeup'}, None),
    )
    c = registrar()
    r = _search(c, "st900001, st900009")  # the joined text the page shows
    assert ids(r.text) == ["list"], ids(r.text)
    assert "<td>st900001, st900009</td>" in _row_html(r.text, "list")
    assert ids(_search(c, '"st900001"').text) == [], "matched the list's JSON text, not the text shown"
    assert ids(_search(c, '["').text) == []
    assert ids(_search(c, 'say "hi", st900005').text) == ["list-quote"]  # a " in an item as stored, not as \"
    assert ids(_search(c, 'Nara "Nui"').text) == ["quote"]


def test_backslash_percent_and_underscore_are_matched_literally() -> None:
    ledger(
        values("underscore", TRANSCRIPT, "2026-12-01 00:00:06", {"tokenSub": "a_b"}, None),
        values("any-char", TRANSCRIPT, "2026-12-01 00:00:05", {"tokenSub": "axb"}, None),
        values("percent", TRANSCRIPT, "2026-12-01 00:00:04", {"tokenSub": "50%"}, None),
        values("no-percent", TRANSCRIPT, "2026-12-01 00:00:03", {"tokenSub": "500"}, None),
        values("backslash", TRANSCRIPT, "2026-12-01 00:00:02", {"tokenSub": "c\\d"}, None),
        values("no-backslash", TRANSCRIPT, "2026-12-01 00:00:01", {"tokenSub": "cd"}, None),
    )
    c = registrar()
    assert ids(_search(c, "a_b").text) == ["underscore"]
    assert ids(_search(c, "0%").text) == ["percent"]
    assert ids(_search(c, "c\\d").text) == ["backslash"]
    assert ids(_search(c, "\\").text) == ["backslash"]


def _link(html: str, name: str) -> dict[str, str] | None:
    return link(html, "/registrar", name)


def test_exactly_100_matches_are_one_page() -> None:
    ledger(*many(100))
    r = _search(registrar(), "st900001")
    assert len(ids(r.text)) == 100
    assert _link(r.text, "Older") is None and _link(r.text, "Newer") is None


def test_101_matches_page_by_key_with_no_cap_and_no_repeat() -> None:
    ledger(*many(101))
    c = registrar()
    first = _search(c, "st900001")
    assert ids(first.text) == [f"n{i:03d}" for i in range(100, 0, -1)], ids(first.text)[:3]
    older = _link(first.text, "Older")
    assert older is not None and _link(first.text, "Newer") is None
    second = c.get("/registrar", params=older)
    assert ids(second.text) == ["n000"], ids(second.text)
    assert _link(second.text, "Older") is None
    back = c.get("/registrar", params=_link(second.text, "Newer"))
    assert ids(back.text) == ids(first.text)


def test_a_row_added_between_pages_is_neither_repeated_nor_skipped() -> None:
    ledger(*many(101))
    c = registrar()
    first = _search(c, "st900001")
    add_late_row(NARA)
    second = c.get("/registrar", params=_link(first.text, "Older"))
    assert ids(second.text) == ["n000"], ids(second.text)


def test_configurations_split_across_pages_show_only_the_tables_with_rows_on_the_page() -> None:
    ledger(*many(3, BADGE, prefix="b"), *many(100, TRANSCRIPT, start_second=10, prefix="t"))  # badges oldest
    c = registrar()
    first = _search(c, "st900001")
    assert list(_tables(first.text)) == ["AIT Transcript"], list(_tables(first.text))
    second = c.get("/registrar", params=_link(first.text, "Older"))
    assert list(_tables(second.text)) == ["Example Badge"], list(_tables(second.text))
    assert len(ids(second.text)) == 3


def test_a_broken_page_key_is_refused() -> None:
    ledger(*many(3))
    r = _search(registrar(), "st900001", older="not-a-key")
    assert r.status_code == 400 and "page link is broken" in r.text, r.text
    assert ids(r.text) == []


def test_issue_dates_render_in_the_configured_zone_and_sort_by_their_utc_instant() -> None:
    ledger(values("nara-1", TRANSCRIPT, "2026-12-02 08:03:58.642", NARA, 7))
    row = _row_html(_search(registrar(), "st900001").text, "nara-1")
    assert "2026-12-02 17:03 JST" in row, row  # the ledger stores UTC without a zone; Tokyo is UTC+9
    assert 'data-sort="2026-12-02T08:03:58.642+00:00"' in row, row


def test_a_row_of_a_type_no_configuration_has_shows_as_an_unknown_configuration_with_its_type() -> None:
    ledger(values("gone", "RemovedCredential,VerifiableCredential", "2026-12-02 00:00:00", NARA, None))
    tables = _tables(_search(registrar(), "st900001").text)
    assert list(tables) == ["Unknown configuration (RemovedCredential,VerifiableCredential)"], list(tables)


def test_finding_nothing_says_so() -> None:
    ledger(values("nara-1", TRANSCRIPT, "2026-12-02 00:00:00", NARA, 7))
    r = _search(registrar(), "st999")
    assert r.status_code == 200
    assert 'Found nothing: no credential has tokenSub containing "st999"' in r.text, r.text
    assert "can't be read" not in r.text and _tables(r.text) == {}


def _errors(html: str) -> list[str]:
    """The text of each error the page shows."""
    return [" ".join(e.split()) for e in re.findall(r'<p class="error">(.*?)</p>', html, re.S)]


def test_an_unreadable_database_shows_only_the_fixed_message_and_the_request_queue_still_renders() -> None:
    ledger(values("nara-1", TRANSCRIPT, "2026-12-02 00:00:00", NARA, 7))
    c = registrar()
    student = fixtures.list_students()[1]
    s = TestClient(app)
    s.post("/student/login", data={"persona_id": student["id"]})
    s.post("/student/request", data={"degree_id": fixtures.list_degrees(student)[0]["degreeId"]})
    with database_down():
        r = _search(c, "st900001")
    assert r.status_code == 200
    assert _errors(r.text) == ["The credential list can't be read right now, so nothing was searched. This doesn't "
                               "mean the student has no credentials. Try again in a minute."], _errors(r.text)
    assert "Found nothing" not in r.text and "reach Certify" not in r.text
    assert "Pending (1)" in r.text and student["id"] in r.text, r.text


def test_a_field_not_in_the_setting_is_refused_without_reading_the_database() -> None:
    c = registrar()
    with database_down():  # a query would show the database error
        r = _search(c, "Nara", field="fullName")
    assert r.status_code == 400
    assert "isn&#39;t a searchable field" in r.text, r.text
    assert "can't be read" not in r.text


def test_a_row_without_a_credential_id_shows_its_state_and_offers_no_revoke_or_restore() -> None:
    ledger(  # a failed signing can leave a row with a status entry and no credential ID
        values(None, TRANSCRIPT, "2026-12-02 00:00:00", NARA, 7),  # its bit is set: revoked
        values(None, TRANSCRIPT, "2026-12-01 00:00:00", NARA, 8),  # active
    )
    r = _search(registrar(), "st900001")
    body = _tables(r.text)["AIT Transcript"].split("<tbody>", 1)[1].split("</tbody>", 1)[0]
    rows = re.findall(r"<tr>(.*?)</tr>", body, re.S)
    assert len(rows) == 2, body
    for row, state in zip(rows, ("Revoked", "Active")):
        assert '<code class="credential-id"></code>' in row and f"{state}<" in row, row
        assert "<form" not in row, row


def _action_form(html: str, cid: str, action: str) -> dict[str, str]:
    """The hidden fields of the row's Revoke or Restore form, as the browser would send them."""
    forms = [f for f in _row_html(html, cid).split("<form")[1:] if f'value="{action}"' in f]
    assert len(forms) == 1, f"{cid} should offer {action} exactly once"
    fields = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)"', forms[0]))
    return {**fields, "action": action}


def test_revoke_and_restore_from_a_search_row_send_the_ledgers_status_entry_and_return_to_the_same_page() -> None:
    ledger(*many(101))  # n007 is revoked (REVOKED_INDEXES); n050 is active
    c = registrar()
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
        assert ids(back.text) == ids(first.text)  # the same search, on the same page


def main() -> None:
    test_part_of_a_value_in_any_case_finds_only_the_rows_that_contain_it()
    test_rows_are_newest_first_grouped_per_configuration_with_their_states()
    test_a_row_of_another_issuer_id_is_found()
    test_columns_are_the_searchable_fields_in_the_settings_order_then_the_other_indexed_keys_by_name()
    test_a_value_is_matched_by_the_text_the_page_shows_a_list_joined_and_quotes_as_stored()
    test_backslash_percent_and_underscore_are_matched_literally()
    test_exactly_100_matches_are_one_page()
    test_101_matches_page_by_key_with_no_cap_and_no_repeat()
    test_a_row_added_between_pages_is_neither_repeated_nor_skipped()
    test_configurations_split_across_pages_show_only_the_tables_with_rows_on_the_page()
    test_a_broken_page_key_is_refused()
    test_issue_dates_render_in_the_configured_zone_and_sort_by_their_utc_instant()
    test_a_row_of_a_type_no_configuration_has_shows_as_an_unknown_configuration_with_its_type()
    test_finding_nothing_says_so()
    test_an_unreadable_database_shows_only_the_fixed_message_and_the_request_queue_still_renders()
    test_a_field_not_in_the_setting_is_refused_without_reading_the_database()
    test_revoke_and_restore_from_a_search_row_send_the_ledgers_status_entry_and_return_to_the_same_page()
    test_a_row_without_a_credential_id_shows_its_state_and_offers_no_revoke_or_restore()
    print("portal/test_ledger_search.py: all tests passed")


if __name__ == "__main__":
    main()
