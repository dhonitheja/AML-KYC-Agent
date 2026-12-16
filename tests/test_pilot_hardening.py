import json
import re
import secrets
import sqlite3

import pytest
from fastapi.testclient import TestClient

from pilot import create_app, generate
from pilot_access import USERS, enroll


@pytest.fixture
def env(tmp_path):
    credentials = {user: secrets.token_urlsafe() for user in USERS}
    values = iter(p for p in credentials.values() for _ in range(2))
    enroll(tmp_path / "accounts", lambda _: next(values))
    app = create_app(tmp_path / "p.db", accounts=tmp_path / "accounts")
    return app, credentials, tmp_path / "p.db"


def login(c, credentials, user):
    r = c.post("/login", headers={"x-pilot-login": "1"}, json={"name": user, "password": credentials[user]})
    if r.status_code == 200:
        c.headers["x-pilot-token"] = re.search(r'pilotToken="([^"]+)"', c.get("/").text)[1]
    return r


def test_security_headers_on_page_and_api(env):
    app, credentials, _ = env
    c = TestClient(app)
    assert "frame-ancestors 'none'" in c.get("/").headers["content-security-policy"]  # sign-in page
    login(c, credentials, "analyst1")
    for response in (c.get("/"), c.get("/console/queue")):
        h = response.headers
        assert h["x-content-type-options"] == "nosniff" and h["referrer-policy"] == "no-referrer"
        assert "default-src 'none'" in h["content-security-policy"] and "connect-src 'self'" in h["content-security-policy"]


def test_lockout_is_per_account_and_audited(env):
    app, credentials, path = env
    attacker = TestClient(app)
    codes = [attacker.post("/login", headers={"x-pilot-login": "1"},
                           json={"name": "analyst2", "password": "bad%d" % i}).status_code for i in range(7)]
    assert codes == [401] * 5 + [429] * 2
    assert login(TestClient(app), credentials, "supervisor").status_code == 200   # others unaffected
    junk = TestClient(app).post("/login", headers={"x-pilot-login": "1"}, json={"name": "x\nforged-actor", "password": "p"})
    assert junk.status_code == 401
    with sqlite3.connect(path) as db:
        events = db.execute("SELECT actor,action FROM access_log ORDER BY seq").fetchall()
    assert events.count(("analyst2", "login.fail")) == 5 and ("analyst2", "login.locked") in events
    assert ("supervisor", "login.ok") in events and ("unknown", "login.fail") in events
    assert not any("forged" in actor for actor, _ in events)


def test_logout_audited(env):
    app, credentials, path = env
    c = TestClient(app)
    login(c, credentials, "analyst1")
    c.post("/logout")
    with sqlite3.connect(path) as db:
        assert ("analyst1", "logout") in db.execute("SELECT actor,action FROM access_log").fetchall()


def test_queue_ranks_by_score_and_reports_backlog(env):
    app, credentials, path = env
    with sqlite3.connect(path) as db:
        for rowid, (tid, score) in enumerate([("low", 61), ("high", 99), ("mid", 75)], start=1000):
            card = dict(transaction_id=tid, alert=dict(score=score))
            db.execute("INSERT INTO items VALUES (?,?,?,?,?)", (tid, "aml", json.dumps(card), None, "[]"))
    c = TestClient(app)
    login(c, credentials, "analyst1")
    queue = [q["transaction_id"] for q in c.get("/console/queue").json()]
    assert queue[:2] == ["high", "mid"] and queue[-1] == "low"   # seeded 65-point alert sits between
    backlog = c.get("/console/backlog").json()["aml"]
    assert backlog["pending"] == 4 and backlog["hidden"] == 0
    with sqlite3.connect(path) as db:
        for i in range(120):
            db.execute("INSERT INTO items VALUES (?,?,?,?,?)", (f"x{i}", "aml", json.dumps(dict(transaction_id=f"x{i}", alert=dict(score=60))), None, "[]"))
    assert c.get("/console/backlog").json()["aml"] == dict(pending=124, shown=100, hidden=24)
    assert len(c.get("/console/queue").json()) == 100


def test_lockout_flood_does_not_grow_audit_log(env):
    app, _, path = env
    c = TestClient(app)
    for i in range(200):
        c.post("/login", headers={"x-pilot-login": "1"}, json={"name": "analyst2", "password": "bad%d" % i})
    with sqlite3.connect(path) as db:
        events = [a for _, a in db.execute("SELECT actor,action FROM access_log WHERE actor='analyst2'")]
    assert events.count("login.fail") == 5 and events.count("login.locked") == 1
