"""Every time rule the Portal uses: it parses and compares in UTC, shows times in the Installation's zone with
that zone's abbreviation, and refuses a time without a zone, except Certify's ledger issue date."""

from __future__ import annotations

from datetime import datetime, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# The Installation's time zone, an IANA name, set in deploy/<installation>/portal.env. No default.
ZONE_SETTING = "PORTAL_TIME_ZONE"


def installation_zone(name: str | None) -> ZoneInfo:
    """The zone the setting names. Raises naming the setting when it is missing or not an IANA zone."""
    if not name:
        raise RuntimeError(f"{ZONE_SETTING} is not set: set it to an IANA time zone name")
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise RuntimeError(f"{ZONE_SETTING}={name!r} is not an IANA time zone") from exc


def parse(value: str) -> datetime:
    """A stored time, in UTC. A time without a zone is refused: it could be read in the wrong zone."""
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise ValueError(f"time without a zone: {value!r}")
    return dt.astimezone(timezone.utc)


def ledger_issue_date(value: str) -> datetime:
    """Certify's ledger issue date, in UTC. Certify stores it as UTC without a zone (2026-12-02T08:03:58.642)."""
    dt = datetime.fromisoformat(value)
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def ledger_timestamp(value: datetime) -> datetime:
    """The ledger table's issuance_date, in UTC. The column is a TIMESTAMP that Certify writes in UTC, so it comes
    without a zone. One with a zone is refused: the column is no longer what Certify 0.14 writes."""
    if value.tzinfo is not None:
        raise ValueError(f"ledger issuance_date with a zone: {value!r}")
    return value.replace(tzinfo=timezone.utc)


def sort_value(dt: datetime) -> str:
    """A time as a fixed-width UTC string, so the page can sort issue dates by instant and not by displayed text."""
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds")


def now_iso() -> str:
    """Now, in UTC, as the Portal stores it."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def display(value: datetime | str | None, zone: tzinfo) -> str:
    """A time for staff and students to read, in the Installation's zone and labelled with its abbreviation."""
    if not value:
        return ""
    dt = parse(value) if isinstance(value, str) else value  # a datetime comes from ledger_issue_date, always aware
    return dt.astimezone(zone).strftime("%Y-%m-%d %H:%M %Z")
