import re
import sqlite3
import uuid
from fastapi.testclient import TestClient

from pilot import create_app


def session(path):
    client = TestClient(create_app(path))
    html = client.get("/").text
    client.headers.update({"x-pilot-token": re.search(r'pilotToken="([^"]+)"', html)[1],
                           "x-pilot-role":"analyst1"})
    return client


def test_persistent_decision_and_dual_review(tmp_path):
    path = tmp_path / "pilot.db"
    c = session(path)
    tid = c.get("/console/queue").json()[0]["transaction_id"]
    assert c.get("/console/investigations/" + tid).json()["prior_count"] == 2
    body = dict(transaction_id=tid, disposition="escalate", rationale="Check the original invoice #ABC-432")
    assert c.post("/console/decisions",json=body).status_code == 200
    assert c.post("/console/decisions",json=body).status_code == 409
    c = session(path)
    assert not c.get("/console/queue").json()
    change = dict(origin=tid,version="1",action="approve",note="Reviewed the invoice records.")
    assert c.post("/console/cases",json=change).status_code == 403
    c.headers["x-pilot-role"]="supervisor"
    assert c.post("/console/cases",json=change).status_code == 422
    change.update(confirmed=True,evidence_receipt=c.get("/console/cases/"+tid).json()["receipt"])
    assert c.post("/console/cases",json=change).status_code == 200
    assert c.post("/console/cases",json=change).status_code == 409
    assert c.get("/console/control-report").json()["signed_off"] == 1
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT count(*) FROM history").fetchone()[0] == 2


def test_statement_scope_and_measurement(tmp_path):
    c = session(tmp_path / "bank.db")
    c.post("/console/generate", json={"batch":str(uuid.uuid4())}).raise_for_status()
    first, second = c.get("/console/queue").json()
    tid = first["transaction_id"]
    path = "/console/statements/" + tid
    rows = c.get(path).json()
    assert len(rows) == 3 and rows[-1]["id"] == tid
    assert {r["account"] for r in rows} == {first["account"]}
    assert first["account"] != second["account"]
    assert c.get("/console/statements/" + str(uuid.uuid4())).status_code == 404
    assert c.post(path, json={}).status_code == 404
    body = dict(transaction_id=tid, disposition="escalate", rationale="Verify the incoming payments",
                review_mode="assisted", elapsed_seconds=-1)
    assert c.post("/console/decisions", json=body).status_code == 422
    body["elapsed_seconds"] = 38
    c.post("/console/decisions", json=body).raise_for_status()
    assert c.get("/console/control-report").status_code == 403
    c.headers["x-pilot-role"] = "supervisor"
    stats = c.get("/console/control-report").json()["preparation"]
    assert stats["assisted"] == {"samples":1, "median_seconds":38}
    assert stats["manual"]["samples"] == 0
    c.headers.clear()
    assert c.get(path).status_code == 403


def test_batch_replay_and_screening(tmp_path):
    path = tmp_path / "pilot.db"
    c = session(path)
    batch = dict(batch=str(uuid.uuid4()))
    assert c.post("/console/generate",json=batch).json()["created"]
    assert not c.post("/console/generate",json=batch).json()["created"]
    assert len(c.get("/console/queue").json()) == 2
    screening = c.get("/console/screening").json()[0]
    body = dict(source_event_id=screening["event_id"],disposition="request_information",
                rationale="Please confirm ownership records.")
    assert c.post("/console/screening",json=body).status_code == 200
    assert c.post("/console/screening",json=body).status_code == 409
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT count(*) FROM payments").fetchone()[0] == 6
    c.headers.clear()
    assert c.get("/console/queue").status_code == 403


def test_synthetic_model_and_abstention():
    from note_model import topic
    assert topic("confirm beneficial ownership") == "Ownership"
    assert topic("invoice purpose") == "Payment purpose"
    assert topic("watchlist name") == "Identity screening"
    assert topic("source of incoming funds") == "Source of funds"
    assert topic("inconclusive") == "Unclassified"


def test_paired_metrics_reject_missing_observations():
    import pytest
    from evaluate_reviews import compare
    examples = [dict(case_id="sample", mode="manual", seconds=40, expected="clear", decision="escalate"),
                dict(case_id="sample", mode="assisted", seconds=30, expected="clear", decision="clear")]
    assert compare(examples)["manual"]["false_positive_rate"] == 1
    assert compare(examples)["manual"]["accuracy"] == 0
    assert compare(examples)["assisted"]["accuracy"] == 1
    assert compare(examples)["median_paired_seconds_saved"] == 10
    with pytest.raises(ValueError):
        compare(examples[:1])
