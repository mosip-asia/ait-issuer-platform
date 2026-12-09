"""Certify's ledger table, read as the Portal's read-only role certify_reader (deploy/base/certify_reader.sql).

The role reads only the ledger columns the Portal shows. scripts/deploy.sh creates it and sets its password on every run.
"""

from __future__ import annotations

from collections.abc import Mapping

# Where the database is and who the Portal connects as, set in deploy/<installation>/portal.env, with psycopg's name for
# each. No default: the Portal refuses to start without one (connection_settings).
ENV_FILE_SETTINGS = {"CERTIFY_DB_HOST": "host", "CERTIFY_DB_NAME": "dbname", "CERTIFY_DB_USER": "user"}
# The role's password, from .env through Compose's environment: (compose.mock.yaml), as POSTGRES_PASSWORD is.
PASSWORD_SETTING = "CERTIFY_DB_PASSWORD"
# The role deploy/base/certify_reader.sql creates, and the database it reads.
READER, DATABASE = "certify_reader", "inji_certify"


def connection_settings(environ: Mapping[str, str]) -> dict[str, str]:
    """psycopg's connect arguments from the settings. Raises naming the first setting that is missing."""
    for setting in ENV_FILE_SETTINGS:
        if not environ.get(setting):
            raise RuntimeError(f"{setting} is not set: set it in the Installation's portal.env")
    if not environ.get(PASSWORD_SETTING):
        raise RuntimeError(f"{PASSWORD_SETTING} is not set: set it in .env, which Compose passes to the Portal")
    return {**{arg: environ[setting] for setting, arg in ENV_FILE_SETTINGS.items()}, "password": environ[PASSWORD_SETTING]}
