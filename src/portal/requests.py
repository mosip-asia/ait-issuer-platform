"""Request / approval workflow logic."""

from __future__ import annotations

import os
from typing import Any

from portal import certify_client, credentials, db, fixtures, times

STATUS_PENDING = "pending"
STATUS_APPROVED = "approved"
STATUS_REJECTED = "rejected"

# Same vars as compose.mock.yaml's demo-app service — localhost
# defaults for local dev, set in .env for a public deployment.
INJI_WEB_URL = os.environ.get("INJI_WEB_URL", "http://wallet.localhost")
INJI_VERIFY_URL = os.environ.get("INJI_VERIFY_URL", "http://verifier.localhost")
# The installation's Authorization Server, from its authorization-server.env (Compose's env_file); no host default.
AUTH_SERVER_PUBLIC_URL = os.environ.get("AUTH_SERVER_PUBLIC_URL", "")
AUTH_SERVER_WALLET_CLIENT_ID = os.environ.get("AUTH_SERVER_WALLET_CLIENT_ID", "")
KEYCLOAK_DEMO_PASSWORD = "password1234"
# Keycloak's browser flow has the Cookie/SSO step disabled (see deploy/ait/
# keycloak-realm.json's "browser-no-sso" flow), so switching to a *different* degree's
# identity in the same tab needs an explicit sign-out first — otherwise Keycloak refuses
# with "already authenticated as different user" rather than silently mismatching.
KEYCLOAK_LOGOUT_URL = (
    AUTH_SERVER_PUBLIC_URL + "/protocol/openid-connect/logout"
    "?client_id=" + AUTH_SERVER_WALLET_CLIENT_ID + "&post_logout_redirect_uri=" + INJI_WEB_URL + "/redirect"
)


# The student side still finds a degree's transcripts by these two, until issuer-v0.1 ticket 17 replaces the request
# queue. Nothing else in the Portal names a credential type or an Installation's field.
TRANSCRIPT_TYPE = "AitTranscriptCredential,VerifiableCredential"
TRANSCRIPT_FIELD = "registrationNo"


class RequestWorkflowError(Exception):
    """Invalid or duplicate workflow transition."""


def list_transcripts(registration_no: str) -> list[dict[str, Any]]:
    """Every transcript Certify issued for this registration number, newest first, each marked revoked or not."""
    rows = certify_client.search(TRANSCRIPT_TYPE, TRANSCRIPT_FIELD, registration_no)
    credentials.fill_row_states(rows)
    for row in rows:
        row["revoked"] = row["state"] == certify_client.REVOKED
    rows.sort(key=lambda r: r.get("issueDate", ""), reverse=True)
    return rows


def is_awaiting_claim(req: dict[str, Any] | None, transcripts: list[dict[str, Any]]) -> bool:
    """Approved, and no VC issued since that approval, i.e. still waiting on the
    student. A VC issued earlier (say, one since revoked) doesn't count as the claim."""
    if not req or req["status"] != STATUS_APPROVED:
        return False
    decided = times.parse(req["decided_at"])
    # ponytail: a VC with no issueDate counts as issued (old any-VC behaviour)
    return not any(not t.get("issueDate") or times.ledger_issue_date(t["issueDate"]) >= decided for t in transcripts)


