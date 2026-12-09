"""FastAPI demo app: student request flow + registrar approval."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from datetime import datetime
from enum import Enum
from pathlib import Path
from urllib.parse import quote, urlencode

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from portal import auth, certify_client, credentials, db, fixtures, ledger, requests as req_workflow, times

# Read once, when the Portal starts: a missing or invalid zone stops it here, naming the setting.
ZONE = times.installation_zone(os.environ.get(times.ZONE_SETTING))
for _setting in certify_client.URL_SETTINGS:
    certify_client.required_url(_setting, os.environ.get(_setting))
LEDGER_DATABASE = ledger.connection_settings(os.environ)

LOG = logging.getLogger(__name__)

# The All page's search field for the credential ID, beside the indexed keys.
CREDENTIAL_ID = "credential_id"

STATUS_NOTICE = "The change reaches Verifiers at the next minute mark, 0 to 60 seconds from now."

TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
TEMPLATES.env.filters["local_time"] = lambda value: times.display(value, ZONE)
TEMPLATES.env.filters["ledger_time"] = times.ledger_issue_date
TEMPLATES.env.filters["sort_value"] = times.sort_value
TEMPLATES.env.globals.update(ACTIVE=certify_client.ACTIVE, REVOKED=certify_client.REVOKED)

app = FastAPI(title="AIT Transcript VC Demo")


@app.on_event("startup")
def _startup() -> None:
    db.init_db()


class SearchPage(str, Enum):
    """The staff search pages. Revoke and restore return to the one their form came from, and to no other URL."""

    LEDGER = "/registrar"
    API = "/registrar/api-search"


def _redirect(url: str, status_code: int = 303) -> RedirectResponse:
    return RedirectResponse(url=url, status_code=status_code)


@app.get("/", response_class=HTMLResponse)
def root() -> RedirectResponse:
    return _redirect("/student/login")


# --- Student portal ---


@app.get("/student/login", response_class=HTMLResponse)
def student_login_get(request: Request) -> HTMLResponse:
    if auth.get_student_id(request):
        return _redirect("/student")
    return TEMPLATES.TemplateResponse(
        request,
        "student_login.html",
        {"students": fixtures.list_students(), "error": None},
    )


@app.post("/student/login", response_model=None)
def student_login_post(
    request: Request,
    persona_id: str = Form(...),
):
    student = fixtures.get_student(persona_id)
    if student is None:
        return TEMPLATES.TemplateResponse(
            request,
            "student_login.html",
            {
                "students": fixtures.list_students(),
                "error": "Unknown student persona. Please choose from the list.",
            },
            status_code=400,
        )
    response = _redirect("/student")
    auth.set_student_session(response, student["id"])
    return response


@app.get("/student", response_model=None)
def student_home(request: Request):
    student_id = auth.get_student_id(request)
    if not student_id:
        return _redirect("/student/login")
    student = fixtures.get_student(student_id)
    if student is None:
        response = _redirect("/student/login")
        auth.clear_student_session(response)
        return response

    certify_error = None
    certify_refused = None
    degree_views = []
    for degree in fixtures.list_degrees(student):
        degree_id = degree["degreeId"]
        transcripts = []
        try:
            transcripts = req_workflow.list_transcripts(degree["registrationNo"])
        except certify_client.CertifyUnavailableError as exc:
            certify_error = str(exc)
        except certify_client.CertifyRefusedError as exc:
            certify_refused = str(exc)
        transcript_request = req_workflow.get_request(student_id, degree_id)
        has_active_vc = any(not t["revoked"] for t in transcripts)
        # Approved and not yet claimed: the one state where there's something left
        # to claim. A VC issued before the approval (since revoked) doesn't count.
        needs_claim = req_workflow.is_awaiting_claim(transcript_request, transcripts) and not has_active_vc
        degree_views.append(
            {
                "degree": degree,
                "transcript_request": transcript_request,
                "request_history": req_workflow.list_request_history(student_id, degree_id),
                "claim_panel": req_workflow.claim_panel_for_student(student_id, degree_id),
                "transcripts": transcripts,
                "has_active_vc": has_active_vc,
                "needs_claim": needs_claim,
                # Whether Inji Web login details are shown at all for this degree —
                # to claim for the first time, or to re-access an already-claimed one
                # (new device, cleared browser data, etc.). Excludes the revoked-and-
                # unclaimed state, which needs a fresh approval first, not wallet access.
                "has_wallet_access": needs_claim or has_active_vc,
            }
        )

    return TEMPLATES.TemplateResponse(
        request,
        "student_home.html",
        {
            "student": student,
            "degree_views": degree_views,
            "certify_error": certify_error,
            "certify_refused": certify_refused,
            "action_error": request.query_params.get("action_error"),
        },
    )


@app.post("/student/logout")
def student_logout() -> RedirectResponse:
    response = _redirect("/student/login")
    auth.clear_student_session(response)
    return response


@app.post("/student/request")
def student_create_request(request: Request, degree_id: str = Form(...)) -> RedirectResponse:
    student_id = auth.get_student_id(request)
    if not student_id:
        return _redirect("/student/login")
    student = fixtures.get_student(student_id)
    if student is not None and fixtures.get_degree(student, degree_id) is not None:
        try:
            req_workflow.create_request(student_id, degree_id)
        except req_workflow.RequestWorkflowError as exc:
            return _redirect(f"/student?action_error={quote(str(exc))}")
    return _redirect("/student")


# --- Registrar portal ---


@app.get("/registrar/login", response_class=HTMLResponse)
def registrar_login_get(request: Request) -> HTMLResponse:
    if auth.get_registrar_id(request):
        return _redirect("/registrar")
    return TEMPLATES.TemplateResponse(
        request,
        "registrar_login.html",
        {"registrars": fixtures.list_registrars(), "error": None},
    )


@app.post("/registrar/login", response_model=None)
def registrar_login_post(
    request: Request,
    persona_id: str = Form(...),
):
    registrar = fixtures.get_registrar(persona_id)
    if registrar is None:
        return TEMPLATES.TemplateResponse(
            request,
            "registrar_login.html",
            {
                "registrars": fixtures.list_registrars(),
                "error": "Unknown registrar persona.",
            },
            status_code=400,
        )
    response = _redirect("/registrar")
    auth.set_registrar_session(response, registrar["id"])
    return response


def _read_ledger(cursor: ledger.Cursor | None, **match: str | None) -> tuple[list[dict[str, str]], ledger.Page]:
    """Certify's configurations, and one page of the ledger table with each row named by its configuration. match is
    read_page's field and value, or its credential_id."""
    configurations = certify_client.credential_configurations()
    return configurations, ledger.read_page(LEDGER_DATABASE, {c["type"]: c["name"] for c in configurations}, cursor,
                                            **match)


