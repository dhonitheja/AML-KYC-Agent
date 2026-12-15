from uuid import UUID

import psycopg
from fastapi import FastAPI, HTTPException
from pipeline import DSN
from review_agents import aml_triage, screening_triage

app = FastAPI(title="Synthetic AML scoring")


@app.get("/healthz", include_in_schema=False)
def healthz():
    """Unauthenticated liveness endpoint for orchestration and CI readiness checks."""
    return {"status": "ok"}


# Phase 5 · analyst console (FR-012, ADR-031). Humans record dispositions; nothing here changes a case.
import hmac
import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

from fastapi import Depends, Request
from fastapi.responses import FileResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel, ConfigDict, Field

ANALYSTS_FILE = "/run/secrets/analysts"
NAME = re.compile(r"[a-z0-9_.-]{1,64}")
from bank_access import configured_bank
from fastapi.security import HTTPBearer
from jwt import PyJWTError
import logging

BANK = configured_bank()
basic = HTTPBearer(auto_error=False) if BANK else HTTPBasic(realm="aml-console")
from incident_monitor import Monitor
security_log = logging.getLogger("aml.security")
incidents = Monitor()


def observe(status):
    kind = incidents.record(status)
    if kind:
        security_log.error("review.threshold kind=%s window_seconds=300", kind)


def seal(identifier, purpose, data):
    return BANK.seal(identifier, purpose, data) if BANK else data


def unseal(identifier, purpose, data):
    return BANK.open(identifier, purpose, data) if BANK else data



@lru_cache
def analysts(path=ANALYSTS_FILE):
    """`name:password` per line. Missing file = no analysts = every console request is refused.
    ponytail: plaintext secret file like the DB passwords; swap for an IdP (OIDC) before real use."""
    try:
        lines = Path(path).read_text().splitlines()
    except FileNotFoundError:
        return {}
    users = dict(line.split(":", 1) for line in lines if ":" in line)
    return {name: pw for name, pw in users.items() if NAME.fullmatch(name) and pw}


def analyst(creds: HTTPBasicCredentials = Depends(basic)):
    if BANK:
        try:
            return BANK.authenticate(creds.credentials if creds else "")
        except (PyJWTError, ValueError, TypeError, OverflowError):
            security_log.warning("auth.denied mode=bank")
            raise HTTPException(401, "Bank authentication required", headers={"WWW-Authenticate": "Bearer"})
    users = analysts()
    expected = users.get(creds.username, "\0")  # compare even for unknown names
    ok = hmac.compare_digest(creds.password.encode(), expected.encode())
    if not ok or creds.username not in users:
        raise HTTPException(401, "Invalid credentials", headers={"WWW-Authenticate": 'Basic realm="aml-console"'})
    return creds.username


