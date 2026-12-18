"""The "All" page lists every issued credential from Certify's ledger table. Run: python3 src/portal/test_all_credentials.py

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
    BADGE, LIST, SOMCHAI, TRANSCRIPT, FakeCertify, add_late_row, app, database_down, ids, ledger, link, many,
    registrar, values,
)
from portal import ledger_test_portal as kit  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from portal import fixtures  # noqa: E402

PAGE = "/registrar/credentials"


def _cells(html: str, cid: str) -> list[str]:
    """The text of each cell in the credential's row, tags and surrounding space removed."""
    [row] = [tr for tr in re.findall(r"<tr>(.*?)</tr>", html, re.S) if f"/credential/{cid}<" in tr]
    return [re.sub(r"<[^>]*>", "", td).strip() for td in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]


def _headers(html: str) -> list[str]:
    head = html.split("<thead>", 1)[1].split("</thead>", 1)[0]
    return [h.strip() for h in re.findall(r"<th[^>]*>([^<]*)</th>", head)]


NARA = {**kit.NARA, "fullName": "Nara Madeup"}


def test_every_credential_of_every_configuration_shows_in_one_table_newest_first() -> None:
    ledger(  # inserted out of date order, so the id alone can't give the order
        values("newest", TRANSCRIPT, "2026-12-02 08:03:58.642", NARA, 9),
        values("nara-old", TRANSCRIPT, "2026-12-01 00:00:00", NARA, 7),
        values("tie-low-id", TRANSCRIPT, "2026-12-02 00:00:00", SOMCHAI, 8),
        values("tie-high-id", BADGE, "2026-12-02 00:00:00", {"tokenSub": "st900002"}, None),
    )
    r = registrar().get(PAGE)
    assert r.status_code == 200, r.text
    assert r.text.count("<table") == 1, r.text
    # The columns are every indexed key the ledger holds, by name: no setting names them.
    assert _headers(r.text) == ["Configuration", "Credential ID", "Issued", "State", "fullName", "registrationNo",
                                "tokenSub"], _headers(r.text)
    assert ids(r.text) == ["newest", "tie-high-id", "tie-low-id", "nara-old"], ids(r.text)
    assert _cells(r.text, "newest") == ["AIT Transcript", "https://ait.example/credential/newest", "2026-12-02 17:03 JST",
                                        "Active", "Nara Madeup", "st900001", "st900001"], _cells(r.text, "newest")
    assert _cells(r.text, "tie-high-id")[0] == "Example Badge"
    assert _cells(r.text, "tie-high-id")[3:] == ["Not revocable", "", "", "st900002"]  # missing values: empty
    assert _cells(r.text, "nara-old")[3] == "Revoked"
    assert FakeCertify.status_list_fetches == [LIST], FakeCertify.status_list_fetches  # once per page load


def _link(html: str, name: str) -> dict[str, str] | None:
    return link(html, PAGE, name)


def test_an_empty_ledger_says_nothing_was_issued() -> None:
    ledger()
    r = registrar().get(PAGE)
    assert r.status_code == 200, r.text
    assert "No credential has been issued yet." in r.text, r.text
    assert ids(r.text) == [] and "<table" not in r.text
    assert _link(r.text, "Older") is None and _link(r.text, "Newer") is None


def test_exactly_100_credentials_are_one_page() -> None:
    ledger(*many(100))
    r = registrar().get(PAGE)
    assert len(ids(r.text)) == 100
    assert _link(r.text, "Older") is None and _link(r.text, "Newer") is None


def test_101_credentials_page_by_key_both_ways() -> None:
    ledger(*many(101))
    c = registrar()
    first = c.get(PAGE)
    assert ids(first.text) == [f"n{i:03d}" for i in range(100, 0, -1)], ids(first.text)[:3]
    assert _link(first.text, "Newer") is None
    second = c.get(PAGE, params=_link(first.text, "Older"))
    assert ids(second.text) == ["n000"], ids(second.text)
    assert _link(second.text, "Older") is None
    back = c.get(PAGE, params=_link(second.text, "Newer"))
    assert ids(back.text) == ids(first.text)
    assert _link(back.text, "Newer") is None


