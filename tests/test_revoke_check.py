"""The revoke check reads the hard copy's QR, the Portal's page and the Verifier's answer the way they are.

Host only, no stack: src/tools/revoke_check.py imports print_check, which needs httpx and pypdf at import, so where
either is missing the test imports it with a stand-in and takes the stand-in out of sys.modules again. The real page,
QR and Verifier are checked by scripts/revoke-check.sh on the local stack.
Run: python3 tests/test_revoke_check.py
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import types
import zlib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src" / "tools"))


def _import_revoke_check():
    """revoke_check, with a stand-in only for a dependency that isn't installed; no stand-in stays in sys.modules."""
    stubs = []
    for name, attr in (("httpx", None), ("pypdf", "PdfReader")):
        try:
            __import__(name)
        except ImportError:
            stub = types.ModuleType(name)
            if attr:
                setattr(stub, attr, object)
            sys.modules[name] = stub
            stubs.append(name)
    try:
        import revoke_check
    finally:
        for name in stubs:
            sys.modules.pop(name, None)
    return revoke_check


_rc = _import_revoke_check()

_B45 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:"


def _b45encode(data: bytes) -> str:
    """RFC 9285's encoding, written here from the RFC, so the check's decoder is tested against another hand."""
    out = []
    for i in range(0, len(data), 2):
        chunk = data[i:i + 2]
        n = int.from_bytes(chunk, "big")
        digits = 3 if len(chunk) == 2 else 2
        for _ in range(digits):
            n, r = divmod(n, 45)
            out.append(_B45[r])
    return "".join(out)


def test_the_hard_copys_qr_text_decodes_to_the_credential_it_carries() -> None:
    # RFC 9285's own examples.
    assert _rc.b45decode("BB8") == b"AB"
    assert _rc.b45decode("%69 VD92EX0") == b"Hello!!"
    assert _rc.b45decode("UJCLQE7W581") == b"base-45"
    # PixelPass, as the printed QR carries it: Base45 of the zlib-compressed credential JSON.
    credential = {"id": "https://ait.example/credential/made-up", "credentialSubject": {"fullName": "ทดสอบ Made Up"}}
    text = _b45encode(zlib.compress(json.dumps(credential, ensure_ascii=False).encode()))
    assert _rc.credential_from_qr(text) == credential


def test_a_qr_that_carries_the_credential_as_cbor_decodes_too() -> None:
    # Mimoto's PixelPass encodes the credential as CBOR (seen on the local stack, 2026-12-03). RFC 8949's Appendix A:
    for hex_item, value in (("a26161016162820203", {"a": 1, "b": [2, 3]}), ("3903e7", -1000), ("f93c00", 1.0),
                            ("fb3ff199999999999a", 1.1), ("f5", True), ("f6", None), ("6449455446", "IETF"),
                            ("1b000000e8d4a51000", 1000000000000),
                            ("c074323031332d30332d32315432303a30343a30305a", "2013-03-21T20:04:00Z")):
        assert _rc.cbor_decode(bytes.fromhex(hex_item)) == value, hex_item
    # {"id": "made", "ok": true}, encoded by hand.
    text = _b45encode(zlib.compress(bytes.fromhex("a2626964646d616465626f6bf5")))
    assert _rc.credential_from_qr(text) == {"id": "made", "ok": True}


def test_a_qr_that_carries_no_credential_fails_naming_the_qr_step() -> None:
    for text in ("https://example.org/not-a-credential", _b45encode(b"not zlib"),
                 _b45encode(zlib.compress(b"[1, 2]")), _b45encode(zlib.compress(bytes.fromhex("a26161")))):
        try:
            _rc.credential_from_qr(text)
        except _rc.StepFailed as e:
            assert e.step == "QR", (text, e)
        else:
            raise AssertionError(f"{text!r} read as a credential")


