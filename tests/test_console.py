"""Phase 5 analyst console (FR-012). `analysts` is pure; the rest needs the running api + postgres.
Alerts are inserted directly as aml_worker (synthetic, fresh uuid4) so no Kafka consumer reacts to them."""
import base64
import json
import uuid
import urllib.error
import urllib.request

import psycopg
from psycopg.types.json import Jsonb

import api
from pipeline import DSN

ANALYST = ("analyst1", "synthetic-analyst-1")  # demo value from secrets/demo/analysts


def call(path, body=None, auth=ANALYST, content_type="application/json"):
    headers = {"Content-Type": content_type} if body is not None else {}
    if auth:
        headers["Authorization"] = "Basic " + base64.b64encode(":".join(auth).encode()).decode()
    data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode())
    req = urllib.request.Request(f"http://api:8000{path}", data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.load(r) if "json" in r.headers.get("content-type", "") else r.read()
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def make_alert():
    tid = uuid.uuid4()
    with psycopg.connect(DSN) as db:
        db.execute("""INSERT INTO transactions(id,run_id,account,counterparty,amount_cents,direction,channel,occurred_at)
            VALUES (%s,%s,%s,'Juniper Orchard Services',8090000,'debit','wire',now())""",
                   (tid, uuid.uuid4(), f"ACC-{tid.hex[:8]}"))
        db.execute("""INSERT INTO audit(actor,action,inputs,transaction_id) VALUES ('test','alerted.v1',%s,%s)""",
                   (Jsonb({"transaction_id": str(tid), "score": 65, "alert": True,
                           "rules": [{"rule": "rapid_pass_through", "points": 65, "evidence": {}}]}), tid))
    return str(tid)


def test_analysts_file_parsing(tmp_path):
    f = tmp_path / "analysts"
    f.write_text("alice:pw:with:colons\nBad Name:x\nempty:\nnoseparator\n")
    assert api.analysts.__wrapped__(str(f)) == {"alice": "pw:with:colons"}
    assert api.analysts.__wrapped__(str(tmp_path / "missing")) == {}


def test_console_requires_valid_credentials():
    for path in ("/console", "/console/queue"):
        assert call(path, auth=None)[0] == 401
        assert call(path, auth=("analyst1", "wrong"))[0] == 401
        assert call(path, auth=("nobody", "synthetic-analyst-1"))[0] == 401
    status, page = call("/console")
    assert status == 200 and b"Alert queue" in page


def test_decision_recorded_once_with_analyst_identity():
    tid = make_alert()
    status, queue = call("/console/queue")
    assert status == 200
    item, = [a for a in queue if a["transaction_id"] == tid]
    assert item["draft"] is None and item["alert"]["score"] == 65

    def txn():
        with psycopg.connect(DSN) as db:
            return db.execute("SELECT * FROM transactions WHERE id=%s", (tid,)).fetchone()
    before = txn()
    body = {"transaction_id": tid, "disposition": "escalate", "rationale": "Funds out within a day of large credits.",
            "draft_event_id": item["draft_event_id"]}
    status, rec = call("/console/decisions", body)
    assert status == 200 and rec["analyst"] == "analyst1" and rec["draft_event_id"] is None
    assert call("/console/decisions", body)[0] == 409  # identical replay
    assert call("/console/decisions", dict(body, disposition="close_no_action"), auth=("analyst2", "synthetic-analyst-2"))[0] == 409
    assert txn() == before  # recommend-only: the transaction is untouched

    with psycopg.connect(DSN) as db:
        rows = db.execute("SELECT actor, inputs FROM audit WHERE action='analyst.decided.v1' AND transaction_id=%s",
                          (tid,)).fetchall()
    assert rows == [("analyst:analyst1", rec)]
    assert tid not in {a["transaction_id"] for a in call("/console/queue")[1]}  # worklist drops decided alerts


def test_decision_rejects_bad_input():
    tid = make_alert()
    ok = {"transaction_id": tid, "disposition": "escalate", "rationale": "Ten or more characters.", "draft_event_id": None}
    other = make_alert()
    with psycopg.connect(DSN) as db:  # any real event id that is not this alert's draft
        foreign = db.execute("SELECT event_id FROM audit WHERE transaction_id=%s", (other,)).fetchone()[0]
    assert call("/console/decisions", dict(ok, draft_event_id=foreign))[0] == 422
    assert call("/console/decisions", dict(ok, draft_event_id=add_draft(other)))[0] == 422  # a real draft, not ours
    assert call("/console/decisions", {k: v for k, v in ok.items() if k != "draft_event_id"})[0] == 422
    assert call("/console/decisions", dict(ok, transaction_id=str(uuid.uuid4())))[0] == 404
    assert call("/console/decisions", dict(ok, disposition="clear"))[0] == 422
    assert call("/console/decisions", dict(ok, rationale="short"))[0] == 422
    assert call("/console/decisions", dict(ok, analyst="analyst2"))[0] == 422  # identity comes from auth only
    assert call("/console/decisions", json.dumps(ok).encode(), content_type="text/plain")[0] in (415, 422)
    assert call("/console/decisions", ok, auth=None)[0] == 401
    with psycopg.connect(DSN) as db:
        assert db.execute("SELECT count(*) FROM audit WHERE action='analyst.decided.v1' AND transaction_id=%s",
                          (tid,)).fetchone()[0] == 0


ADMIN_DSN = "postgresql://postgres:synthetic-demo@postgres/aml"  # same demo superuser as test_investigator


def add_draft(tid):
    with psycopg.connect(ADMIN_DSN) as db:
        db.execute("SET ROLE aml_investigator")  # the guard trigger only lets this role write drafts
        db.execute("""INSERT INTO audit(actor,action,inputs,transaction_id,model_version)
            VALUES ('investigator-v1','investigation.drafted.v1',%s,%s,'stub-v1')""",
            (Jsonb({"alert_key": tid, "draft": {"summary": "Synthetic draft.",
                                                 "recommendation": "escalate_for_review"}}), tid))
        db.execute("RESET ROLE")  # aml_investigator cannot SELECT audit, so read the id back as admin
        return db.execute("SELECT event_id FROM audit WHERE action='investigation.drafted.v1' AND transaction_id=%s",
                          (tid,)).fetchone()[0]


def test_decision_records_the_draft_the_analyst_saw():
    shown, late = make_alert(), make_alert()
    draft_id = add_draft(shown)
    item, = [a for a in call("/console/queue")[1] if a["transaction_id"] == shown]
    assert item["draft_event_id"] == draft_id and item["draft"]["summary"] == "Synthetic draft."
    body = {"disposition": "close_no_action", "rationale": "Reviewed draft and evidence."}
    status, rec = call("/console/decisions", dict(body, transaction_id=shown, draft_event_id=draft_id))
    assert status == 200 and rec["draft_event_id"] == draft_id

    # The page loaded before the investigator wrote a draft: the decision keeps null, not the newer draft.
    add_draft(late)
    status, rec = call("/console/decisions", dict(body, transaction_id=late, draft_event_id=None))
    assert status == 200 and rec["draft_event_id"] is None


def test_screening_review_replay_and_audit():
    path = "/console/screening"
    assert call(path, auth=None)[0] == 401
    identity = dict(name="Juniper Orchard Services", id_number="DEMO-002", address="1 Example Road")
    app = dict(application_id=str(uuid.uuid4()), kind="business", applicant=identity, documents=[identity])
    for _ in range(2):
        assert call("/onboarding", app)[1]["requires_review"]
    item, = [row for row in call(path)[1] if row["reference"] == app["application_id"]]
    assert "ownership" in item["checks"][0]
    body = dict(source_event_id=item["event_id"], disposition="request_information",
                rationale="Ownership records missing from the application.")
    assert call(path, body, auth=None)[0] == 401
    assert call(path, dict(body, analyst="someone"))[0] == 422
    assert call(path, body)[0] == 200
    assert call(path, body)[0] == 409
    assert all(row["event_id"] != item["event_id"] for row in call(path)[1])
    with psycopg.connect(DSN) as db:
        rows = db.execute("""SELECT actor, inputs->>'reference' FROM audit
            WHERE action='screening.reviewed.v1' AND inputs->>'source_event_id'=%s""",
            (item["event_id"],)).fetchall()
        assert rows == [("analyst:analyst1", app["application_id"])]
        assert db.execute("SELECT result FROM kyc_applications WHERE id=%s",
                          (app["application_id"],)).fetchone()[0]["requires_review"]


def test_investigation_scope_and_authentication():
    tid = make_alert()
    path = "/console/investigations/" + tid
    assert call(path, auth=None)[0] == 401
    assert call("/console/investigations/" + str(uuid.uuid4()))[0] == 404
    with psycopg.connect(DSN) as db:
        for days in (-91, -1, 1):
            db.execute("""INSERT INTO transactions(id,run_id,account,counterparty,amount_cents,direction,channel,occurred_at)
                SELECT %s,run_id,account,counterparty,101,'credit',channel,occurred_at + %s * interval '1 day'
                FROM transactions WHERE id=%s""", (uuid.uuid4(), days, tid))
    status, packet = call(path)
    assert status == 200 and packet["prior_count"] == 1
    assert packet["credits"] == 101 and tid in packet["narrative"]


def test_case_review_replay_and_separation():
    supervisor = ("supervisor", "synthetic-supervisor")
    tid = make_alert()
    path = "/console/cases"
    assert call(path, auth=None)[0] == 401
    with psycopg.connect(DSN) as db:
        before = db.execute("SELECT * FROM transactions WHERE id=%s", (tid,)).fetchone()
    assert call("/console/decisions", dict(transaction_id=tid, disposition="escalate",
                rationale="Review the transfer source.", draft_event_id=None))[0] == 200
    with psycopg.connect(DSN) as db:
        origin = db.execute("SELECT event_id FROM audit WHERE transaction_id=%s AND action='analyst.decided.v1'",
                            (tid,)).fetchone()[0]
    detail = f"{path}/{origin}"
    body = dict(origin=origin, version=origin, action="approve", note="Reviewed supporting evidence.")
    assert call(detail, auth=("analyst2", "synthetic-analyst-2"))[0] == 404
    assert call(detail)[1]["receipt"] is None
    assert call(path, body)[0] == 403
    for action, auth in [("return", supervisor), ("resubmit", ANALYST), ("approve", supervisor)]:
        snapshot = call(detail, auth=auth)[1]
        body.update(action=action, version=snapshot["case"]["version"])
        if action == "resubmit":
            body["revision"] = "request_information"
        if action == "approve":
            body.pop("revision")
            assert snapshot["case"]["disposition"] == "request_information"
            assert call(path, body, auth=auth)[0] == 409
            body.update(evidence_receipt=snapshot["receipt"], confirmed=True)
        assert call(path, body, auth=auth)[0] == 200
        assert call(path, body, auth=auth)[0] == 409
    result = call(detail)[1]
    assert result["case"]["state"] == "approved"
    assert result["events"][-1]["inputs"]["independent_review"]
    assert "evidence_receipt" not in result["events"][-1]["inputs"]
    assert [e["inputs"]["action"] for e in result["events"]] == ["return", "resubmit", "approve"]
    with psycopg.connect(DSN) as db:
        assert db.execute("SELECT * FROM transactions WHERE id=%s", (tid,)).fetchone() == before
        assert db.execute("SELECT count(*) FROM audit WHERE action='case.transition.v1' AND transaction_id=%s",
                          (tid,)).fetchone()[0] == 3


def test_kyc_document_graph():
    identity = dict(name="Example Ltd", id_number="DEMO-001", address="1 Example Road")
    app = dict(application_id=str(uuid.uuid4()), kind="business", applicant=identity, documents=[identity])
    assert call("/onboarding", app)[0] == 200
    path = "/console/documents/" + app["application_id"]
    body = dict(text="Name: Example Ltd\nID number: DEMO-001\nAddress: 2 Example Road")
    assert call(path, body, auth=None)[0] == 401
    status, result = call(path, body)
    assert status == 200 and result["engine"] == "langgraph"
    assert "address" in result["next_step"] and "DEMO-001" not in str(result)


def test_sensitive_routes_require_auth_and_redact_invalid_input():
    assert call("/alerts", auth=None)[0] == 401
    assert call("/scores/" + str(uuid.uuid4()), auth=None)[0] == 401
    assert call("/onboarding", {"applicant": "DEMO-PRIVATE"}, auth=None)[0] == 401
    status, result = call("/onboarding", {"applicant": "DEMO-PRIVATE"})
    assert status == 422 and "DEMO-PRIVATE" not in str(result)


def test_metrics_restricted_to_supervisor():
    assert call("/console/metrics")[0] == 403
    status, result = call("/console/metrics", auth=("supervisor", "synthetic-supervisor"))
    assert status == 200
    assert set(result) == {"approved", "returned", "submitted", "median_minutes"}
    assert result["approved"] <= result["submitted"]


def test_ocr_synthetic_page():
    from io import BytesIO
    from PIL import Image, ImageDraw, ImageFont
    image = Image.new("RGB", (900, 180), "white")
    ImageDraw.Draw(image).text((24, 40), "Name: Example", fill="black", font=ImageFont.load_default(size=56))
    buf = BytesIO()
    image.save(buf, format="PNG")
    assert call("/console/ocr", buf.getvalue(), auth=None, content_type="image/png")[0] == 401
    status, result = call("/console/ocr", buf.getvalue(), content_type="image/png")
    assert status == 200 and "example" in result["text"].lower()


def test_supervisor_report_access_and_totals():
    assert call("/console/control-report", auth=None)[0] == 401
    assert call("/console/control-report")[0] == 403
    status, snapshot = call("/console/control-report", auth=("supervisor", "synthetic-supervisor"))
    assert status == 200
    assert snapshot["submitted"] == snapshot["aml"] + snapshot["screening"]
    assert snapshot["pending"] + snapshot["signed_off"] == snapshot["submitted"]
    assert snapshot["signoff_exceptions"] <= snapshot["signed_off"]


def test_media_only_exception_replay():
    identity = dict(name="Larkspur Quay Imports LLC", id_number="EXAMPLE-1", address="1 Sample Ave")
    owner = dict(identity=dict(identity, name="Example Holdings"))
    record = dict(application_id=str(uuid.uuid4()), kind="business",
                  applicant=identity, documents=[identity], owners=[owner])
    status, result = call("/onboarding", record)
    assert status == 200 and result["requires_review"]
    assert len(result["media"]) == 2 and not result["mismatches"]
    assert call("/onboarding", record)[1] == result
    with psycopg.connect(DSN) as db:
        rows = db.execute("""SELECT inputs FROM audit WHERE action='kyc.reviewed.v1'
                              AND inputs->>'application_id'=%s""", (record["application_id"],)).fetchall()
        assert len(rows) == 1 and "media" not in rows[0][0]
