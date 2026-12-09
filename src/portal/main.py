"""FastAPI demo app: student request flow + registrar approval."""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import quote, urlencode

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from portal import auth, certify_client, credentials, db, fixtures, ledger, requests as req_workflow, times

# Read once, when the Portal starts: a missing or invalid zone stops it here, naming the setting.
ZONE = times.installation_zone(os.environ.get(times.ZONE_SETTING))
SEARCHABLE_FIELDS = certify_client.searchable_fields(os.environ.get(certify_client.FIELDS_SETTING))
for _setting in certify_client.URL_SETTINGS:
    certify_client.required_url(_setting, os.environ.get(_setting))
LEDGER_DATABASE = ledger.connection_settings(os.environ)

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


@app.get("/registrar", response_model=None)
def registrar_home(request: Request, field: str = "", value: str = ""):
    registrar_id = auth.get_registrar_id(request)
    if not registrar_id:
        return _redirect("/registrar/login")
    if fixtures.get_registrar(registrar_id) is None:
        response = _redirect("/registrar/login")
        auth.clear_registrar_session(response)
        return response
    students = fixtures.list_students()
    pending = req_workflow.list_pending()
    decided = req_workflow.list_decided()
    student_by_id = {s["id"]: s for s in students}
    degree_by_id = {
        (s["id"], d["degreeId"]): d for s in students for d in fixtures.list_degrees(s)
    }

    value = value.strip()
    search_error = None
    certify_error = None
    certify_refused = None
    results = None
    states = {}
    if field and field not in SEARCHABLE_FIELDS:
        search_error = f"{field!r} isn't a searchable field. Choose one from the list."
    elif field and value:
        try:
            configurations = certify_client.credential_configurations()
            rows = [row for c in configurations for row in certify_client.search_rows(c, field, value)]
            results = credentials.tables(rows, [c["name"] for c in configurations])
            states = certify_client.states(row.status for row in rows)
        except certify_client.CertifyUnavailableError as exc:
            certify_error = str(exc)
            results = None
        except certify_client.CertifyRefusedError as exc:
            certify_refused = str(exc)
            results = None

    return TEMPLATES.TemplateResponse(
        request,
        "registrar_home.html",
        {
            "student_by_id": student_by_id,
            "degree_by_id": degree_by_id,
            "pending": pending,
            "decided": decided,
            "searchable_fields": SEARCHABLE_FIELDS,
            "field": field or SEARCHABLE_FIELDS[0],
            "value": value,
            "results": results,
            "states": states,
            "search_error": search_error,
            "certify_error": certify_error,
            "certify_refused": certify_refused,
            "action_error": request.query_params.get("action_error"),
            "notice": request.query_params.get("notice"),
        },
        status_code=400 if search_error else 200,
    )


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
) -> RedirectResponse:
    """Revoke or restore one credential, then return to the search the registrar was on."""
    if not auth.get_registrar_id(request):
        return _redirect("/registrar/login")
    if action not in ("revoke", "restore"):
        outcome = {"action_error": f"{action!r} isn't an action: revoke or restore. The change didn't happen."}
        return _redirect("/registrar?" + urlencode({"field": field, "value": value, **outcome}))
    try:
        certify_client.set_status(credential_id, status_list, status_index, status_purpose, action == "revoke")
        outcome = {"notice": STATUS_NOTICE}
    except certify_client.CertifyRefusedError as exc:
        outcome = {"action_error": f"Certify refused to {action} it: {exc}. The change didn't happen."}
    except certify_client.CertifyUnavailableError as exc:
        outcome = {"action_error": f"Couldn't reach Certify to {action} it: {exc}. The change didn't happen."}
    return _redirect("/registrar?" + urlencode({"field": field, "value": value, **outcome}))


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