# Two rows of the Portal's results table, in the markup src/portal/templates/registrar_home.html renders: an active one
# and a revoked one. Jinja escapes the values; a browser sends them unescaped.
_PAGE = """
<h3 class="configuration">AIT Transcript</h3>
<table class="sortable"><tbody>
      <tr>
        <td><code class="credential-id">https://ait.example/credential/aaaa1111</code></td>
        <td data-sort="1">2026-12-03 14:43 +07</td>
        <td><span class="badge badge-approved"> Active</span></td>
        <td class="actions">
          <form method="post" action="/registrar/credentials/status"
                onsubmit="return confirm('Revoke this credential? Verifiers will reject it from the next minute mark.')">
            <input type="hidden" name="credential_id" value="https://ait.example/credential/aaaa1111">
            <input type="hidden" name="status_list" value="5c1d0e7a">
            <input type="hidden" name="status_index" value="87505">
            <input type="hidden" name="status_purpose" value="revocation">
            <input type="hidden" name="field" value="tokenSub">
            <input type="hidden" name="value" value="st120001 &amp; co">
            <button type="submit" name="action" value="revoke" class="btn btn-small btn-danger">Revoke</button>
          </form>
        </td>
      </tr>
      <tr>
        <td><code class="credential-id">https://ait.example/credential/bbbb2222</code></td>
        <td data-sort="2">2026-12-03 14:44 +07</td>
        <td><span class="badge badge-rejected"> Revoked</span></td>
        <td class="actions">
          <form method="post" action="/registrar/credentials/status"
                onsubmit="return confirm('Restore this credential? Verifiers will accept it from the next minute mark.')">
            <input type="hidden" name="credential_id" value="https://ait.example/credential/bbbb2222">
            <input type="hidden" name="status_list" value="5c1d0e7a">
            <input type="hidden" name="status_index" value="2631">
            <input type="hidden" name="status_purpose" value="revocation">
            <input type="hidden" name="field" value="tokenSub">
            <input type="hidden" name="value" value="st120001 &amp; co">
            <button type="submit" name="action" value="restore" class="btn btn-small">Restore</button>
          </form>
        </td>
      </tr>
</tbody></table>
"""


def test_a_credentials_row_gives_the_form_a_browser_would_send() -> None:
    assert _rc.status_form(_PAGE, "https://ait.example/credential/bbbb2222") == {
        "credential_id": "https://ait.example/credential/bbbb2222", "status_list": "5c1d0e7a",
        "status_index": "2631", "status_purpose": "revocation", "field": "tokenSub", "value": "st120001 & co",
        "action": "restore",
    }
    assert _rc.status_form(_PAGE, "https://ait.example/credential/aaaa1111")["action"] == "revoke"


def test_a_credential_not_on_the_page_has_no_form() -> None:
    assert _rc.status_form(_PAGE, "https://ait.example/credential/aaaa") is None  # a prefix of a shown ID
    assert _rc.status_form("<p>Found nothing</p>", "https://ait.example/credential/aaaa1111") is None


def test_the_verifiers_answer_reads_valid_revoked_or_what_it_said() -> None:
    # verify-service 0.17's answer with status checks on, word for word from the local stack (2026-12-03).
    valid = {"allChecksSuccessful": True, "schemaAndSignatureCheck": {"valid": True, "error": None},
             "expiryCheck": {"valid": True}, "statusCheck": [{"purpose": "revocation", "valid": True, "error": None}],
             "claims": {}}
    assert _rc.revocation(valid) == "valid"
    revoked = {**valid, "allChecksSuccessful": False,
               "statusCheck": [{"purpose": "revocation", "valid": False, "error": None}]}
    assert _rc.revocation(revoked) == "revoked"
    for unread in ({**valid, "statusCheck": []}, {**valid, "statusCheck": [{"purpose": "revocation", "valid": None,
                                                                             "error": {"errorCode": "x"}}]}):
        assert _rc.revocation(unread).startswith("neither: "), unread


def test_a_dot_env_without_installation_or_compose_file_fails_early_naming_the_key() -> None:
    bash = shutil.which("bash")
    assert bash, "bash is needed"
    for env, key in (("IMAGE_TAG=v1\n", "INSTALLATION"), ("INSTALLATION=ait\n", "COMPOSE_FILE")):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "scripts").mkdir()
            shutil.copy(REPO_ROOT / "scripts" / "revoke-check.sh", Path(tmp) / "scripts")
            (Path(tmp) / ".env").write_text(env, encoding="utf-8")
            run = subprocess.run([bash, "scripts/revoke-check.sh"], cwd=tmp, capture_output=True, text=True)
        out = run.stdout + run.stderr
        assert run.returncode == 1 and "FAIL setup" in out and f"{key} is not set in .env" in out, (key, run.returncode, out)


if __name__ == "__main__":
    tests = [v for k, v in list(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print(f"PASS {t.__name__}")
    print(f"{len(tests)} tests passed")
