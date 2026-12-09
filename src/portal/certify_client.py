"""Thin HTTP client for Certify's API: its issuer metadata, ledger search and public status lists.

It knows no credential type and no Installation's field: the configurations come from Certify's metadata, and the
field a search uses comes from the Installation's settings.
"""

from __future__ import annotations

import base64
import gzip
import os
from functools import lru_cache
from collections.abc import Iterable
from typing import Any

import httpx

from portal import times
from portal.credentials import CredentialRow, StatusEntry

# Certify's API and its DID document, set in deploy/<installation>/portal.env. No default: the Portal refuses to start
# without them (required_url).
URL_SETTINGS = ("CERTIFY_BASE_URL", "CERTIFY_DID_URL")
CERTIFY_BASE_URL = os.environ.get("CERTIFY_BASE_URL")
CERTIFY_DID_URL = os.environ.get("CERTIFY_DID_URL")

# The fields staff can search by, comma-separated, set in deploy/<installation>/portal.env. No default. They must
# equal the names of the Installation's mosip.certify.indexed-mappings.* properties: Certify searches only those.
FIELDS_SETTING = "PORTAL_SEARCHABLE_FIELDS"

ACTIVE, REVOKED, NOT_REVOCABLE = "active", "revoked", "not revocable"


class CertifyUnavailableError(Exception):
    """Certify (or certify-nginx) could not be reached."""


class CertifyRefusedError(Exception):
    """Certify answered a ledger search or the status call with an error. The message is Certify's answer."""


def searchable_fields(value: str | None) -> list[str]:
    """The fields the setting names, in its order. Raises naming the setting when it names none."""
    fields = [f.strip() for f in (value or "").split(",") if f.strip()]
    if not fields:
        raise RuntimeError(f"{FIELDS_SETTING} is not set: set it to the Installation's indexed fields, comma-separated")
    return fields


def required_url(setting: str, value: str | None) -> str:
    """The URL the setting holds. Raises naming the setting when it is not set."""
    if not value:
        raise RuntimeError(f"{setting} is not set: set it in the Installation's portal.env")
    return value


def _get(url: str, what: str) -> Any:
    try:
        resp = httpx.get(url, timeout=10.0)
        resp.raise_for_status()
        return resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise CertifyUnavailableError(f"{what} failed: {exc}") from exc


@lru_cache
def _issuer_did() -> str:
    return "did:key:" + _get(CERTIFY_DID_URL, "resolving the issuer DID")["verificationMethod"][0]["publicKeyMultibase"]


def credential_configurations() -> list[dict[str, str]]:
    """Each ldp_vc configuration Certify publishes: its published name, and the type string the ledger stores for it
    (the credential_definition types, sorted and comma-joined). Other formats are skipped."""
    metadata = _get(f"{CERTIFY_BASE_URL}/.well-known/openid-credential-issuer", "reading the issuer metadata")
    configurations = []
    for key, config in metadata.get("credential_configurations_supported", {}).items():
        if config.get("format") != "ldp_vc":
            continue
        display = config.get("display") or [{}]
        configurations.append(
            {
                "name": display[0].get("name") or key,
                "type": ",".join(sorted(config["credential_definition"]["type"])),
            }
        )
    return configurations


def search(credential_type: str, field: str, value: str) -> list[dict[str, Any]]:
    """Every credential of this type the issuer issued whose indexed field equals the value exactly."""
    try:
        resp = httpx.post(
            f"{CERTIFY_BASE_URL}/ledger-search",
            json={
                "issuerId": _issuer_did(),
                "credentialType": credential_type,
                "indexedAttributesEquals": {field: value},
            },
            timeout=10.0,
        )
    except httpx.HTTPError as exc:
        raise CertifyUnavailableError(f"ledger search failed: {exc}") from exc
    if resp.is_error:
        raise CertifyRefusedError(f"HTTP {resp.status_code}: {resp.text[:300]}")
    try:
        return resp.json() if resp.content else []  # Certify answers 204 when it finds nothing
    except ValueError as exc:
        raise CertifyUnavailableError(f"ledger search failed: {exc}") from exc


def search_rows(configuration: dict[str, str], field: str, value: str) -> list[CredentialRow]:
    """search() for one configuration, in the staff pages' row shape. Certify's answer carries no indexed values."""
    return [
        CredentialRow(
            configuration=configuration["name"],
            credential_id=answer["credentialId"],
            issued=times.ledger_issue_date(answer["issueDate"]),
            status=None if answer.get("statusListCredentialUrl") is None or answer.get("statusListIndex") is None
            else StatusEntry(answer["statusListCredentialUrl"], answer["statusListIndex"], answer["statusPurpose"]),
        )
        for answer in search(configuration["type"], field, value)
    ]


def states(entries: Iterable[StatusEntry | None]) -> dict[StatusEntry | None, str]:
    """Each status entry's state as Verifiers see it, from the public status lists, fetching each list once. No entry
    is not revocable."""
    lists: dict[str, str] = {}
    found: dict[StatusEntry | None, str] = {}
    for entry in entries:
        if entry is None:
            found[None] = NOT_REVOCABLE
            continue
        if entry.list_id not in lists:
            status_list = _get(f"{CERTIFY_BASE_URL}/credentials/status-list/{entry.list_id}", "reading a status list")
            lists[entry.list_id] = status_list["credentialSubject"]["encodedList"]
        found[entry] = REVOKED if _bitstring_bit(lists[entry.list_id], entry.index) else ACTIVE
    return found


def fill_row_states(rows: list[dict[str, Any]]) -> None:
    """Set each ledger-search answer's "state" (states()), for the student side, which reads Certify's answers."""
    entries = [
        None if row.get("statusListCredentialUrl") is None or row.get("statusListIndex") is None
        else StatusEntry(row["statusListCredentialUrl"], row["statusListIndex"], row.get("statusPurpose") or "")
        for row in rows
    ]
    found = states(entries)
    for row, entry in zip(rows, entries):
        row["state"] = found[entry]


def _bitstring_bit(encoded_list: str, index: int) -> bool:
    assert encoded_list[0] == "u", "expected multibase base64url ('u') encoding"
    b64 = encoded_list[1:]
    data = gzip.decompress(base64.urlsafe_b64decode(b64 + "=" * (-len(b64) % 4)))
    return bool((data[index // 8] >> (7 - index % 8)) & 1)


def set_status(credential_id: str, status_list: str, index: int, purpose: str, revoked: bool) -> None:
    """Revoke (revoked=True) or restore (False) one credential: Certify's one status call. It takes effect for
    Verifiers when Certify next writes its status lists, at the next minute mark."""
    list_url = f"{CERTIFY_BASE_URL}/credentials/status-list/{status_list}"
    try:
        resp = httpx.post(
            f"{CERTIFY_BASE_URL}/credentials/status",
            json={
                "credentialId": credential_id,
                "status": revoked,
                "credentialStatus": {
                    "id": f"{list_url}#{index}",
                    "type": "BitstringStatusListEntry",
                    "statusPurpose": purpose,
                    "statusListIndex": index,
                    "statusListCredential": list_url,
                },
            },
            timeout=10.0,
        )
    except httpx.HTTPError as exc:
        raise CertifyUnavailableError(f"status call failed: {exc}") from exc
    if resp.is_error:
        raise CertifyRefusedError(f"HTTP {resp.status_code}: {resp.text[:300]}")
