"""The print check's scripts must fail early and name the key, and its Python must import with or without httpx.

Host only, no stack: src/tools/print_check.py needs httpx and pypdf at import, so where either is missing the test
imports it with a stand-in and takes the stand-in out of sys.modules again.
Run: python3 tests/test_print_check.py
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src" / "tools"))


def _import_print_check():
    """print_check, with a stand-in only for a dependency that isn't installed; no stand-in stays in sys.modules."""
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
        import print_check
    finally:
        for name in stubs:
            sys.modules.pop(name, None)
    return print_check


_pc = _import_print_check()
import version_folder as _vf  # noqa: E402


# What Mimoto answered when a print failed on the running stack (error code, message), word for word up to where a long
# message goes on. Mimoto cuts an exception's message at " --> " into code and message, so a message that holds one
# has no code of its own.
PDF = "RESIDENT-APP-028"
HTML_MANIFEST = ("Unexpected character ('<' (code 60)): expected a valid value (JSON String, Number, Array, Object or "
                 "token 'null', 'true' or 'false')\n at [Source: (String)\"<html><")
NO_MANIFEST_OR_TEMPLATE = {
    "no version folder": (PDF, 'argument "content" is null'),
    "no template": (PDF, 'Cannot invoke "String.length()" because "<parameter1>" is null'),
    "no background key": (PDF, 'Cannot invoke "com.fasterxml.jackson.databind.JsonNode.isNull()" because "background" '
                               'is null'),
    "no template key": (PDF, 'Cannot invoke "com.fasterxml.jackson.databind.JsonNode.asText()" because the return '
                             'value of "com.fasterxml.jackson.databind.JsonNode.get(String)" is null'),
    "a web page as the manifest": (PDF, HTML_MANIFEST + 'body>hello</body></html>"; line: 1, column: 2]'),
    "a web page holding a comment": (HTML_MANIFEST + "!-- c", '<body>hello</body></html>"; line: 1, column: 2]'),
    "the VDR is down": ("RESIDENT-APP-026", "Api not accessible failure"),
}
TEMPLATE_NOT_RENDERED = {
    "undefined variable": (PDF, "Variable $nope has not been set at Credential Template[line 1, column 4]"),
    "missing claim": (PDF, "Reference $credentialSubject.nmae evaluated to null when attempting to render at "
                           "Credential Template[line 1, column 4]"),
    "no Background, drawn anyway": (PDF, "Reference $backgroundImage evaluated to null when attempting to render at "
                                         "Credential Template[line 1, column 23]"),
    "reflection": (PDF, "Object 'java.lang.Class' does not contain method forName(java.lang.String) at Credential "
                        "Template[line 1, column 34]"),
    "unparsable": (PDF, 'Encountered "<EOF>" at Credential Template[line 1, column 15]\nWas expecting one of:'),
    "unparsable, a comment refused": ('Encountered "\\"<!-- a', 'b\\"" at Credential Template[line 1, column 19]\n'
                                                                "Was expecting one of:"),
    "missing claim, an arrow in its name": ('Reference $rowProperties.get("a', 'b") evaluated to null when attempting '
                                            "to render at Credential Template[line 1, column 4]"),
}


def test_the_step_a_mimoto_error_code_names() -> None:
    assert _pc.failed_step("invalid_request", "") == "token exchange"
    assert _pc.failed_step("resource_not_found", "") == "issuance"
    assert _pc.failed_step("signature_verification_failed", "") == "signature check"
    assert _pc.failed_step("anything-else", "") == "issuance"


def test_no_manifest_or_template_is_told_from_a_template_that_could_not_be_rendered() -> None:
    for case, (code, message) in NO_MANIFEST_OR_TEMPLATE.items():
        assert _pc.failed_step(code, message) == "template fetch", (case, _pc.failed_step(code, message))
    for case, (code, message) in TEMPLATE_NOT_RENDERED.items():
        assert _pc.failed_step(code, message) == "PDF content", (case, _pc.failed_step(code, message))


class _Reply:
    def __init__(self, status_code: int):
        self.status_code = status_code