def _ledger_search(configuration: str, field: str, value: str, cursor: ledger.Cursor | None) -> dict:
    """The staff search: Certify's configurations, the chosen one (its type string; none: the first), the fields its
    credentials carry in the ledger, and, given a field and a value, one page of that configuration's rows whose field
    contains the value in any case, newest first. A configuration or field not in those lists is a search_error."""
    configurations = certify_client.credential_configurations()
    found: dict = {"configurations": configurations}
    if not configurations:
        return found
    chosen = next((c for c in configurations if c["type"] == configuration), None) if configuration else configurations[0]
    if chosen is None:
        return {**found, "search_error": f"{configuration!r} isn't a configuration Certify publishes. Choose one from "
                                         "the list."}
    fields = ledger.indexed_keys(LEDGER_DATABASE, chosen["type"])
    found.update(configuration=chosen, fields=fields, field=field or (fields[0] if fields else ""))
    if field and field not in fields:
        return {**found, "search_error": f"{field!r} isn't a field {chosen['name']} credentials carry. Choose one "
                                         "from the list."}
    if not (field and value):
        return found
    page = ledger.read_page(LEDGER_DATABASE, {chosen["type"]: chosen["name"]}, cursor, field=field, value=value,
                            credential_type=chosen["type"])
    return {**found, "results": credentials.tables(page.rows, [chosen["name"]]) if page.rows else [],
            "rows": page.rows, "older": page.older, "newer": page.newer}


def _api_search(field: str, value: str) -> dict:
    """PR 30's staff search through Certify's ledger-search API: one exact-value search per configuration, so every
    configuration gets a table, empty or not. Certify doesn't page."""
    configurations = certify_client.credential_configurations()
    rows = [row for c in configurations for row in credentials.search_rows(c, field, value)]
    return {"results": credentials.tables(rows, [c["name"] for c in configurations]), "rows": rows}


