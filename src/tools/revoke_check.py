"""Search, revoke and restore a transcript's hard copy through the Admin Portal, as the Verifier sees it. Local only;
made-up data only.

Run it through scripts/revoke-check.sh, after scripts/mimoto-up.sh, with the Portal up. It:

1. prints a made-up student's transcript through the Wallet's Mimoto, as the print check does (src/tools/print_check.py
   signs in and downloads), and reads the credential from the hard copy's QR code, as a Verifier scanning the paper
   does. The Verifier must report it valid;
2. signs in to the Portal as the registrar persona and searches by tokenSub, the student's sign-in subject: the
   credential's row must be on the page;
3. sends the row's Revoke form, as the browser does after the confirm: the Verifier must report the hard copy's
   credential revoked within 70 seconds, since Certify publishes revocations from a job that runs every minute;
4. sends the row's Restore form: the Verifier must report it valid again within 90 seconds, the same minute with more
   room, so a slow job run doesn't fail the check.

A failure names its step: setup (the local stack isn't ready to try), print, QR, verify, search, revoke or restore.
The QR is read with zxing-cpp, which scripts/revoke-check.sh installs for the run; the ait-vc image doesn't carry it.
"""

from __future__ import annotations

import argparse
import html
import io
import json
import re
import struct
import sys
import time
import zlib
from pathlib import Path

from print_check import StepFailed, context, download, sign_in

import httpx  # after print_check, which names the fix when the ait-vc image lacks it

PORTAL = "http://portal.localhost"
VERIFIER = "http://verifier.localhost/v1/verify/v2/vc-verification"
REGISTRAR = "registrar-001"  # the Portal's registrar persona (src/portal/fixtures.py)
SEARCH_FIELD = "tokenSub"
# The staff search looks in one configuration at a time: the transcript's, the one the check prints. Its type string, as
# the Portal names a configuration (its credential_definition types, sorted and comma-joined).
SEARCH_CONFIGURATION = "AitTranscriptCredential,VerifiableCredential"
LIMIT = 70  # seconds from the Portal's answer to the Verifier's: the spec's bound for Certify's minute job
RESTORE_LIMIT = 90  # the same for a restore, with more room: a slow job run shouldn't fail the check
POLL = 5  # seconds between the Verifier's answers while waiting; each one fetches w3id.org's contexts
TIMEOUT = 60

_B45 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:"


def b45decode(text: str) -> bytes:
    """Base45 (RFC 9285): each 3 characters are 2 bytes, a last 2 are 1 byte."""
    try:
        values = [_B45.index(c) for c in text]
    except ValueError as e:
        raise ValueError(f"not Base45: {e}") from None
    out = bytearray()
    for i in range(0, len(values), 3):
        chunk = values[i:i + 3]
        if len(chunk) == 1:
            raise ValueError("not Base45: a lone last character")
        n = sum(v * 45 ** k for k, v in enumerate(chunk))
        out += n.to_bytes(2 if len(chunk) == 3 else 1, "big")
    return bytes(out)


def cbor_decode(data: bytes):
    """One CBOR item (RFC 8949): what PixelPass encodes a JSON credential as. Tags are dropped; no indefinite lengths."""
    def item(i: int):
        if i >= len(data):
            raise ValueError("CBOR ends early")
        major, info = data[i] >> 5, data[i] & 31
        i += 1
        if major == 7:
            if info in (20, 21, 22):
                return {20: False, 21: True, 22: None}[info], i
            sizes = {25: (2, ">e"), 26: (4, ">f"), 27: (8, ">d")}
            if info not in sizes:
                raise ValueError(f"CBOR simple value {info}")
            size, fmt = sizes[info]
            return struct.unpack(fmt, data[i:i + size])[0], i + size
        if info < 24:
            n = info
        elif info < 28:
            size = 1 << (info - 24)
            n, i = int.from_bytes(data[i:i + size], "big"), i + size
        else:
            raise ValueError(f"CBOR length {info}")
        if major == 0:
            return n, i
        if major == 1:
            return -1 - n, i
        if major in (2, 3):
            raw = data[i:i + n]
            return (raw if major == 2 else raw.decode()), i + n
        if major == 6:
            return item(i)
        values = []
        for _ in range(n if major == 4 else 2 * n):
            value, i = item(i)
            values.append(value)
        return (values if major == 4 else dict(zip(values[::2], values[1::2]))), i

    value, end = item(0)
    if end != len(data):
        raise ValueError("bytes after the CBOR item")
    return value


