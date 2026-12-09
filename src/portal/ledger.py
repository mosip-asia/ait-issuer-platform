"""Certify's ledger table, read as the Portal's read-only role certify_reader (deploy/base/certify_reader.sql).

The role reads only the ledger columns the Portal shows. scripts/deploy.sh creates it and sets its password on every run.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

import psycopg

from portal import times
from portal.credentials import CredentialRow, StatusEntry

# Where the database is and who the Portal connects as, set in deploy/<installation>/portal.env, with psycopg's name for
# each. No default: the Portal refuses to start without one (connection_settings).
ENV_FILE_SETTINGS = {"CERTIFY_DB_HOST": "host", "CERTIFY_DB_NAME": "dbname", "CERTIFY_DB_USER": "user"}
# The role's password, from .env through Compose's environment: (compose.mock.yaml), as POSTGRES_PASSWORD is.
PASSWORD_SETTING = "CERTIFY_DB_PASSWORD"
# The role deploy/base/certify_reader.sql creates, and the database it reads.
READER, DATABASE = "certify_reader", "inji_certify"

PAGE_SIZE = 100
CONNECT_TIMEOUT_S = 5
STATEMENT_TIMEOUT_MS = 10_000
UNKNOWN_CONFIGURATION = "Unknown configuration"


def connection_settings(environ: Mapping[str, str]) -> dict[str, str]:
    """psycopg's connect arguments from the settings. Raises naming the first setting that is missing."""
    for setting in ENV_FILE_SETTINGS:
        if not environ.get(setting):
            raise RuntimeError(f"{setting} is not set: set it in the Installation's portal.env")
    if not environ.get(PASSWORD_SETTING):
        raise RuntimeError(f"{PASSWORD_SETTING} is not set: set it in .env, which Compose passes to the Portal")
    return {**{arg: environ[setting] for setting, arg in ENV_FILE_SETTINGS.items()}, "password": environ[PASSWORD_SETTING]}


class LedgerUnavailableError(Exception):
    """The ledger table could not be read: the database is unreachable, refused the role, or timed out."""


@dataclass(frozen=True)
class Cursor:
    """Where a page starts: the rows just older, or just newer, than one row (its issue date and id)."""

    direction: Literal["older", "newer"]
    issued: datetime
    row_id: int


@dataclass(frozen=True)
class Page:
    """One page of ledger rows, newest first, with the cursors of the pages either side (None: there is none)."""

    rows: list[CredentialRow]
    older: Cursor | None
    newer: Cursor | None


def contains_pattern(value: str) -> str:
    r"""An ILIKE pattern (escape character \) that finds the value anywhere, with its \, % and _ matched literally."""
    return "%" + value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _scalar_text(value: str) -> str:
    return f"CASE jsonb_typeof({value}) WHEN 'string' THEN {value} #>> '{{}}' ELSE {value}::text END"


def _text(value: str) -> str:
    """SQL for an indexed value (a jsonb expression) as staff read it: text as stored, a list's items joined with ", ",
    anything else as JSON. The page shows this text and search matches it, so both read it from here."""
    return (f"CASE jsonb_typeof({value}) WHEN 'array' THEN (SELECT coalesce(string_agg({_scalar_text('item')}, ', ' "
            f"ORDER BY n), '') FROM jsonb_array_elements({value}) WITH ORDINALITY AS items(item, n)) "
            f"ELSE {_scalar_text(value)} END")


# Each indexed key and its text, as one JSON object.
_INDEXED_TEXT = f"(SELECT jsonb_object_agg(key, {_text('value')}) FROM jsonb_each(indexed_attributes))"


def _row(record: tuple, configurations: Mapping[str, str]) -> CredentialRow:
    _, credential_id, issuance_date, credential_type, indexed, status_details = record
    entry = status_details[0] if status_details else None
    return CredentialRow(
        configuration=configurations.get(credential_type) or f"{UNKNOWN_CONFIGURATION} ({credential_type})",
        credential_id=credential_id,
        issued=times.ledger_timestamp(issuance_date),
        status=None if entry is None else StatusEntry(entry["status_list_credential_id"], entry["status_list_index"],
                                                      entry["status_purpose"]),
        indexed=indexed or {},
    )