def test_a_credential_issued_between_pages_is_neither_repeated_nor_skipped() -> None:
    ledger(*many(101))
    c = registrar()
    first = c.get(PAGE)
    add_late_row(NARA)
    second = c.get(PAGE, params=_link(first.text, "Older"))
    assert ids(second.text) == ["n000"], ids(second.text)
    newest = c.get(PAGE, params=_link(c.get(PAGE, params=_link(second.text, "Newer")).text, "Newer"))
    assert ids(newest.text) == ["late"], ids(newest.text)  # the new one waits on the page before the first


def test_a_broken_page_key_is_refused() -> None:
    ledger(*many(3))
    c = registrar()
    r = c.get(PAGE, params={"older": "not-a-key"})
    assert r.status_code == 400 and "That page link is broken" in r.text, r.text
    assert ids(r.text) == []
    both = c.get(PAGE, params={"older": "2026-12-01T00:00:02~3", "newer": "2026-12-01T00:00:00~1"})  # one or other
    assert both.status_code == 400 and "That page link is broken" in both.text, both.text
    assert ids(both.text) == []


def _options(html: str) -> list[str]:
    select = html.split('<select name="field"', 1)[1].split("</select>", 1)[0]
    return re.findall(r'<option value="([^"]*)"', select)


def test_the_field_list_is_the_credential_id_then_every_indexed_key_the_ledger_holds() -> None:
    ledger(
        values("t1", TRANSCRIPT, "2026-12-02 00:00:00", NARA, 7),
        values("b1", BADGE, "2026-12-01 00:00:00", {"tokenSub": "st900002", "level": 3}, None),
    )
    r = registrar().get(PAGE)
    assert _options(r.text) == ["credential_id", "fullName", "level", "registrationNo", "tokenSub"], _options(r.text)


def test_a_field_search_covers_every_configuration_in_any_case() -> None:
    ledger(
        values("t1", TRANSCRIPT, "2026-12-02 00:00:00", NARA, 7),
        values("b1", BADGE, "2026-12-01 00:00:00", {"tokenSub": "st900001"}, None),
        values("t2", TRANSCRIPT, "2026-12-03 00:00:00", SOMCHAI, 8),
    )
    r = registrar().get(PAGE, params={"field": "tokenSub", "value": "T900001"})
    assert r.status_code == 200, r.text
    assert ids(r.text) == ["t1", "b1"], ids(r.text)


def test_a_field_no_issued_credential_carries_is_refused() -> None:
    ledger(values("t1", TRANSCRIPT, "2026-12-02 00:00:00", NARA, 7))
    r = registrar().get(PAGE, params={"field": "dateOfBirth", "value": "1999"})
    assert r.status_code == 400
    assert "isn&#39;t a field of any issued credential" in r.text, r.text
    assert ids(r.text) == []


def test_the_credential_id_search_covers_the_whole_table_in_any_case() -> None:
    ledger(*many(101))
    c = registrar()
    assert "n000" not in ids(c.get(PAGE).text)  # not on page 1
    r = c.get(PAGE, params={"field": "credential_id", "value": " N000 "})
    assert r.status_code == 200, r.text
    assert ids(r.text) == ["n000"], ids(r.text)
    assert 'name="value" value="N000"' in r.text, r.text  # the box keeps what was searched
    nothing = c.get(PAGE, params={"field": "credential_id", "value": "n_00"})  # _ is literal, not any one character
    assert ids(nothing.text) == [], ids(nothing.text)
    assert 'Found nothing: no credential has credential_id containing "n_00".' in nothing.text, nothing.text
    assert "No credential has been issued yet." not in nothing.text


def test_the_credential_id_search_pages_by_key_and_keeps_the_search() -> None:
    ledger(*many(101, attrs=NARA), values("other", TRANSCRIPT, "2026-11-01 00:00:00", SOMCHAI, None))
    c = registrar()
    first = c.get(PAGE, params={"field": "credential_id", "value": "CREDENTIAL/N"})
    assert len(ids(first.text)) == 100
    older = _link(first.text, "Older")
    assert older is not None and (older["field"], older["value"]) == ("credential_id", "CREDENTIAL/N"), older
    second = c.get(PAGE, params=older)
    assert ids(second.text) == ["n000"], ids(second.text)  # "other" doesn't match
    assert _link(second.text, "Older") is None


