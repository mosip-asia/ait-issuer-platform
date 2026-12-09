"""Every installation's sign-in identities match its adapter CSV: one Keycloak user per CSV row, with the row's `id`
as username, plus the smoke's unknown persona, which signs in but has no row; and the smoke personas among them.
Every installation's Portal settings file sets a valid time zone, Certify's URLs, and searchable fields equal to the fields Certify
indexes for that installation, and the database settings for the reader role, without its password.

Host only, no Docker. Run: python3 tests/test_installations.py
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
INSTALLATIONS = REPO_ROOT / "deploy"
NAMES = sorted(p.parent.name for p in INSTALLATIONS.glob("*/smoke.json"))

sys.path.insert(0, str(REPO_ROOT / "src"))
from portal import certify_client, ledger, times  # noqa: E402


def csv_ids(installation: str) -> list[str]:
    """The adapter CSV's id column for the installation."""
    with open(INSTALLATIONS / installation / "adapter" / "student_identity_data.csv", newline="", encoding="utf-8") as f:
        return [row["id"] for row in csv.DictReader(f)]


def realm_usernames(installation: str) -> list[str]:
    realm = json.loads((INSTALLATIONS / installation / "mock" / "keycloak-realm.json").read_text(encoding="utf-8"))
    return [user["username"] for user in realm["users"]]


def smoke_fixtures(installation: str) -> list[dict]:
    return json.loads((INSTALLATIONS / installation / "smoke.json").read_text(encoding="utf-8"))


def unknown_personas(installation: str) -> set[str]:
    return {fixture["unknown"] for fixture in smoke_fixtures(installation)}


def test_every_installation_is_found() -> None:
    assert {"ait", "hackathon"} <= set(NAMES), NAMES


def test_every_realm_user_but_the_smokes_unknown_persona_has_a_csv_row() -> None:
    for installation in NAMES:
        users = [u for u in realm_usernames(installation) if u not in unknown_personas(installation)]
        assert sorted(users) == sorted(csv_ids(installation)), installation


def test_the_hackathon_realm_holds_the_three_roster_personas_and_the_unknown_one() -> None:
    assert sorted(realm_usernames("hackathon")) == ["hack-2026-0001", "hack-2026-0002", "hack-2026-0003", "hack-2026-9999"]


def test_smoke_personas_can_sign_in() -> None:
    for installation in NAMES:
        users = set(realm_usernames(installation))
        for fixture in smoke_fixtures(installation):
            eligible = fixture["eligible"]  # one persona or a list
            eligible = [eligible] if isinstance(eligible, str) else eligible
            assert {*eligible, *fixture["refused"], fixture["unknown"]} <= users, (installation, fixture["scope"])


def test_the_unknown_smoke_persona_can_sign_in_but_has_no_record() -> None:
    """Each type's `unknown` persona gets a token, and the Adapter has no record of it: Certify answers `no_record`
    for it with the gate on or off, and so does the Gateway's 404."""
    for installation in NAMES:
        for fixture in smoke_fixtures(installation):
            assert isinstance(fixture["unknown"], str) and fixture["unknown"], (installation, fixture["scope"])
            assert fixture["unknown"] not in csv_ids(installation), (installation, fixture["scope"], fixture["unknown"])


def portal_settings(installation: str) -> dict[str, str]:
    """The installation's Portal settings file (Compose's env_file for demo-app), as KEY=VALUE pairs."""
    lines = (INSTALLATIONS / installation / "portal.env").read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if line.strip() and not line.startswith("#"))


def test_every_installations_portal_sets_a_valid_time_zone() -> None:
    for installation in NAMES:
        times.installation_zone(portal_settings(installation).get(times.ZONE_SETTING))


def test_every_installations_portal_sets_certifys_urls() -> None:
    for installation in NAMES:
        for setting in certify_client.URL_SETTINGS:
            certify_client.required_url(setting, portal_settings(installation).get(setting))


def test_every_installations_portal_reads_the_ledger_as_the_reader_role_and_keeps_its_password_out() -> None:
    for installation in NAMES:
        settings = portal_settings(installation)
        assert ledger.PASSWORD_SETTING not in settings, (installation, "the password belongs in .env")
        connect = ledger.connection_settings({**settings, ledger.PASSWORD_SETTING: "from .env"})
        assert connect["user"] == ledger.READER and connect["dbname"] == ledger.DATABASE, (installation, connect)


def indexed_fields(installation: str) -> list[str]:
    """The names of the installation's mosip.certify.indexed-mappings.* properties: the fields Certify can search."""
    prefix = "mosip.certify.indexed-mappings."
    lines = (INSTALLATIONS / installation / "certify" / "certify-installation.properties").read_text(encoding="utf-8")
    return [line.split("=", 1)[0][len(prefix):] for line in lines.splitlines() if line.startswith(prefix)]


def test_every_installations_portal_searches_exactly_the_fields_certify_indexes() -> None:
    for installation in NAMES:
        fields = certify_client.searchable_fields(portal_settings(installation).get(certify_client.FIELDS_SETTING))
        indexed = indexed_fields(installation)
        assert indexed, installation
        assert sorted(fields) == sorted(indexed), (installation, fields, indexed)
        assert len(fields) == len(set(fields)), (installation, fields)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS {name}")
