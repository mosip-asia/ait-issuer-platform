"""scripts/smoke-test-certify.sh fails on an issuer that can't issue a verifiable credential.

Host only, no stack: a small HTTP server answers as Certify does. The smoke test used to pass with no signing key, and
only mentioned a CERTIFY_DID that isn't the signing key's ID; verifiers reject everything such an issuer signs.
Needs bash, curl and jq, as the script does. Run: python3 tests/test_smoke_certify.py
"""

from __future__ import annotations

import http.server
import json
import subprocess
import threading
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
KEY = "z6MkhaXgBZDvotDkL5257faiztiGiC2QtKLGpbnnEGta2doK"


def _smoke(did: str, keys: list[str], jwks: int = 1) -> tuple[int, str]:
    """The script's exit code and output against a Certify whose did.json has this id and these signing keys."""
    pages = {
        "/.well-known/did.json": {"id": did, "verificationMethod": [{"publicKeyMultibase": k} for k in keys]},
        "/v1/certify/.well-known/jwks.json": {"keys": [{"kid": f"k{n}", "kty": "OKP"} for n in range(jwks)]},
        "/.well-known/openid-credential-issuer": {"credential_issuer": "http://issuer.test",
                                                  "credential_configurations_supported": {}},
        "/v1/certify/actuator/health": {"status": "UP"},
        "/v1/certify/credentials/status-list/1": {},
    }

    class Certify(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            page = pages.get(self.path)
            self.send_response(404 if page is None else 200)
            self.end_headers()
            self.wfile.write(json.dumps(page or {}).encode())

        def log_message(self, *_: object) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Certify)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        run = subprocess.run(["bash", "scripts/smoke-test-certify.sh", f"http://127.0.0.1:{server.server_port}"],
                             cwd=REPO_ROOT, capture_output=True, text=True, timeout=60)
    finally:
        server.shutdown()
        server.server_close()
    return run.returncode, run.stdout + run.stderr


def test_an_issuer_whose_did_is_its_signing_keys_id_passes() -> None:
    code, out = _smoke(f"did:key:{KEY}", [KEY])
    assert code == 0, out


def test_no_signing_key_fails() -> None:
    code, out = _smoke(f"did:key:{KEY}", [])
    assert code == 1 and "No signing key listed" in out, (code, out)


def test_a_did_that_is_not_the_signing_keys_id_fails_naming_the_right_one() -> None:
    for did in ("did:key:z6MkpPLACEHOLDERreplaceMeViaBootstrapDidRefreshScript1",
                "did:key:z6Mkr1MxLLVgArFGTqRoh3ipxAZ5NKQgUkskJaHUHmygXz2r"):
        code, out = _smoke(did, [KEY])
        assert code == 1 and f"did:key:{KEY}" in out and "verifiers reject" in out, (did, code, out)


def test_an_empty_key_set_fails() -> None:
    code, out = _smoke(f"did:key:{KEY}", [KEY], jwks=0)
    assert code == 1 and "lists no key" in out, (code, out)


if __name__ == "__main__":
    tests = [v for k, v in list(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print(f"PASS {t.__name__}")
    print(f"{len(tests)} tests passed")