@app.get("/scores/{transaction_id}")
def score(transaction_id: UUID, _: str = Depends(analyst)):
    with psycopg.connect(DSN) as db:
        row = db.execute("SELECT inputs FROM audit WHERE transaction_id=%s AND action='scored.v1'",
                         (transaction_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "No recorded score")
    return row[0]


@app.get("/alerts")
def alerts(_: str = Depends(analyst)):
    with psycopg.connect(DSN) as db:
        rows = db.execute("SELECT inputs FROM audit WHERE action='alerted.v1' ORDER BY event_id DESC LIMIT 100")
        return [row[0] for row in rows]


from kyc import Application, audit, review
from psycopg.types.json import Jsonb
from watchlist import active


@app.post("/onboarding")
def onboard(application: Application, _: str = Depends(analyst)):
    body=application.model_dump(mode="json")
    def stored():
        row=db.execute("SELECT application,result FROM kyc_applications WHERE id=%s",
                       (application.application_id,)).fetchone()
        if row and unseal(application.application_id, "application", row[0]) != body:
            raise HTTPException(409,"Application ID already belongs to different input")
        return row and unseal(application.application_id, "result", row[1])

    with psycopg.connect(DSN) as db:
        if (existing:=stored()) is not None:  # a replay needs no watchlist, so it works even if the file is gone
            return existing
        result=review(application,active())
        created=db.execute("""INSERT INTO kyc_applications(id,application,result)
            VALUES (%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id""",
            (application.application_id,Jsonb(seal(application.application_id, "application", body)),
             Jsonb(seal(application.application_id, "result", result)))).fetchone()
        if not created:  # a concurrent submission won the insert
            return stored()
        audit(db,"kyc.reviewed.v1",{k:v for k,v in result.items() if k not in {"screening", "media"}})
        for subject in result["screening"]:
            entry = seal(application.application_id, "subject", subject)
            audit(db,"onboarding.screened.v1",dict(application_id=str(application.application_id),**entry))
    return result


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    transaction_id: UUID
    disposition: Literal["escalate", "close_no_action", "request_information"]
    rationale: str = Field(min_length=10, max_length=2000)
    draft_event_id: int | None  # the draft the analyst was shown; null = none shown (required, so it is explicit)


# ponytail: newest 100 undecided alerts; add paging/filters when one analyst page stops covering the backlog.
QUEUE = """SELECT a.transaction_id, a.case_id, a.inputs, t.account, t.counterparty, t.amount_cents, t.direction,
        t.occurred_at, d.event_id, d.inputs->'draft', d.model_version, d.inputs->'consistency_warning',
        s.inputs->>'reason'
    FROM audit a JOIN transactions t ON t.id=a.transaction_id
    LEFT JOIN audit d ON d.action='investigation.drafted.v1' AND d.transaction_id=a.transaction_id
    LEFT JOIN audit s ON s.action='investigation.skipped.v1' AND s.inputs->>'alert_key'=a.transaction_id::text
    WHERE a.action='alerted.v1' AND NOT EXISTS (SELECT 1 FROM audit x
        WHERE x.action='analyst.decided.v1' AND x.transaction_id=a.transaction_id)
    ORDER BY a.event_id DESC LIMIT 100"""


@app.get("/console", include_in_schema=False)
def console(_: str = Depends(analyst)):
    return FileResponse(Path(__file__).with_name("console.html"))


@app.get("/console/queue")
def queue(_: str = Depends(analyst)):
    with psycopg.connect(DSN) as db:
        rows = db.execute(QUEUE).fetchall()
    keys = ("transaction_id", "case_id", "alert", "account", "counterparty", "amount_cents", "direction",
            "occurred_at", "draft_event_id", "draft", "model_version", "consistency_warning", "skip_reason")
    return [dict(zip(keys, row), checks=aml_triage(row[2])) for row in rows]


@app.post("/console/decisions")
def decide(decision: Decision, request: Request, name: str = Depends(analyst)):
    if BANK and BANK.roles[name] != "analyst":
        raise HTTPException(403, "Analyst role required")
    # CSRF: browsers resend Basic credentials cross-site, but cannot send JSON cross-origin without a preflight.
    if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
        raise HTTPException(415, "application/json required")
    tid = decision.transaction_id
    with psycopg.connect(DSN) as db:
        alert = db.execute("SELECT case_id FROM audit WHERE action='alerted.v1' AND transaction_id=%s", (tid,)).fetchone()
        if alert is None:
            raise HTTPException(404, "No recorded alert")
        if decision.draft_event_id is not None and db.execute("""SELECT 1 FROM audit WHERE event_id=%s
                AND action='investigation.drafted.v1' AND transaction_id=%s""",
                (decision.draft_event_id, tid)).fetchone() is None:
            raise HTTPException(422, "draft_event_id is not this alert's draft")
        inputs = dict(decision.model_dump(mode="json"), analyst=name)
        try:
            db.execute("""INSERT INTO audit(actor,action,inputs,case_id,transaction_id)
                VALUES (%s,'analyst.decided.v1',%s,%s,%s)""", (f"analyst:{name}", Jsonb(inputs), alert[0], tid))
        except psycopg.errors.UniqueViolation:
            raise HTTPException(409, "Alert already has a recorded decision")
    return inputs


SCREENING_QUEUE = """
    SELECT a.event_id, a.action, a.recorded_at, a.transaction_id,
           CASE WHEN a.action='kyc.reviewed.v1' THEN jsonb_build_object('id',k.id,'result',k.result) ELSE a.inputs END
    FROM audit a
    LEFT JOIN kyc_applications k ON a.action='kyc.reviewed.v1'
        AND k.id=(a.inputs->>'application_id')::uuid
    WHERE ((a.action='kyc.reviewed.v1' AND a.inputs->>'requires_review'='true' AND k.id IS NOT NULL)
        OR (a.action='payment.screened.v1' AND
            (a.inputs->>'unscreenable'='true' OR a.inputs->'hits' <> '[]'::jsonb)))
    AND NOT EXISTS (SELECT 1 FROM audit d WHERE d.action='screening.reviewed.v1'
                    AND d.inputs->>'source_event_id'=a.event_id::text)
"""


def screening_data(action, data):
    if action == "kyc.reviewed.v1":
        return unseal(data["id"], "result", data["result"])
    return data


def screening_item(event_id, action, recorded_at, tid, data):
    return screening_triage(event_id, action, recorded_at, tid, screening_data(action, data))


@app.get("/console/screening")
def screening_queue(_: str = Depends(analyst)):
    with psycopg.connect(DSN) as db:
        rows = db.execute(SCREENING_QUEUE + " ORDER BY a.event_id LIMIT 100").fetchall()
    return [screening_item(*row) for row in rows]


class ScreeningReview(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    source_event_id: int = Field(gt=0, le=2**63 - 1)
    disposition: Literal["escalate", "request_information", "resolved"]
    rationale: str = Field(min_length=10, max_length=2000, pattern=r"^[^\x00]+$")


@app.post("/console/screening")
def record_review(review: ScreeningReview, request: Request, name: str = Depends(analyst)):
    if BANK and BANK.roles[name] != "analyst":
        raise HTTPException(403, "Analyst role required")
    if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
        raise HTTPException(415, "application/json required")
    with psycopg.connect(DSN) as db:
        row = db.execute(SCREENING_QUEUE + " AND a.event_id=%s", (review.source_event_id,)).fetchone()
        if not row:
            raise HTTPException(409, "No pending screening exception for this event")
        payload = dict(review.model_dump(), analyst=name, agent_version="v1",
                       reference=screening_item(*row)["reference"])
        saved = db.execute("""INSERT INTO audit(actor,action,inputs,transaction_id)
            VALUES (%s,'screening.reviewed.v1',%s,%s) ON CONFLICT DO NOTHING RETURNING event_id""",
            (f"analyst:{name}", Jsonb(payload), row[3])).fetchone()
        if not saved:
            raise HTTPException(409, "Already reviewed")
    return payload


@app.get("/console/investigations/{transaction_id}")
def investigation(transaction_id: UUID, _: str = Depends(analyst)):
    from psycopg.rows import dict_row
    from investigation_packet import build_packet

    with psycopg.connect(DSN, row_factory=dict_row) as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        txn = db.execute("""SELECT t.*, c.customer, a.inputs AS alert FROM transactions t
            JOIN audit a ON a.transaction_id=t.id AND a.action='alerted.v1'
            LEFT JOIN cases c ON c.id=t.case_id WHERE t.id=%s""", (transaction_id,)).fetchone()
        if not txn:
            raise HTTPException(404, "No recorded alert")
        history = db.execute("""SELECT t.*, a.inputs AS alert, d.inputs->>'disposition' AS disposition
            FROM transactions t
            LEFT JOIN audit a ON a.transaction_id=t.id AND a.action='alerted.v1'
            LEFT JOIN audit d ON d.transaction_id=t.id AND d.action='analyst.decided.v1'
            WHERE t.account=%(account)s AND t.occurred_at < %(occurred_at)s
                AND t.occurred_at >= %(occurred_at)s - interval '90 days'
            ORDER BY t.occurred_at DESC, t.id DESC LIMIT 101""", txn).fetchall()
        peers = db.execute("""SELECT id, account FROM transactions
            WHERE counterparty=%(counterparty)s AND account<>%(account)s
                AND occurred_at < %(occurred_at)s AND occurred_at >= %(occurred_at)s - interval '90 days'
            ORDER BY occurred_at DESC, id DESC LIMIT 51""", txn).fetchall()
        parties = list(dict.fromkeys([txn["counterparty"], *[r["counterparty"] for r in history[:100]]]))[:8]
        neighbors = db.execute("""SELECT peer.* FROM unnest(%s::text[]) AS parties(name)
            CROSS JOIN LATERAL (SELECT id, account, counterparty, direction, occurred_at FROM transactions
                WHERE counterparty=parties.name AND account<>%s AND occurred_at < %s
                AND occurred_at >= %s - interval '90 days'
                ORDER BY occurred_at DESC, id DESC LIMIT 20) peer""",
            (parties, txn["account"], txn["occurred_at"], txn["occurred_at"])).fetchall()
    return build_packet(txn, history, peers, neighbors)


import os
from psycopg.rows import dict_row
from case_flow import CASES, advance, allowed
from review_gate import receipt, attest
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    # Never echo rejected identity fields, document text or credentials.
    return JSONResponse(status_code=422, content={"detail": "Invalid request. Check required fields and formats."})


@app.middleware("http")
async def private_responses(request, call_next):
    try:
        response = await call_next(request)
    except Exception:
        observe(500)
        raise
    observe(response.status_code)
    route = getattr(request.scope.get("route"), "path", "unknown")
    if response.status_code in {401, 403, 409, 413, 429} or response.status_code >= 500:
        security_log.warning("access.rejected route=%s status=%d", route, response.status_code)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


SUPERVISORS = {user.strip() for user in os.getenv("SUPERVISORS", "").split(",") if user.strip()}


if BANK:
    SUPERVISORS = {user for user, role in BANK.roles.items() if role == "supervisor"}


def directory():
    return BANK.roles if BANK else analysts()


@app.get("/console/cases")
def cases(name: str = Depends(analyst)):
    with psycopg.connect(DSN, row_factory=dict_row) as db:
        rows = db.execute(CASES + """ AND (%s OR a.inputs->>'analyst'=%s OR h.inputs->>'owner'=%s)
            AND coalesce(h.inputs->>'state','pending') <> 'approved'
            ORDER BY a.event_id LIMIT 100""", (name in SUPERVISORS, name, name)).fetchall()
    for row in rows:
        row["actions"] = allowed(row, name, SUPERVISORS)
        row["assignees"] = sorted(set(directory()) - SUPERVISORS - {name, row["owner"]}) if "assign" in row["actions"] else []
        if not row["assignees"] and "assign" in row["actions"]:
            row["actions"].remove("assign")
    return rows


def source_evidence(db, case):
    if case["screening_id"]:
        row = db.execute("""SELECT a.action, a.recorded_at, a.transaction_id,
                CASE WHEN a.action='kyc.reviewed.v1' THEN jsonb_build_object('id',k.id,'result',k.result) ELSE a.inputs END AS data
            FROM audit a LEFT JOIN kyc_applications k ON k.id::text=a.inputs->>'application_id'
            WHERE a.event_id=%s AND a.action IN ('kyc.reviewed.v1','payment.screened.v1')""",
            (int(case["screening_id"]),)).fetchone()
        if not row or not row["data"]:
            return []
        item = screening_item(case["screening_id"], row["action"], row["recorded_at"],
                                row["transaction_id"], row["data"])
        return item["evidence"] if item["reference"] == case["reference"] else []
    row = db.execute("""SELECT a.event_id,a.inputs,t.amount_cents,t.direction,t.channel,t.occurred_at,
                t.account,t.counterparty FROM audit a JOIN transactions t ON t.id=a.transaction_id
            WHERE a.action='alerted.v1' AND a.transaction_id=%s""", (case["transaction_id"],)).fetchone()
    if not row or not row["inputs"].get("rules"):
        return []
    import json
    return [f"Alert {row['event_id']} · {row['occurred_at']} · {row['direction']} · "
            f"{row['amount_cents'] // 100:,}.{row['amount_cents'] % 100:02d} USD · {row['channel']}",
            f"Account {row['account']} · Counterparty {row['counterparty']}",
            *[json.dumps(rule, sort_keys=True, ensure_ascii=False) for rule in row["inputs"]["rules"]]]


@app.get("/console/cases/{origin}")
def case_history(origin: int, name: str = Depends(analyst)):
    with psycopg.connect(DSN, row_factory=dict_row) as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        case = db.execute(CASES + " AND a.event_id=%s", (origin,)).fetchone()
        if not case or (name not in SUPERVISORS and name not in {case["author"], case["owner"]}):
            raise HTTPException(404, "Unknown case")
        events = db.execute("""SELECT recorded_at, inputs FROM audit WHERE action='case.transition.v1'
            AND inputs->>'origin'=%s ORDER BY event_id""", (str(origin),)).fetchall()
        evidence = source_evidence(db, case)
        case["evidence"] = evidence
        token = None
        if evidence and "approve" in allowed(case, name, SUPERVISORS):
            token = receipt(case, name, evidence)
    from relationship_review import note_entities
    from note_model import topic
    case["topic"] = topic(case["rationale"])
    case["entities"] = note_entities(case["rationale"])
    return dict(case=case, events=events, receipt=token)


class CaseAction(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    origin: int = Field(gt=0, le=2**63 - 1)
    version: int = Field(gt=0, le=2**63 - 1)
    action: Literal["approve", "return", "resubmit", "assign"]
    assignee: str | None = None
    revision: str | None = None
    evidence_receipt: str | None = Field(default=None, max_length=100)
    confirmed: bool = Field(default=False, strict=True)
    note: str = Field(min_length=10, max_length=2000, pattern=r"^[^\x00]+$")


@app.post("/console/cases")
def transition(change: CaseAction, request: Request, name: str = Depends(analyst)):
    if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
        raise HTTPException(415, "application/json required")
    with psycopg.connect(DSN, row_factory=dict_row) as db:
        case = db.execute(CASES + " AND a.event_id=%s", (change.origin,)).fetchone()
        if not case or case["version"] != str(change.version):
            raise HTTPException(409, "Case changed or unavailable. Reload before reviewing.")
        try:
            update = advance(case, name, SUPERVISORS, change.action, change.note, change.assignee, change.revision)
        except PermissionError as exc:
            raise HTTPException(403, str(exc))
        except ValueError as exc:
            raise HTTPException(409, str(exc))
        if change.action == "approve":
            try:
                update.update(attest(case, name, source_evidence(db, case),
                                     change.evidence_receipt, change.confirmed))
            except ValueError as exc:
                raise HTTPException(409, str(exc))
        if change.action == "assign" and (change.assignee not in directory() or change.assignee in SUPERVISORS):
            raise HTTPException(422, "Unknown analyst")
        saved = db.execute("""INSERT INTO audit(actor,action,inputs,transaction_id,case_id)
            VALUES (%s,'case.transition.v1',%s,%s,%s) ON CONFLICT DO NOTHING RETURNING event_id""",
            (f"analyst:{name}", Jsonb(update), case["transaction_id"], case["case_id"])).fetchone()
        if not saved:
            raise HTTPException(409, "Case changed. Reload before reviewing.")
    return update


class DocumentText(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=4096)


@app.post("/console/documents/{application_id}")
def compare_document(application_id: UUID, document: DocumentText, _: str = Depends(analyst)):
    from document_flow import document_workflow

    with psycopg.connect(DSN) as db:
        row = db.execute("SELECT application FROM kyc_applications WHERE id=%s",
                         (application_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Unknown application")
    try:
        return document_workflow(unseal(application_id, "application", row[0])["applicant"], document.text)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@app.post("/console/ocr")
async def read_page(request: Request, name: str = Depends(analyst)):
    from fastapi.concurrency import run_in_threadpool
    from local_ocr import extract_page, MAX_BYTES

    if name in SUPERVISORS:
        raise HTTPException(403, "Analyst role required")
    if request.headers.get("content-type") not in {"image/png", "image/jpeg"}:
        raise HTTPException(415, "PNG or JPEG required")
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > MAX_BYTES:
            raise HTTPException(413, "Maximum image size is 3 MiB")
        raw.extend(chunk)
    try:
        return {"text": await run_in_threadpool(extract_page, raw)}
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    except RuntimeError as exc:
        raise HTTPException(503, str(exc))


@app.get("/console/session")
def session(name: str = Depends(analyst)):
    return {"supervisor": name in SUPERVISORS, "private": BANK is not None}


@app.get("/console/incidents")
def incident_summary(name: str = Depends(analyst)):
    if name not in SUPERVISORS:
        raise HTTPException(403, "Supervisor required")
    return incidents.active()


@app.get("/console/metrics")
def review_metrics(name: str = Depends(analyst)):
    if name not in SUPERVISORS:
        raise HTTPException(403, "Supervisor required")
    with psycopg.connect(DSN, row_factory=dict_row) as db:
        return db.execute("""WITH cohort AS (
            SELECT a.event_id, a.recorded_at, min(h.recorded_at) FILTER (
                WHERE h.inputs->>'action'='approve') AS signed_at,
                bool_or(h.inputs->>'action'='return') AS returned
            FROM audit a LEFT JOIN audit h ON h.action='case.transition.v1'
                AND h.inputs->>'origin'=a.event_id::text
            WHERE a.action IN ('analyst.decided.v1','screening.reviewed.v1')
                AND a.recorded_at >= now() - interval '30 days'
            GROUP BY a.event_id, a.recorded_at
        ) SELECT count(*) AS submitted, count(signed_at) AS approved,
            count(*) FILTER (WHERE returned) AS returned,
            percentile_cont(0.5) WITHIN GROUP (
                ORDER BY extract(epoch FROM signed_at-recorded_at)::double precision / 60
            ) AS median_minutes FROM cohort""").fetchone()


@app.get("/console/control-report")
def control_report(name: str = Depends(analyst)):
    from control_report import REPORT_SQL

    if name not in SUPERVISORS:
        raise HTTPException(403, "Supervisor required")
    with psycopg.connect(DSN, row_factory=dict_row) as db:
        snapshot = db.execute(REPORT_SQL).fetchone()
    return dict(snapshot, pending=snapshot["submitted"] - snapshot["signed_off"],
                scope="Internal review monitoring only. No regulatory filing.")