def _run_fails(statuses: dict[str, int]) -> Exception:
    """What a run ends with when the VDR and Mimoto answer these statuses by the address's end, and 404 for the rest."""
    original = (_pc.context, _pc._get)
    _pc.context = lambda installation, student: {"credential": "made-up-id"}
    _pc._get = lambda url, **kw: _Reply(next((s for end, s in statuses.items() if url.endswith(end)), 404))
    try:
        with tempfile.TemporaryDirectory() as tmp:
            try:
                _pc.run(Path(tmp), Path(tmp), Path(tmp), Path(tmp), Path(tmp), None, "x")
            except Exception as e:  # noqa: BLE001 - a traceback is what this must not be
                return e
    finally:
        _pc.context, _pc._get = original
    raise AssertionError("the run should have failed")


def test_a_version_folder_the_vdr_does_not_serve_is_a_template_fetch_failure_not_a_traceback() -> None:
    failed = _run_fails({name: 200 for name in _pc.MIMOTO_FILES})
    assert isinstance(failed, _pc.StepFailed) and failed.step == "template fetch", repr(failed)
    assert "404 for /templates/made-up-id/v1/manifest.json" in str(failed), failed


class _Killed(BaseException):
    """Stands for SIGKILL: no `except Exception` on the way sees it."""


_kill_at: list[int] = []  # file operations left before the kill; empty: not killing


def _count_down(event: str, args: tuple) -> None:
    if _kill_at and event.startswith(("open", "os.", "shutil.", "_winapi.CopyFile")):
        _kill_at[0] -= 1
        if _kill_at[0] < 0:
            _kill_at.clear()
            raise _Killed


def _run_to_the_kill(v, after: int) -> bool:
    """What a print check does to the folder, killed before its file operation number `after`; whether it was."""
    _kill_at[:] = [after]
    try:
        v.keep()
        (v.path / "print-check.html").write_bytes(b"the test template")
        (v.path / "manifest.json").write_bytes(b"{}")
        shutil.rmtree(v.path)
        v.put_back()
    except _Killed:
        return True
    finally:
        _kill_at.clear()
    return False