def _fetch(settings: Mapping[str, str], query: str, params: Mapping[str, object]) -> list[tuple]:
    try:
        with psycopg.connect(**settings, connect_timeout=CONNECT_TIMEOUT_S,
                             options=f"-c statement_timeout={STATEMENT_TIMEOUT_MS}") as conn:
            return conn.execute(query, params).fetchall()
    except psycopg.Error as exc:
        raise LedgerUnavailableError(str(exc).strip()) from exc


def indexed_keys(settings: Mapping[str, str], credential_type: str | None = None) -> list[str]:
    """Every indexed key the ledger's rows carry, by name: of one type string's rows, or of every row (None). These are
    the fields staff can search: Certify writes only the values its indexed-mappings pick, so no other field exists."""
    condition = " AND credential_type = %(type)s" if credential_type is not None else ""
    records = _fetch(settings, "SELECT DISTINCT jsonb_object_keys(indexed_attributes) AS key FROM certify.ledger "
                               f"WHERE jsonb_typeof(indexed_attributes) = 'object'{condition} ORDER BY key",
                     {"type": credential_type})
    return [key for (key,) in records]


def read_page(settings: Mapping[str, str], configurations: Mapping[str, str], cursor: Cursor | None = None,
              field: str | None = None, value: str = "", credential_id: str | None = None,
              credential_type: str | None = None) -> Page:
    """One page of ledger rows, newest first (issuance_date, then id), PAGE_SIZE at most, from the cursor (None: the
    newest page). With a field, only rows whose indexed value for it, as the page shows it, contains the value, in any
    case; with a credential_id, only rows whose credential ID contains it, in any case; with a credential_type, only
    that type string's rows. configurations maps each type string to its configuration's name."""
    conditions, params = [], {}
    if credential_type is not None:
        conditions.append("credential_type = %(type)s")
        params.update(type=credential_type)
    if field is not None:
        conditions.append(f"{_text('(indexed_attributes -> %(field)s)')} ILIKE %(pattern)s ESCAPE '\\'")
        params.update(field=field, pattern=contains_pattern(value))
    if credential_id is not None:
        conditions.append("credential_id ILIKE %(credential_id)s ESCAPE '\\'")
        params.update(credential_id=contains_pattern(credential_id))
    going_newer = cursor is not None and cursor.direction == "newer"
    if cursor is not None:
        conditions.append(f"(issuance_date, id) {'>' if going_newer else '<'} (%(at)s, %(id)s)")
        params.update(at=cursor.issued, id=cursor.row_id)
    direction = "ASC" if going_newer else "DESC"
    query = (f"SELECT id, credential_id, issuance_date, credential_type, {_INDEXED_TEXT}, credential_status_details "
             "FROM certify.ledger" + (" WHERE " + " AND ".join(conditions) if conditions else "")
             + f" ORDER BY issuance_date {direction}, id {direction} LIMIT {PAGE_SIZE + 1}")
    records = _fetch(settings, query, params)
    more = len(records) > PAGE_SIZE  # one row past the page: there is a page beyond it, in the direction read
    records = records[:PAGE_SIZE]
    if going_newer:
        records.reverse()
    if not records:
        return Page([], None, None)
    newest, oldest = records[0], records[-1]
    # Coming from a cursor, its own row lies on the side we came from, so that side has a page.
    has_older = more if not going_newer else True
    has_newer = more if going_newer else cursor is not None
    return Page(
        rows=[_row(record, configurations) for record in records],
        older=Cursor("older", oldest[2], oldest[0]) if has_older else None,
        newer=Cursor("newer", newest[2], newest[0]) if has_newer else None,
    )