def credential_from_qr(text: str) -> dict:
    """The credential a printed QR carries: PixelPass, Base45 of the zlib-compressed credential, as JSON or CBOR."""
    try:
        raw = zlib.decompress(b45decode(text))
        credential = json.loads(raw) if raw[:1] in (b"{", b"[") else cbor_decode(raw)
    except (ValueError, zlib.error, struct.error, UnicodeDecodeError) as e:
        raise StepFailed("QR", f"the QR doesn't carry a PixelPass credential ({e}): {text[:40]!r}") from e
    if not isinstance(credential, dict):
        raise StepFailed("QR", f"the QR's PixelPass content is a {type(credential).__name__}, not a credential")
    return credential


def qr_text(pdf: bytes) -> str:
    """The one QR code on the hard copy's pages, as text."""
    try:
        import pypdfium2
        import zxingcpp
    except ImportError as e:
        raise StepFailed("setup", f"{e.name} isn't installed: run the check through scripts/revoke-check.sh") from e
    found = []
    for page in pypdfium2.PdfDocument(io.BytesIO(pdf)):
        image = page.render(scale=4).to_pil()
        found += [b.text for b in zxingcpp.read_barcodes(image) if b.format == zxingcpp.BarcodeFormat.QRCode]
    if len(found) != 1:
        raise StepFailed("QR", f"the hard copy has {len(found)} QR codes, not 1")
    return found[0]


def status_form(page: str, credential_id: str) -> dict | None:
    """The fields the Portal's Revoke or Restore form sends for one credential's row, or None when it isn't shown."""
    for row in page.split("<tr>")[1:]:
        shown = re.search(r'<code class="credential-id">([^<]*)</code>', row)
        if not shown or html.unescape(shown.group(1)) != credential_id:
            continue
        fields = {k: html.unescape(v) for k, v in re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)"', row)}
        action = re.search(r'<button type="submit" name="action" value="(\w+)"', row)
        return {**fields, "action": action.group(1)} if action else fields
    return None


def revocation(answer: dict) -> str:
    """valid or revoked, from the Verifier's answer with status checks on; else what it answered."""
    checks = [c for c in answer.get("statusCheck") or [] if c.get("purpose") == "revocation"]
    if len(checks) == 1 and checks[0].get("error") is None and isinstance(checks[0].get("valid"), bool):
        return "valid" if checks[0]["valid"] else "revoked"
    return f"neither: {json.dumps(answer)[:400]}"


def verify(credential: dict) -> str:
    try:
        resp = httpx.post(VERIFIER, json={"verifiableCredential": json.dumps(credential), "skipStatusChecks": False},
                          timeout=TIMEOUT)
        answer = resp.json()
    except (httpx.HTTPError, ValueError) as e:
        raise StepFailed("verify", f"the Verifier didn't answer: {e!r}") from e
    if resp.status_code != 200 or not answer.get("allChecksSuccessful") and revocation(answer) != "revoked":
        raise StepFailed("verify", f"the Verifier answered {resp.status_code}: {json.dumps(answer)[:400]}")
    return revocation(answer)


def wait_for(credential: dict, want: str, step: str, limit: int) -> int:
    """Seconds until the Verifier reports `want`, at most `limit`. A failed answer meanwhile is asked again: the Verifier
    fetches JSON-LD contexts from w3id.org at every call, and a slow fetch fails one answer, not the wait."""
    start = time.monotonic()
    while True:
        try:
            got = verify(credential)
        except StepFailed as e:
            got = f"no answer ({e.detail})"
        waited = round(time.monotonic() - start)
        if got == want:
            return waited
        if waited >= limit:
            raise StepFailed(step, f"the Verifier still reports {got} after {waited}s, not {want} within {limit}s")
        time.sleep(POLL)