def _all_files(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def _recover_to_the_kill(v, saved_in: Path, after: int) -> bool:
    """The next run's first step, killed before its file operation number `after`; whether it was."""
    _kill_at[:] = [after]
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            v.recover(saved_in)
    except _Killed:
        return True
    finally:
        _kill_at.clear()
    return False


def test_a_run_and_its_recoverys_kills_at_any_file_operation_leave_the_folder_as_it_was_and_save_what_was_found() -> None:
    """A run is killed at its operation `after`; the user then changes the folder; the next run's recovery is killed at
    its operation `then`; the one after that recovers for good."""
    sys.addaudithook(_count_down)
    # A version folder with a Background, a file the manifest doesn't name and an empty folder: small, as every pair of
    # kills is a run of its own.
    placed = {"manifest.json": b'{"components": {"template": "template.html", "background": "background.png"}}',
              "template.html": "<p>ภาษาไทย</p>".encode(), "background.png": bytes(range(256)),
              "notes/left here.txt": b"not in the manifest"}
    killed, after, deaths = True, 0, 0
    while killed:
        again, then = True, 0
        while again:
            with tempfile.TemporaryDirectory() as tmp:
                templates, kept_in, saved_in = Path(tmp) / "templates", Path(tmp) / "kept", Path(tmp) / "saved"
                folder = templates / "made-up-id" / "v1"
                (folder / "empty").mkdir(parents=True)
                (folder / "notes").mkdir()
                kept_in.mkdir()
                (saved_in / "made-up-id-1").mkdir(parents=True)
                (saved_in / "made-up-id-1" / "earlier.txt").write_bytes(b"saved by an earlier recovery")
                for name, content in placed.items():
                    (folder / name).write_bytes(content)

                def at(v=_vf.VersionFolder):  # a new one each time: nothing is remembered across a kill
                    return v(templates, "made-up-id", kept_in)

                killed = _run_to_the_kill(at(), after)
                if folder.exists():  # the user's own change
                    (folder / "mine.txt").write_bytes(b"placed by hand")
                    (folder / "template.html").write_bytes(b"edited by hand")
                kept = (kept_in / "made-up-id").exists()  # the state in which the next run has something to put back
                found = _all_files(folder) if folder.exists() else None
                again = _recover_to_the_kill(at(), saved_in, then)
                with contextlib.redirect_stdout(io.StringIO()):
                    at().recover(saved_in)  # the run after: nothing is left to kill

                where = (after, then)
                assert _all_files(folder) == (placed if kept else found), (*where, sorted(_all_files(folder)))
                assert (folder / "empty").is_dir(), where
                assert list(kept_in.iterdir()) == [], where
                assert (saved_in / "made-up-id-1" / "earlier.txt").read_bytes() == b"saved by an earlier recovery", where
                saved = [_all_files(p) for p in saved_in.iterdir() if p.name != "made-up-id-1"]
                if kept and found is not None:
                    assert found in saved, (*where, [sorted(s) for s in saved])  # what was found is kept, whole
                if not kept:
                    assert saved == [], where  # nothing was put back, so nothing was moved
                if not again:  # an unkilled recovery saves only what it found
                    assert saved == ([found] if kept and found is not None else []), (*where, saved)
                deaths += again
                again = again and kept  # nothing to put back: the recovery has no operation worth a kill
            then += 1
        after += 1
    assert after > 30 and deaths > 300, (after, deaths)  # it was killed at each of them


COURSES = [
    {"term": "T1", "credits": "6", "gpa": "3.5", "cumGpa": "3.5",
     "courses": [{"no": "A1", "title": "Algebra", "lab": "0", "lec": "45", "credits": "3", "grade": "A"},
                 {"no": "A2", "title": "Biology", "lab": "45", "lec": "30", "credits": "3", "grade": ""}]},
    {"term": "T2", "credits": "3", "gpa": "4.0", "cumGpa": "3.7",
     "courses": [{"no": "B1", "title": "Chemistry", "lab": "0", "lec": "45", "credits": "3", "grade": "B+"}]},
]
# What the PDF's page text holds for COURSES, written out: a row is its kind and fields between bars, then a semicolon,
# so a missing grade shows as "3 | ;" and a shifted field can't pass.
GRID = ("COURSE-GRID-START TERM | T1 | 6 | 3.5 | 3.5 ; COURSE | A1 | Algebra | 0 | 45 | 3 | A ; "
        "COURSE | A2 | Biology | 45 | 30 | 3 | ; TERM | T2 | 3 | 4.0 | 3.7 ; "
        "COURSE | B1 | Chemistry | 0 | 45 | 3 | B+ ; COURSE-GRID-END")


def _grid_failure(text: str, courses=COURSES, student: str = "") -> str:
    try:
        _pc.check_grid(text, courses, student)
    except _pc.StepFailed as e:
        assert e.step == "PDF content", e.step
        return str(e)
    raise AssertionError("the grid should have failed")


def test_the_grid_is_every_term_heading_and_course_row_in_order_with_an_empty_grade_cell() -> None:
    assert _pc.check_grid("Name " + GRID + " footer", COURSES, "") == "2 term headings and 3 course rows, in order"


def test_the_grid_fails_on_a_shifted_row_a_missing_row_or_missing_markers() -> None:
    shifted = GRID.replace("3 | ; TERM", "; TERM")  # the empty grade cell is gone
    assert "isn't the 2 term headings and 3 course rows" in _grid_failure(shifted)
    assert "isn't the" in _grid_failure(GRID.replace("COURSE | B1 | Chemistry | 0 | 45 | 3 | B+ ; ", ""))
    out_of_order = GRID.replace("COURSE | A1 | Algebra | 0 | 45 | 3 | A ; COURSE | A2 | Biology | 45 | 30 | 3 | ;",
                                "COURSE | A2 | Biology | 45 | 30 | 3 | ; COURSE | A1 | Algebra | 0 | 45 | 3 | A ;")
    assert out_of_order != GRID and "isn't the" in _grid_failure(out_of_order)
    assert "markers aren't in the page text" in _grid_failure("no grid here")


ST120001 = [
    {"term": "August Semester 2024", "credits": "9", "gpa": "3.67", "cumGpa": "3.67", "courses": [
        {"no": "CS601", "title": "Advanced Algorithms", "lab": "0", "lec": "45", "credits": "3", "grade": "A"},
        {"no": "CS602", "title": "Machine Learning", "lab": "45", "lec": "30", "credits": "3", "grade": "A-"},
        {"no": "CS603", "title": "Distributed Systems", "lab": "45", "lec": "30", "credits": "3", "grade": "B+"}]},
    {"term": "January Semester 2025", "credits": "9", "gpa": "3.89", "cumGpa": "3.78", "courses": [
        {"no": "CS604", "title": "Computer Vision", "lab": "45", "lec": "30", "credits": "3", "grade": "A"},
        {"no": "CS605", "title": "Cryptography and Network Security", "lab": "0", "lec": "45", "credits": "3",
         "grade": "A"},
        {"no": "CS606", "title": "Cloud Computing", "lab": "45", "lec": "30", "credits": "3", "grade": "A-"}]},
]
GRID_ST120001 = (
    "COURSE-GRID-START TERM | August Semester 2024 | 9 | 3.67 | 3.67 ; "
    "COURSE | CS601 | Advanced Algorithms | 0 | 45 | 3 | A ; COURSE | CS602 | Machine Learning | 45 | 30 | 3 | A- ; "
    "COURSE | CS603 | Distributed Systems | 45 | 30 | 3 | B+ ; "
    "TERM | January Semester 2025 | 9 | 3.89 | 3.78 ; COURSE | CS604 | Computer Vision | 45 | 30 | 3 | A ; "
    "COURSE | CS605 | Cryptography and Network Security | 0 | 45 | 3 | A ; "
    "COURSE | CS606 | Cloud Computing | 45 | 30 | 3 | A- ; COURSE-GRID-END")


def test_the_made_up_students_grid_is_pinned_to_the_committed_data_not_to_the_record() -> None:
    assert _pc.check_grid(GRID_ST120001, ST120001, "st120001") == "2 term headings and 6 course rows, in order"
    # A record and a page that agree with each other but not with the committed data must fail: a wrong title on
    # the first course, a wrong grade on the last.
    wrong_title = json.loads(json.dumps(ST120001))
    wrong_title[0]["courses"][0]["title"] = "Advanced Algorithm"
    assert "lacks" in _grid_failure(GRID_ST120001.replace("Advanced Algorithms", "Advanced Algorithm"), wrong_title,
                                    "st120001")
    wrong_grade = json.loads(json.dumps(ST120001))
    wrong_grade[1]["courses"][2]["grade"] = "A"
    assert "lacks" in _grid_failure(GRID_ST120001.replace("Cloud Computing | 45 | 30 | 3 | A-",
                                                           "Cloud Computing | 45 | 30 | 3 | A"), wrong_grade, "st120001")
    shorter = [ST120001[0], {**ST120001[1], "courses": ST120001[1]["courses"][:2]}]
    page = GRID_ST120001.replace("COURSE | CS606 | Cloud Computing | 45 | 30 | 3 | A- ; ", "")
    assert "not 2 and 6" in _grid_failure(page, shorter, "st120001")


def _pdf_with_rows(*rows: tuple[int, str]) -> bytes:
    """A one-page A4 PDF with each (y, text) drawn at x=30, for the grid's position check."""
    stream = "BT /F1 9 Tf " + " ".join(f"1 0 0 1 30 {y} Tm ({t}) Tj" for y, t in rows) + " ET"
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
               "/Resources << /Font << /F1 5 0 R >> >> >>",
               f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
               "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    body, offsets = "%PDF-1.4\n", []
    for n, obj in enumerate(objects, 1):
        offsets.append(len(body))
        body += f"{n} 0 obj\n{obj}\nendobj\n"
    xref = len(body)
    body += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offsets)
    return (body + f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF").encode()


def test_a_grid_row_drawn_below_the_page_edge_is_named() -> None:
    if importlib.util.find_spec("pypdf") is None:  # CI's host tests don't install it; the live print check covers this
        return
    on_page = _pdf_with_rows((700, "Name"), (500, "TERM | T1 | 6 | 3.5 | 3.5 ;"), (20, "COURSE | A1 | Algebra ;"))
    assert _pc.grid_rows_off_page(on_page) == []
    off = _pdf_with_rows((700, "Name"), (20, "COURSE | A1 | Algebra ;"), (-30, "COURSE | A2 | Biology ;"))
    assert _pc.grid_rows_off_page(off) == ["COURSE | A2 | Biology ; (y=-30)"]


def test_the_template_prints_every_grid_field_quietly_so_a_missing_one_is_empty_not_its_own_name() -> None:
    template = (REPO_ROOT / "tests" / "fixtures" / "print-check-template.html").read_text(encoding="utf-8")
    refs = re.findall(r"\$!?\{?(?:term|c)\.\w+", template)
    assert len(refs) == 11, refs  # 4 term fields and 6 course fields, plus the `$term.courses` loop source
    assert all(r.startswith("$!") for r in refs if not r.endswith(".courses")), refs


def test_a_key_missing_from_dot_env_falls_back_instead_of_ending_print_check_sh() -> None:
    """scripts/print-check.sh runs under `set -euo pipefail`: env_value's grep exits 1 for a missing key, which used to
    end the script silently before `${IMAGE_TAG:-latest}` could apply."""
    bash = shutil.which("bash")
    assert bash, "bash is needed"
    script = (REPO_ROOT / "scripts" / "print-check.sh").read_text(encoding="utf-8")
    definition = next(line for line in script.splitlines() if line.startswith("env_value()"))
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / ".env").write_text("INSTALLATION=ait\n", encoding="utf-8")
        run = subprocess.run(
            [bash, "-c", f'set -euo pipefail\n{definition}\nIMAGE_TAG=$(env_value IMAGE_TAG)\necho "${{IMAGE_TAG:-latest}}"'],
            cwd=tmp, capture_output=True, text=True,
        )
    assert (run.returncode, run.stdout.strip()) == (0, "latest"), (run.returncode, run.stdout, run.stderr)


