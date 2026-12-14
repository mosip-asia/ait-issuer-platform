"""The Portal's staff pages against a real ledger table, for test_ledger_search.py and test_all_credentials.py.

Importing it sets the Portal's settings, starts a fake Certify at its HTTP boundary (its issuer metadata, the public
status lists and the status call) and loads a fresh inji_certify with the reader role (portal/ledger_test_db.py), which
the Portal reads as certify_reader. Import it before portal.main. Every student and value here is made up. Needs psql
and a Postgres superuser through PGHOST, PGPORT, PGUSER, PGPASSWORD. The zone is Asia/Tokyo, not an Installation's
Asia/Bangkok, so no time can pass by accident.
"""

from __future__ import annotations

import base64
import gzip
import json
import os
import re
import socket
import tempfile
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


PORT = _free_port()
_db_file = tempfile.NamedTemporaryFile(delete=False, suffix=".db")
_db_file.close()
os.environ["PORTAL_DB"] = _db_file.name
os.environ["PORTAL_TIME_ZONE"] = "Asia/Tokyo"
os.environ["INJI_WEB_URL"] = "http://wallet.localhost"
os.environ["INJI_VERIFY_URL"] = "http://verifier.localhost"
os.environ["AUTH_SERVER_PUBLIC_URL"] = "http://auth.localhost/realms/ait"
os.environ["AUTH_SERVER_WALLET_CLIENT_ID"] = "wallet-demo"
os.environ["CERTIFY_BASE_URL"] = f"http://127.0.0.1:{PORT}/v1/certify"
os.environ["CERTIFY_DID_URL"] = f"http://127.0.0.1:{PORT}/.well-known/did.json"
os.environ["NO_PROXY"] = "127.0.0.1"

# After Certify's settings: the Portal's modules read them when first imported.
from portal import ledger_test_db as pg  # noqa: E402

os.environ.update(pg.reader_settings())

from fastapi.testclient import TestClient  # noqa: E402

from portal import db  # noqa: E402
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
NARA = {"tokenSub": "st900001", "registrationNo": "st900001"}
SOMCHAI = {"tokenSub": "st900002", "registrationNo": "st900002"}


def _encoded_list(revoked: set[int], size_bytes: int = 2048) -> str:
    bits = bytearray(size_bytes)
    for i in revoked:
        bits[i // 8] |= 1 << (7 - i % 8)
    return "u" + base64.urlsafe_b64encode(gzip.compress(bytes(bits))).decode().rstrip("=")


class FakeCertifyHandler(BaseHTTPRequestHandler):
    status_list_fetches: list[str] = []
    status_calls: list[dict] = []
    metadata_down = False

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
            return self._send(503) if FakeCertifyHandler.metadata_down else self._send(200, METADATA)
        prefix = "/v1/certify/credentials/status-list/"
        if self.path.startswith(prefix) and self.path[len(prefix):] == LIST:
            FakeCertifyHandler.status_list_fetches.append(LIST)
            return self._send(200, {"credentialSubject": {"encodedList": _encoded_list(REVOKED_INDEXES)}})
        self._send(404)

    def do_POST(self) -> None:  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/v1/certify/credentials/status":
            FakeCertifyHandler.status_calls.append(body)
            return self._send(200, {"credentialId": body["credentialId"]})
        if self.path == "/v1/certify/ledger-search":  # the student side still asks the API: it finds nothing here
            return self._send(204)
        self._send(404)


SERVER = ThreadingHTTPServer(("127.0.0.1", PORT), FakeCertifyHandler)
threading.Thread(target=SERVER.serve_forever, daemon=True).start()
pg.load()


def sql_text(value: str | None) -> str:
    return "NULL" if value is None else "'" + value.replace("'", "''") + "'"


def values(cid: str | None, ctype: str, issued: str, attrs: dict, index: int | None,
           issuer: str = "did:key:z6MkIssuer") -> str:
    """One ledger row as Certify 0.14 writes it, as an SQL VALUES tuple. A cid of None: no credential ID."""
    status = [] if index is None else [{"cr_dtimes": 1796198638718, "status_purpose": "revocation",
                                        "status_list_index": index, "status_list_credential_id": LIST}]
    credential_id = None if cid is None else "https://ait.example/credential/" + cid
    return (f"({sql_text(credential_id)}, {sql_text(issuer)}, {sql_text(issued)}, "
            f"{sql_text(ctype)}, {sql_text(json.dumps(attrs))}, {sql_text(json.dumps(status))})")


def ledger(*rows: str) -> None:
    """The ledger holds exactly these rows (values()), in this insert order."""
    sql = "TRUNCATE certify.ledger RESTART IDENTITY;"
    if rows:
        sql += ("INSERT INTO certify.ledger (credential_id, issuer_id, issuance_date, credential_type, "
                "indexed_attributes, credential_status_details) VALUES " + ", ".join(rows) + ";")
    pg.superuser_sql(sql)


def many(count: int, ctype: str = TRANSCRIPT, start_second: int = 0, prefix: str = "n",
         attrs: dict | None = None) -> list[str]:
    """count rows, one second apart, oldest first: ids n000, n001, ..., status index i."""
    return [values(f"{prefix}{i:03d}", ctype,
                   f"2026-12-01 00:{(start_second + i) // 60:02d}:{(start_second + i) % 60:02d}", attrs or NARA, i)
            for i in range(count)]


def add_late_row(attrs: dict) -> None:
    """One more row, issued after every row values() and many() write."""
    pg.superuser_sql("INSERT INTO certify.ledger (credential_id, issuer_id, issuance_date, credential_type, "
                     "indexed_attributes) VALUES ('https://ait.example/credential/late', 'x', '2026-12-09', "
                     f"'{TRANSCRIPT}', {sql_text(json.dumps(attrs))})")


def registrar() -> TestClient:
    """A client signed in as a registrar, with a fresh request queue and the fake Certify's calls forgotten."""
    db.reset_db()
    FakeCertifyHandler.status_list_fetches.clear()
    FakeCertifyHandler.status_calls.clear()
    c = TestClient(app)
    c.post("/registrar/login", data={"persona_id": "registrar-001"})
    return c


def ids(html: str) -> list[str]:
    """The credential IDs shown, in page order, without Certify's URL prefix."""
    return re.findall(r'<code class="credential-id">https://ait\.example/credential/([^<]*)</code>', html)


def link(html: str, page: str, name: str) -> dict[str, str] | None:
    """The query of the page's Older or Newer link, or None when it has none."""
    found = re.search(rf'<a href="{page}\?([^"]*)">{name}</a>', html)
    return dict(parse_qsl(found.group(1).replace("&amp;", "&"))) if found else None


@contextmanager
def database_down() -> Iterator[None]:
    """The database refuses the Portal's role while inside."""
    pg.superuser_sql("ALTER ROLE certify_reader NOLOGIN")
    try:
        yield
    finally:
        pg.superuser_sql("ALTER ROLE certify_reader LOGIN")
