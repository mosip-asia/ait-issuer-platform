"""The one row shape the staff pages show an issued credential in, whichever source filled it.

Two sources fill it: Certify's ledger table (portal/ledger.py), which the staff pages read, and Certify's ledger-search
API (certify_client.search_rows), the dormant route kept for the revert. The templates and the state lookup
(certify_client.states) use only this shape.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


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


def tables(rows: list[CredentialRow], configurations: list[str]) -> list[dict]:
    """The rows as one table per configuration, in the configurations' order, each with its columns: the indexed keys
    its rows carry, sorted. A configuration with no rows gets an empty table. A configuration not in the list follows,
    in the order its rows came."""
    names = list(configurations)
    for row in rows:
        if row.configuration not in names:
            names.append(row.configuration)
    grouped = []
    for name in names:
        table_rows = [row for row in rows if row.configuration == name]
        columns = sorted({key for row in table_rows for key in row.indexed})
        grouped.append({"name": name, "columns": columns, "rows": table_rows})
    return grouped