class Portal:
    def __init__(self) -> None:
        self.client = httpx.Client(base_url=PORTAL, timeout=TIMEOUT)

    def _call(self, step: str, method: str, url: str, **kw) -> httpx.Response:
        try:
            return self.client.request(method, url, **kw)
        except httpx.HTTPError as e:
            raise StepFailed(step, f"the Portal didn't answer {method} {url}: {e!r}") from e

    def sign_in(self) -> None:
        resp = self._call("search", "POST", "/registrar/login", data={"persona_id": REGISTRAR})
        if resp.status_code != 303:
            raise StepFailed("search", f"signing in as {REGISTRAR} at {PORTAL} answered {resp.status_code}: "
                                       f"{resp.text[:200].strip()}. Is the Portal up? "
                                       "docker compose --profile portal-gateway up -d demo-app")

    def find(self, student: str, credential_id: str) -> dict:
        search = {"configuration": SEARCH_CONFIGURATION, "field": SEARCH_FIELD, "value": student}
        resp = self._call("search", "GET", "/registrar", params=search)
        form = status_form(resp.text, credential_id) if resp.status_code == 200 else None
        if not form:
            error = re.search(r'<p class="error">([^<]*)', resp.text)
            raise StepFailed("search", f"{SEARCH_FIELD}={student} doesn't show {credential_id} with a form (HTTP "
                                       f"{resp.status_code}{': ' + html.unescape(error.group(1)) if error else ''})")
        return form

    def send(self, step: str, student: str, credential_id: str, action: str) -> None:
        form = self.find(student, credential_id)
        if form.get("action") != action:
            raise StepFailed(step, f"the row offers {form.get('action')}, not {action}")
        resp = self._call(step, "POST", "/registrar/credentials/status", data=form)
        location = resp.headers.get("location", "")
        if resp.status_code != 303 or "notice=" not in location:
            raise StepFailed(step, f"the Portal answered {resp.status_code} {location or resp.text[:300]}")


def run(installation: Path, out: Path, student: str | None) -> None:
    ctx = context(installation, student)
    try:
        code, verifier = sign_in(ctx["auth_server"], ctx["client_id"], ctx["redirect_uri"], ctx["scope"],
                                 ctx["student"], ctx["password"])
        pdf = download(ctx["issuer_id"], ctx["credential"], ctx["redirect_uri"], code, verifier)
    except StepFailed as e:
        raise StepFailed("print", str(e)) if e.step != "setup" else e
    (out / "hard-copy.pdf").write_bytes(pdf)
    print(f"PASS print: {ctx['student']}'s transcript printed through Mimoto, saved hard-copy.pdf")
    credential = credential_from_qr(qr_text(pdf))
    cid = credential.get("id", "")
    print(f"PASS QR: the hard copy's QR carries credential {cid}")
    wait_for(credential, "valid", "verify", LIMIT)
    print("PASS verify: the Verifier reports it valid")

    portal = Portal()
    portal.sign_in()
    portal.find(ctx["student"], cid)
    print(f"PASS search: {SEARCH_FIELD}={ctx['student']} shows it, with a Revoke form")

    portal.send("revoke", ctx["student"], cid, "revoke")
    print(f"PASS revoke: the Portal took the revoke; time to revoked: {wait_for(credential, 'revoked', 'revoke', LIMIT)}s "
          f"(at most {LIMIT}s)")
    portal.send("restore", ctx["student"], cid, "restore")
    print(f"PASS restore: the Portal took the restore; time to valid: "
          f"{wait_for(credential, 'valid', 'restore', RESTORE_LIMIT)}s (at most {RESTORE_LIMIT}s)")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--installation", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--student")
    args = parser.parse_args()
    try:
        run(args.installation, args.out, args.student)
    except StepFailed as e:
        print(f"FAIL {e}")
        return 1
    print("revoke check: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