def test_a_row_of_a_type_no_configuration_has_shows_as_an_unknown_configuration_with_its_type() -> None:
    ledger(
        values("gone", "RemovedCredential,VerifiableCredential", "2026-12-02 00:00:00", NARA, None),
        values("known", TRANSCRIPT, "2026-12-01 00:00:00", NARA, 8),
    )
    r = registrar().get(PAGE)
    assert _cells(r.text, "gone")[0] == "Unknown configuration (RemovedCredential,VerifiableCredential)", r.text
    assert _cells(r.text, "gone")[3:] == ["Not revocable", "Nara Madeup", "st900001", "st900001"]
    assert _cells(r.text, "known")[0] == "AIT Transcript"


def test_an_unreadable_database_shows_only_the_fixed_message_and_not_that_nothing_was_issued() -> None:
    ledger(values("nara-1", TRANSCRIPT, "2026-12-02 00:00:00", NARA, 7))
    c = registrar()
    with database_down():
        r = c.get(PAGE)
    assert r.status_code == 200
    errors = [" ".join(e.split()) for e in re.findall(r'<p class="error">(.*?)</p>', r.text, re.S)]
    assert errors == ["The credential list can't be read right now, so nothing is listed. This doesn't mean "
                      "nothing was issued. Try again in a minute."], errors  # no driver text: host, role
    assert "No credential has been issued" not in r.text and "Found nothing" not in r.text
    assert "reach Certify" not in r.text and ids(r.text) == []


def test_certify_down_says_so_and_not_that_nothing_was_issued() -> None:
    ledger(values("nara-1", TRANSCRIPT, "2026-12-02 00:00:00", NARA, 7))
    c = registrar()
    FakeCertify.metadata_down = True
    try:
        r = c.get(PAGE)
    finally:
        FakeCertify.metadata_down = False
    assert r.status_code == 200
    assert r.text.count("Couldn't reach Certify") == 1, r.text
    assert "No credential has been issued" not in r.text and "can't be read" not in r.text and ids(r.text) == []


def test_the_page_needs_the_registrar_sign_in_and_the_staff_navigation_links_it() -> None:
    ledger(values("nara-1", TRANSCRIPT, "2026-12-02 00:00:00", NARA, 7))
    r = TestClient(app).get(PAGE, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/registrar/login", r.headers
    student = TestClient(app)
    student.post("/student/login", data={"persona_id": fixtures.list_students()[0]["id"]})
    assert student.get("/student", follow_redirects=False).status_code == 200  # signed in, as a student
    assert student.get(PAGE, follow_redirects=False).headers["location"] == "/registrar/login"
    c = registrar()
    assert '<a href="/registrar/credentials">All credentials</a>' in c.get("/registrar").text
    assert '<a href="/registrar">Requests and search</a>' in c.get(PAGE).text


def main() -> None:
    test_every_credential_of_every_configuration_shows_in_one_table_newest_first()
    test_an_empty_ledger_says_nothing_was_issued()
    test_exactly_100_credentials_are_one_page()
    test_101_credentials_page_by_key_both_ways()
    test_a_credential_issued_between_pages_is_neither_repeated_nor_skipped()
    test_a_broken_page_key_is_refused()
    test_the_field_list_is_the_credential_id_then_every_indexed_key_the_ledger_holds()
    test_a_field_search_covers_every_configuration_in_any_case()
    test_a_field_no_issued_credential_carries_is_refused()
    test_the_credential_id_search_covers_the_whole_table_in_any_case()
    test_the_credential_id_search_pages_by_key_and_keeps_the_search()
    test_a_row_of_a_type_no_configuration_has_shows_as_an_unknown_configuration_with_its_type()
    test_an_unreadable_database_shows_only_the_fixed_message_and_not_that_nothing_was_issued()
    test_certify_down_says_so_and_not_that_nothing_was_issued()
    test_the_page_needs_the_registrar_sign_in_and_the_staff_navigation_links_it()
    print("portal/test_all_credentials.py: all tests passed")


if __name__ == "__main__":
    main()