def test_importing_this_test_leaves_the_real_httpx_in_place_or_no_stub_behind() -> None:
    # In a fresh process, so this one's own stand-ins can't count. With a real httpx it must still be the real module;
    # without one, no stand-in may stay in sys.modules. Passes with or without httpx installed.
    code = (f"import sys, importlib.util; sys.path.insert(0, {str(REPO_ROOT / 'tests')!r}); "
            "real = importlib.util.find_spec('httpx') is not None; import test_print_check; "
            "print(hasattr(sys.modules.get('httpx'), 'Client') if real else 'httpx' not in sys.modules)")
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert run.stdout.strip() == "True", (run.stdout, run.stderr)


def test_a_dot_env_without_installation_or_compose_file_fails_early_naming_the_key() -> None:
    """The real scripts/print-check.sh, in a scratch repository root with only a .env: a missing key must be named,
    not surface later as `deploy//smoke.json marks no entry with printCheck`."""
    bash = shutil.which("bash")
    assert bash, "bash is needed"
    for env, key in (("IMAGE_TAG=v1" + chr(10), "INSTALLATION"), ("INSTALLATION=ait" + chr(10), "COMPOSE_FILE")):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "scripts").mkdir()
            shutil.copy(REPO_ROOT / "scripts" / "print-check.sh", Path(tmp) / "scripts")
            (Path(tmp) / ".env").write_text(env, encoding="utf-8")
            run = subprocess.run([bash, "scripts/print-check.sh"], cwd=tmp, capture_output=True, text=True)
        out = run.stdout + run.stderr
        assert run.returncode == 1 and "FAIL setup" in out and f"{key} is not set in .env" in out, (key, run.returncode, out)