def list_request_history(student_id: str, degree_id: str) -> list[dict[str, Any]]:
    """All requests ever made for this (student, degree), newest first."""
    conn = db.connect()
    try:
        rows = conn.execute(
            """
            SELECT student_id, degree_id, status, created_at, decided_at FROM requests
            WHERE student_id = ? AND degree_id = ? ORDER BY created_at DESC, id DESC
            """,
            (student_id, degree_id),
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def get_request(student_id: str, degree_id: str) -> dict[str, Any] | None:
    history = list_request_history(student_id, degree_id)
    return history[0] if history else None


def list_requests_for_student(student_id: str) -> dict[str, dict[str, Any]]:
    """Latest request per degree_id for this student."""
    student = fixtures.get_student(student_id)
    if student is None:
        return {}
    return {
        degree["degreeId"]: get_request(student_id, degree["degreeId"])
        for degree in fixtures.list_degrees(student)
    }


def create_request(student_id: str, degree_id: str) -> dict[str, Any]:
    existing = get_request(student_id, degree_id)
    if existing is not None and existing["status"] == STATUS_PENDING:
        raise RequestWorkflowError("request already pending")

    student = fixtures.get_student(student_id)
    degree = fixtures.get_degree(student, degree_id) if student is not None else None
    if degree is not None:
        transcripts = list_transcripts(degree["registrationNo"])
        if any(not t["revoked"] for t in transcripts):
            raise RequestWorkflowError("student already holds an active transcript VC. Revoke it first")
        if is_awaiting_claim(existing, transcripts):
            raise RequestWorkflowError("an earlier approval is still awaiting the student's claim")

    created_at = times.now_iso()
    conn = db.connect()
    try:
        conn.execute(
            "INSERT INTO requests (student_id, degree_id, status, created_at, decided_at) VALUES (?, ?, ?, ?, NULL)",
            (student_id, degree_id, STATUS_PENDING, created_at),
        )
        conn.commit()
    finally:
        conn.close()
    return get_request(student_id, degree_id)  # type: ignore[return-value]


def _decide(student_id: str, degree_id: str, new_status: str) -> dict[str, Any]:
    existing = get_request(student_id, degree_id)
    if existing is None:
        raise RequestWorkflowError("request not found")
    if existing["status"] != STATUS_PENDING:
        raise RequestWorkflowError("request already decided")
    decided_at = times.now_iso()
    conn = db.connect()
    try:
        conn.execute(
            "UPDATE requests SET status = ?, decided_at = ? WHERE student_id = ? AND degree_id = ? AND status = ?",
            (new_status, decided_at, student_id, degree_id, STATUS_PENDING),
        )
        conn.commit()
    finally:
        conn.close()
    updated = get_request(student_id, degree_id)
    if updated is None:
        raise RequestWorkflowError("request not found")
    return updated


def approve_request(student_id: str, degree_id: str) -> dict[str, Any]:
    return _decide(student_id, degree_id, STATUS_APPROVED)


def reject_request(student_id: str, degree_id: str) -> dict[str, Any]:
    return _decide(student_id, degree_id, STATUS_REJECTED)


def list_pending() -> list[dict[str, Any]]:
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT student_id, degree_id, status, created_at, decided_at FROM requests WHERE status = ? ORDER BY created_at",
            (STATUS_PENDING,),
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def list_decided() -> list[dict[str, Any]]:
    conn = db.connect()
    try:
        rows = conn.execute(
            """
            SELECT student_id, degree_id, status, created_at, decided_at FROM requests
            WHERE status IN (?, ?) ORDER BY decided_at DESC
            """,
            (STATUS_APPROVED, STATUS_REJECTED),
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def claim_panel_for_student(student_id: str, degree_id: str) -> dict[str, str] | None:
    """Keycloak claim instructions — only when registrar has approved.

    The Keycloak/Certify identity is per-degree (each degree is its own CSV
    row so a multi-degree student can claim a distinct transcript per degree),
    so the username shown here is the degree's own `keycloakId`, not the
    student's demo-app persona id.
    """
    req = get_request(student_id, degree_id)
    if req is None or req["status"] != STATUS_APPROVED:
        return None
    student = fixtures.get_student(student_id)
    degree = fixtures.get_degree(student, degree_id) if student is not None else None
    if degree is None:
        return None
    return {
        "keycloak_username": degree["keycloakId"],
        "keycloak_password": KEYCLOAK_DEMO_PASSWORD,
        "inji_web_url": INJI_WEB_URL,
        "inji_verify_url": INJI_VERIFY_URL,
        "keycloak_logout_url": KEYCLOAK_LOGOUT_URL,
    }
