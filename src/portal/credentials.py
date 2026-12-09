"""The one row shape the staff pages show an issued credential in, whichever source filled it.

Two sources fill it: Certify's ledger table (portal/ledger.py), which the staff pages read, and Certify's ledger-search
API (search_rows here), the dormant route kept for the revert. The templates and the state lookup
(certify_client.states_by_entry) use only this shape.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from portal import certify_client, times


@dataclass(frozen=True)
class StatusEntry:
    """Where a credential's revocation bit is: the status list's id (Certify's list URL ends with it), the bit's index
    and the list's purpose."""

    list_id: str
    index: int
    purpose: str


@dataclass(frozen=True)
class CredentialRow:
    configuration: str  # the configuration's published name
    credential_id: str | None  # Certify stores its row before signing, so a failed signing can leave none
    issued: datetime  # aware, UTC
    status: StatusEntry | None  # None: issued without a status entry, so not revocable
    indexed: dict[str, str] = field(default_factory=dict)  # indexed key to its text; the API source has none


def tables(rows: list[CredentialRow], configurations: list[str], searchable: list[str]) -> list[dict]:
    """The rows as one table per configuration, in the configurations' order, each with its columns: the indexed keys
    its rows carry, the searchable fields first in the setting's order, then the others by name. A configuration with no
    rows gets an empty table. A configuration not in the list follows, in the order its rows came."""
    names = list(configurations)
    for row in rows:
        if row.configuration not in names:
            names.append(row.configuration)
    grouped = []
    for name in names:
        table_rows = [row for row in rows if row.configuration == name]
        carried = {key for row in table_rows for key in row.indexed}
        columns = [k for k in searchable if k in carried] + sorted(carried - set(searchable))
        grouped.append({"name": name, "columns": columns, "rows": table_rows})
    return grouped


def status_entry(answer: Mapping[str, Any]) -> StatusEntry | None:
    """A ledger-search answer's status entry, or None when Certify issued it without one."""
    if answer.get("statusListCredentialUrl") is None or answer.get("statusListIndex") is None:
        return None
    return StatusEntry(answer["statusListCredentialUrl"], answer["statusListIndex"], answer["statusPurpose"])


def search_rows(configuration: dict[str, str], field: str, value: str) -> list[CredentialRow]:
    """certify_client.search() for one configuration, in the row shape. Certify's answer carries no indexed values."""
    return [
        CredentialRow(
            configuration=configuration["name"],
            credential_id=answer["credentialId"],
            issued=times.ledger_issue_date(answer["issueDate"]),
            status=status_entry(answer),
        )
        for answer in certify_client.search(configuration["type"], field, value)
    ]


def fill_row_states(answers: list[dict[str, Any]]) -> None:
    """Set each ledger-search answer's "state", for the student side, which reads Certify's answers as they come."""
    entries = [status_entry(answer) for answer in answers]
    found = certify_client.states_by_entry(entries)
    for answer, entry in zip(answers, entries):
        answer["state"] = found[entry]