# Stands for docker, curl, python3 and sleep: notes every call in calls.log, hangs where the test says (HANG, a part of
# the call), and otherwise lets the script get as far as its print check, which fails.
_STAND_IN = r"""#!/bin/bash
call="${0##*/} $*"
printf '%s\n' "${call//$'\n'/ }" >> calls.log
[[ -n ${HANG:-} && $call == *"$HANG"* ]] && { echo > hanging; exec "$REAL_SLEEP" 60; }
case "$call" in
  python3*) exec "$REAL_PYTHON" "$@" ;;
  curl*" -o /dev/null "*) exit "${CERTIFY_DOWN:-0}" ;;
  curl*) echo '{"credential_configurations_supported": {"made-up-id": {}}}' ;;
  *apt-get*) echo font > deploy/made-up/vdr/templates/print-check/thai-font.ttf ;;
  *print_check.py*) [[ -z ${SWAP_AND_FAIL:-} ]] || { f=deploy/made-up; cp -r $f/vdr/templates/made-up-id/v1 $f/print-check-kept/made-up-id; echo x > $f/vdr/templates/made-up-id/v1/mine.txt; }
    exit 1 ;;
esac
"""


class _Checkout:
    """A scratch checkout with the real scripts/print-check.sh and src/tools/version_folder.py, and nothing real beyond."""

    def __init__(self, root: Path):
        self.root = root
        for name in ("scripts/print-check.sh", "src/tools/version_folder.py"):
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(REPO_ROOT / name, root / name)
        inst = root / "deploy" / "made-up"
        for name, content in {
            "smoke.json": json.dumps([{"credentialConfig": "made-up-id", "printCheck": True}]),
            "certify/credentials/made-up-id.json": json.dumps({"vc_template": {"credentialSubject": {}}}),
            "vdr/templates/made-up-id/v1/manifest.json": "{}",
        }.items():
            (inst / name).parent.mkdir(parents=True, exist_ok=True)
            (inst / name).write_text(content, encoding="utf-8")
        (root / ".env").write_text("INSTALLATION=made-up\nCOMPOSE_FILE=compose.yaml\n", encoding="utf-8")
        (root / "bin").mkdir()
        for name in ("docker", "curl", "python3", "sleep"):
            (root / "bin" / name).write_text(_STAND_IN, encoding="utf-8")
            (root / "bin" / name).chmod(0o755)

    def start(self, **env: str) -> subprocess.Popen:
        return subprocess.Popen(
            ["bash", "scripts/print-check.sh"], cwd=self.root, text=True, start_new_session=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            env={**os.environ, "PATH": f"{self.root / 'bin'}:{os.environ['PATH']}", "REAL_PYTHON": sys.executable,
                 "REAL_SLEEP": shutil.which("sleep"), **env})

    def start_and_wait_until_it_hangs(self, at: str, **env: str) -> subprocess.Popen:
        run = self.start(HANG=at, **env)
        deadline = time.monotonic() + 30
        while not (self.root / "hanging").exists():
            assert run.poll() is None, (at, run.stdout.read())
            assert time.monotonic() < deadline, f"the script never called {at}"
            time.sleep(0.02)
        return run

    def files(self) -> dict[str, tuple[bytes, int]]:
        return {p.relative_to(self.root).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns)
                for p in self.root.rglob("*") if p.is_file()}