def _signed_out(request: Request) -> RedirectResponse | None:
    """The way to the registrar sign-in, or None when a known registrar is signed in."""
    registrar_id = auth.get_registrar_id(request)
    if not registrar_id:
        return _redirect("/registrar/login")
    if fixtures.get_registrar(registrar_id) is None:
        response = _redirect("/registrar/login")
        auth.clear_registrar_session(response)
        return response
    return None


def _cursor(older: str, newer: str) -> ledger.Cursor | None:
    """The cursor a page link carries ("<issue date, ISO>~<id>" in its older or newer), or None on the newest page.
    Raises ValueError when the link is broken: an unreadable key, or both directions."""
    if older and newer:
        raise ValueError("a page link goes older or newer, not both")
    direction, key = ("older", older) if older else ("newer", newer)
    if not key:
        return None
    issued, _, row_id = key.rpartition("~")
    return ledger.Cursor(direction, datetime.fromisoformat(issued), int(row_id))


def _with_cursor(query: dict[str, str], cursor: ledger.Cursor | None) -> dict[str, str]:
    """A page link's query: the query, and the cursor as _cursor reads it."""
    if cursor is None:
        return query
    return {**query, cursor.direction: f"{cursor.issued.isoformat()}~{cursor.row_id}"}


TEMPLATES.env.filters["with_cursor"] = _with_cursor


def _credentials(read: Callable[[], dict] | None) -> dict:
    """What issued credentials add to a page: no rows when there is no read (None), else the read's rows and their
    states as Verifiers see them, or the error that stopped it."""
    shown = {"rows": [], "states": {}, "older": None, "newer": None, "ledger_error": False, "certify_error": None,
             "certify_refused": None}
    if read is None:
        return shown
    try:
        found = read()
        return {**shown, **found, "states": certify_client.states_by_entry(row.status for row in found.get("rows", []))}
    except certify_client.CertifyUnavailableError as exc:
        return {**shown, "certify_error": str(exc)}
    except certify_client.CertifyRefusedError as exc:
        return {**shown, "certify_refused": str(exc)}
    except ledger.LedgerUnavailableError as exc:
        # Staff see only the fixed message: the driver's text names the database host and role.
        LOG.warning("The ledger table can't be read: %s", exc)
        return {**shown, "ledger_error": True}


def _registrar_page(request: Request, page: SearchPage, field: str, value: str, older: str = "", newer: str = "",
                    configuration: str = ""):
    """The registrar's page: the request queue, and the staff search, through the ledger table or, on the dormant
    page, through Certify's API."""
    if signed_out := _signed_out(request):
        return signed_out
    students = fixtures.list_students()
    value = value.strip()
    api_source = page is SearchPage.API  # the revert to Certify's API sets it on both pages
    try:
        cursor, search_error = _cursor(older, newer), None
    except ValueError:
        cursor, search_error = None, "That page link is broken. Search again."
    read = None
    if api_source:
        if search_error is None and field and value:
            read = lambda: _api_search(field, value)  # noqa: E731
    elif search_error is None:  # the ledger page always reads: its configurations and fields fill the form
        read = lambda: _ledger_search(configuration, field, value, cursor)  # noqa: E731
    context = {
        "search_page": page.value,
        "api_source": api_source,
        "student_by_id": {s["id"]: s for s in students},
        "degree_by_id": {(s["id"], d["degreeId"]): d for s in students for d in fixtures.list_degrees(s)},
        "pending": req_workflow.list_pending(),
        "decided": req_workflow.list_decided(),
        "configurations": None,
        "configuration": None,
        "fields": [],
        "field": field,
        "value": value,
        "results": None,
        "cursor": cursor,  # the page the registrar is on, which revoke and restore return to
        "action_error": request.query_params.get("action_error"),
        "notice": request.query_params.get("notice"),
        **_credentials(read),
    }
    context.setdefault("search_error", search_error)
    chosen = context["configuration"]
    context["search_query"] = {**({"configuration": chosen["type"]} if chosen else {}), "field": context["field"],
                               "value": value}
    return TEMPLATES.TemplateResponse(request, "registrar_home.html", context,
                                      status_code=400 if context["search_error"] else 200)


@app.get("/registrar", response_model=None)
def registrar_home(request: Request, configuration: str = "", field: str = "", value: str = "", older: str = "",
                   newer: str = ""):
    return _registrar_page(request, SearchPage.LEDGER, field, value, older, newer, configuration)


