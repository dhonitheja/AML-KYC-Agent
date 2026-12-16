"""Every look at a customer record and every chat question is logged, and the log cannot be rewritten."""
import json
import re
import secrets
import sqlite3

import pytest
from fastapi.testclient import TestClient

from llm import ModelError
from pilot import create_app, verify_access_log
from pilot_access import USERS, enroll
from pilot_chat import Chat


class Fake:
    def complete(self, system, user):
        return '{"facts":[0,1]}', "test"


@pytest.fixture
def env(tmp_path):
    credentials = {user: secrets.token_urlsafe() for user in USERS}
    values = iter(p for p in credentials.values() for _ in range(2))
    enroll(tmp_path / "accounts", lambda _: next(values))
    client = TestClient(create_app(tmp_path / "p.db", accounts=tmp_path / "accounts", chat=Chat(Fake())))
    client.post("/login", headers={"x-pilot-login": "1"}, json={"name": "analyst1", "password": credentials["analyst1"]})
    client.headers["x-pilot-token"] = re.search(r'pilotToken="([^"]+)"', client.get("/").text)[1]
    return client, tmp_path / "p.db", credentials


def rows(path):
    with sqlite3.connect(path) as db:
        return db.execute("SELECT actor,action,item,detail FROM access_log WHERE action NOT LIKE 'login.%' AND action!='logout' ORDER BY seq").fetchall()


def test_views_and_chat_are_logged_without_raw_question(env):
    c, path, _ = env
    key = c.get("/console/queue").json()[0]["transaction_id"]
    assert c.get(f"/console/investigations/{key}").status_code == 200
    assert c.get(f"/console/statements/{key}").status_code == 200
    assert c.post("/console/chat", json=dict(kind="aml", id=key, question="secret customer question", previous="")).status_code == 200
    logged = rows(path)
    assert [(a, b, i) for a, b, i, _ in logged] == [("analyst1", "view.investigation", key),
        ("analyst1", "view.statement", key), ("analyst1", "chat", key)]
    assert "secret customer question" not in json.dumps(logged)
    assert len(json.loads(logged[2][3])["question_sha256"]) == 64


def test_missing_record_is_not_logged_as_viewed(env):
    c, path, _ = env
    c.get("/console/investigations/00000000-0000-0000-0000-000000000000")
    assert rows(path) == []


def test_case_view_is_logged(env):
    c, path, _ = env
    key = c.get("/console/queue").json()[0]["transaction_id"]
    c.post("/console/decisions", json=dict(transaction_id=key, disposition="escalate", rationale="Verify source records."))
    assert c.get(f"/console/cases/{key}").status_code == 200
    assert ("analyst1", "view.case", key) in [(a, b, i) for a, b, i, _ in rows(path)]


@pytest.mark.parametrize("table", ["access_log", "payments", "items", "history", "chat_access"])
def test_records_cannot_be_updated_or_deleted(env, table):
    c, path, _ = env
    key = c.get("/console/queue").json()[0]["transaction_id"]
    c.get(f"/console/investigations/{key}")
    c.post("/console/chat", json=dict(kind="aml", id=key, question="why", previous=""))
    c.post("/console/decisions", json=dict(transaction_id=key, disposition="escalate", rationale="Verify source records."))
    with sqlite3.connect(path) as db:
        with pytest.raises(sqlite3.DatabaseError):
            db.execute(f"UPDATE {table} SET rowid=rowid")
        with pytest.raises(sqlite3.DatabaseError):
            db.execute(f"DELETE FROM {table}")


def test_reviews_cannot_be_deleted(env):
    c, path, _ = env
    key = c.get("/console/queue").json()[0]["transaction_id"]
    c.post("/console/decisions", json=dict(transaction_id=key, disposition="escalate", rationale="Verify source records."))
    with sqlite3.connect(path) as db, pytest.raises(sqlite3.DatabaseError):
        db.execute("DELETE FROM reviews")


def test_hash_chain_detects_tampering(env):
    c, path, _ = env
    key = c.get("/console/queue").json()[0]["transaction_id"]
    for _ in range(3):
        c.get(f"/console/investigations/{key}")
    with sqlite3.connect(path) as db:
        assert verify_access_log(db) is True
        db.execute("DROP TRIGGER access_no_update")   # an administrator with file access
        db.execute("UPDATE access_log SET actor='someone-else' WHERE seq=2")
        assert verify_access_log(db) is False


def test_report_exposes_chain_state(env):
    c, path, credentials = env
    c.post("/logout")
    c.post("/login", headers={"x-pilot-login": "1"}, json={"name": "supervisor", "password": credentials["supervisor"]})
    c.headers["x-pilot-token"] = re.search(r'pilotToken="([^"]+)"', c.get("/").text)[1]
    report = c.get("/console/control-report").json()
    assert report["access_log_intact"] is True and report["access_events"] >= 2