# What the script calls that can take its time, by a part of the call: each is a point to be killed at.
_SLOW_CALLS = {"docker rm": {}, "version_folder.py": {}, "compose run": {}, "compose restart": {}, "apt-get": {},
               "curl -sf http": {}, "curl -sf -o": {}, "sleep 5": {"CERTIFY_DOWN": "1"}, "print_check.py": {},
               "--force-recreate": {}}


def test_a_second_print_check_fails_at_once_and_touches_nothing() -> None:
    if os.name == "nt":  # the script runs on Linux, and needs fcntl
        return
    for at, env in _SLOW_CALLS.items():  # --force-recreate is in finish, so the lock is held to its end
        with tempfile.TemporaryDirectory() as tmp:
            checkout = _Checkout(Path(tmp))
            first = checkout.start_and_wait_until_it_hangs(at, **env)
            try:
                (checkout.root / "calls.log").unlink()
                before = checkout.files()
                second = checkout.start()
                out, _ = second.communicate(timeout=30)
                after = checkout.files()
                calls = after.pop("calls.log", (b"", 0))[0].decode().splitlines()
                assert second.returncode == 1, (at, second.returncode, out)
                assert out == "FAIL setup: another print check is running in this checkout: wait until it ends\n", (at, out)
                assert after == before, (at, set(after.items()) ^ set(before.items()))
                assert len(calls) == 1 and "flock" in calls[0], (at, calls)  # the lock attempt and nothing else
            finally:
                os.killpg(first.pid, signal.SIGKILL)
                first.communicate()


def test_a_sigkilled_print_check_frees_the_lock_whatever_it_started_is_still_running() -> None:
    if os.name == "nt":
        return
    for at, env in _SLOW_CALLS.items():
        with tempfile.TemporaryDirectory() as tmp:
            checkout = _Checkout(Path(tmp))
            killed = checkout.start_and_wait_until_it_hangs(at, **env)
            try:
                os.kill(killed.pid, signal.SIGKILL)  # the script's bash only: what it called hangs on
                killed.wait()
                os.killpg(killed.pid, 0)  # raises if nothing of the killed run is left
                # The next run goes on past the lock, to the put-back, its first step.
                next_run = checkout.start()
                out, _ = next_run.communicate(timeout=30)
                assert "another print check" not in out, (at, out)
                assert "published a test copy" in out, (at, out)
            finally:
                os.killpg(killed.pid, signal.SIGKILL)