@app.get("/registrar/credentials", response_model=None)
def registrar_credentials(request: Request, field: str = "", value: str = "", older: str = "", newer: str = ""):
    """The "All" page: every issued credential of every configuration in one table, newest first, a page at a time,
    with every indexed key the ledger holds as a column. A field (credential_id, or one of those keys) and a value
    search the whole table for rows whose field contains the value, in any case."""
    if signed_out := _signed_out(request):
        return signed_out
    value = value.strip()
    try:
        cursor, page_error = _cursor(older, newer), None
    except ValueError:
        cursor, page_error = None, "That page link is broken. Start from the first page."

    def read() -> dict:
        keys = ledger.indexed_keys(LEDGER_DATABASE)
        if field and field != CREDENTIAL_ID and field not in keys:
            return {"keys": keys, "page_error": f"{field!r} isn't a field of any issued credential. Choose one from "
                                                "the list."}
        if field and value:
            match = {"credential_id": value} if field == CREDENTIAL_ID else {"field": field, "value": value}
        else:
            match = {}
        _, page = _read_ledger(cursor, **match)
        return {"keys": keys, "rows": page.rows, "older": page.older, "newer": page.newer}

    context = {"keys": [], "field": field or CREDENTIAL_ID, "value": value, "page_error": page_error,
               **_credentials(None if page_error else read)}
    context["searched"] = bool(field and value)
    return TEMPLATES.TemplateResponse(request, "registrar_credentials.html", context,
                                      status_code=400 if context["page_error"] else 200)
# page searches through _api_search too; docs/project/issuer-v0.1/configuration-contract.md, "Reverting to Certify's
# API", lists every step.
@app.get("/registrar/api-search", response_model=None)
def registrar_api_search(request: Request, field: str = "", value: str = ""):
    return _registrar_page(request, SearchPage.API, field, value)


@app.post("/registrar/credentials/status")
def registrar_set_status(
    request: Request,
    credential_id: str = Form(...),
    action: str = Form(...),
    status_list: str = Form(...),
    status_index: int = Form(...),
    status_purpose: str = Form(...),
    field: str = Form(...),
    value: str = Form(...),
    return_to: SearchPage = Form(...),
    configuration: str = Form(""),
    older: str = Form(""),
    newer: str = Form(""),
) -> RedirectResponse:
    """Revoke or restore one credential, then return to the search page, search and page the registrar was on."""
    page = {name: key for name, key in (("older", older), ("newer", newer)) if key}
    search = {**({"configuration": configuration} if configuration else {}), "field": field, "value": value, **page}
    if not auth.get_registrar_id(request):
        return _redirect("/registrar/login")
    if action not in ("revoke", "restore"):
        outcome = {"action_error": f"{action!r} isn't an action: revoke or restore. The change didn't happen."}
        return _redirect(f"{return_to.value}?" + urlencode({**search, **outcome}))
    try:
        certify_client.set_status(credential_id, status_list, status_index, status_purpose, action == "revoke")
        outcome = {"notice": STATUS_NOTICE}
    except certify_client.CertifyRefusedError as exc:
        outcome = {"action_error": f"Certify refused to {action} it: {exc}. The change didn't happen."}
    except certify_client.CertifyUnavailableError as exc:
        outcome = {"action_error": f"Couldn't reach Certify to {action} it: {exc}. The change didn't happen."}
    return _redirect(f"{return_to.value}?" + urlencode({**search, **outcome}))


@app.post("/registrar/requests/{student_id}/{degree_id}/approve")
def registrar_approve(request: Request, student_id: str, degree_id: str) -> RedirectResponse:
    if not auth.get_registrar_id(request):
        return _redirect("/registrar/login")
    try:
        req_workflow.approve_request(student_id, degree_id)
    except req_workflow.RequestWorkflowError:
        pass
    return _redirect("/registrar")


@app.post("/registrar/requests/{student_id}/{degree_id}/reject")
def registrar_reject(request: Request, student_id: str, degree_id: str) -> RedirectResponse:
    if not auth.get_registrar_id(request):
        return _redirect("/registrar/login")
    try:
        req_workflow.reject_request(student_id, degree_id)
    except req_workflow.RequestWorkflowError:
        pass
    return _redirect("/registrar")


def main() -> None:
    import uvicorn

    host = os.environ.get("PORTAL_HOST", "0.0.0.0")
    port = int(os.environ.get("PORTAL_PORT", "4100"))
    uvicorn.run("portal.main:app", host=host, port=port, reload=True)


if __name__ == "__main__":
    main()