def test_a_killed_runs_put_back_still_at_work_does_not_run_into_the_next_runs() -> None:
    """A killed script's put-back goes on without the script's lock, so the put-back command has to wait its turn."""
    if os.name == "nt":
        return
    for attempt in range(30):  # without the wait, at least one of them fails
        with tempfile.TemporaryDirectory() as tmp:
            folder = _vf.VersionFolder(Path(tmp) / "templates", "made-up-id", Path(tmp) / "kept")
            folder.path.mkdir(parents=True)
            (Path(tmp) / "kept").mkdir()
            for n in range(40):
                (folder.path / f"file{n}.png").write_bytes(b"x" * 20000)
            folder.keep()
            (folder.path / "print-check.html").write_text("swapped")
            command = [sys.executable, str(REPO_ROOT / "src" / "tools" / "version_folder.py"),
                       str(Path(tmp) / "templates"), "made-up-id", str(Path(tmp) / "kept")]
            both = [subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(2)]
            errors = [p.communicate()[1] for p in both]
            assert [p.returncode for p in both] == [0, 0], (attempt, errors)
            assert len(list(folder.path.iterdir())) == 40, (attempt, sorted(p.name for p in folder.path.iterdir()))
            assert list((Path(tmp) / "kept").iterdir()) == [], attempt


def _swapped_by_a_killed_run(checkout: "_Checkout") -> Path:
    folder = checkout.root / "deploy/made-up/vdr/templates/made-up-id/v1"
    kept = checkout.root / "deploy/made-up/print-check-kept/made-up-id"
    shutil.copytree(folder, kept)
    (folder / "manifest.json").write_text("swapped", encoding="utf-8")
    (folder / "mine.txt").write_text("placed by hand", encoding="utf-8")
    return folder


def _run_to_the_end(checkout: "_Checkout", **env: str) -> str:
    out, _ = checkout.start(**env).communicate(timeout=60)
    return out


def test_the_next_runs_first_step_saves_what_it_finds_in_the_folder_and_says_where() -> None:
    if os.name == "nt":
        return
    with tempfile.TemporaryDirectory() as tmp:
        checkout = _Checkout(Path(tmp))
        folder = _swapped_by_a_killed_run(checkout)
        out = _run_to_the_end(checkout)
        place = "deploy/made-up/print-check-saved/made-up-id-1"
        assert place in out.split("published a test copy")[0], out  # first, and where
        assert (checkout.root / place / "mine.txt").read_text(encoding="utf-8") == "placed by hand"
        assert (checkout.root / place / "manifest.json").read_text(encoding="utf-8") == "swapped"
        assert (folder / "manifest.json").read_text(encoding="utf-8") == "{}", out
        assert not (folder / "mine.txt").exists()

        _swapped_by_a_killed_run(checkout)  # again: the earlier saved folder stays as it is
        out = _run_to_the_end(checkout)
        assert "deploy/made-up/print-check-saved/made-up-id-2" in out, out
        assert (checkout.root / place / "mine.txt").read_text(encoding="utf-8") == "placed by hand"

        (checkout.root / "deploy/made-up/print-check-kept").mkdir(exist_ok=True)
        kept = checkout.root / "deploy/made-up/print-check-kept/made-up-id"  # killed while the folder was taken away
        shutil.copytree(folder, kept)
        shutil.rmtree(folder)
        out = _run_to_the_end(checkout)
        assert "print-check-saved" not in out, out
        assert (folder / "manifest.json").read_text(encoding="utf-8") == "{}", out
        assert sorted(p.name for p in (checkout.root / "deploy/made-up/print-check-saved").iterdir()) == \
            ["made-up-id-1", "made-up-id-2"]


def test_the_runs_own_put_back_and_an_unswapped_folder_leave_nothing_behind() -> None:
    if os.name == "nt":
        return
    with tempfile.TemporaryDirectory() as tmp:
        checkout = _Checkout(Path(tmp))
        out = _run_to_the_end(checkout)
        assert "print-check-saved" not in out, out
        out = _run_to_the_end(checkout, SWAP_AND_FAIL="1")  # this run swaps the folder, and fails
        assert "print-check-saved" not in out, out
        assert not (checkout.root / "deploy/made-up/print-check-saved").exists(), out
        assert not (checkout.root / "deploy/made-up/print-check-kept").exists(), out
        assert not (checkout.root / "deploy/made-up/vdr/templates/made-up-id/v1/mine.txt").exists(), out


if __name__ == "__main__":
    tests = [v for k, v in list(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print(f"PASS {t.__name__}")
    print(f"{len(tests)} tests passed")
