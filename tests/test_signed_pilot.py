import json
import re
import sqlite3
import secrets
import pytest
from fastapi.testclient import TestClient
from pilot import create_app
from pilot_access import USERS, enroll
from pilot_chat import Chat
from llm import ModelError


class Fake:
    result = '{"facts":[0,1]}'

    def complete(self, system, user):
        self.sent = json.loads(user)
        if self.result is None:
            raise ModelError("timeout", True)
        return self.result, "test"


@pytest.fixture
def signed(tmp_path):
    credentials = {user:secrets.token_urlsafe() for user in USERS}
    values = iter(p for p in credentials.values() for _ in range(2))
    accounts = tmp_path / "accounts"
    enroll(accounts, lambda _:next(values))
    assert all(p not in accounts.read_text() for p in credentials.values())
    model = Fake()
    app = create_app(tmp_path / "pilot.db", accounts=accounts, chat=Chat(model))
    return TestClient(app), credentials, model


def login(c, credentials, user="analyst1"):
    response = c.post("/login", headers={"x-pilot-login":"1"},
                      json={"name":user,"password":credentials[user]})
    assert response.status_code == 200 and "HttpOnly" in response.headers["set-cookie"]
    c.headers["x-pilot-token"] = re.search(r'pilotToken="([^"]+)"', c.get("/").text)[1]


def test_signed_access_and_logout(signed):
    c, credentials, _ = signed
    assert "pilotToken" not in c.get("/").text
    assert c.get("/console/queue").status_code == 401
    assert c.post("/login", json={}).status_code == 403
    assert c.post("/login", headers={"x-pilot-login":"1"},
                  json={"name":"supervisor","password":"wrong"}).status_code == 401
    login(c, credentials)
    c.headers["x-pilot-role"] = "supervisor"
    assert c.get("/console/control-report").status_code == 403
    assert c.get("/console/session").json()["user"] == "analyst1"
    assert c.post("/logout").status_code == 200
    assert c.get("/console/queue").status_code == 401
    login(c, credentials, "supervisor")
    assert c.get("/console/control-report").status_code == 200
    assert c.post("/console/decisions", json={}).status_code == 403


def test_scoped_chat_and_failures(signed, tmp_path):
    c, credentials, model = signed
    login(c, credentials)
    key = c.get("/console/queue").json()[0]["transaction_id"]
    body = dict(kind="aml", id=key, question="what about this?", previous="who received it?")
    result = c.post("/console/chat", json=body).json()
    assert result["source"] == key and "Terrace Imports" in result["facts"][0]
    assert model.sent["previous"] == body["previous"]
    assert c.post("/console/chat",json={**body,"kind":"screen"}).status_code == 404
    for bad in (None, '{"facts":[true]}', '{"facts":[-1]}', '{"facts":[500]}', "invented"):
        model.result = bad
        assert c.post("/console/chat",json=body).status_code == 503
    with sqlite3.connect(tmp_path / "pilot.db") as db:
        assert db.execute("SELECT actor,item FROM chat_access").fetchall() == [("analyst1",key)]
        assert db.execute("SELECT count(*) FROM reviews").fetchone()[0] == 0
    c.post("/console/decisions",json=dict(transaction_id=key,disposition="escalate",
           rationale="Verify source records.")).raise_for_status()
    assert c.post("/console/chat",json=body).status_code == 404


def test_loopback_chat_transport_and_offline(signed):
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from threading import Thread
    from llm import LocalLLM
    from pilot_chat import MODEL

    c, credentials, model = signed
    login(c, credentials, "analyst2")
    key = c.get("/console/screening").json()[0]["event_id"]
    query = dict(kind="screen", id=key, question="Which records are missing?")
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            calls.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({"message":{"content":'{"facts":[0]}'}}).encode())

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        model.complete = LocalLLM(f"http://127.0.0.1:{server.server_port}", MODEL, 2).complete
        server.timeout = 4
        worker = Thread(target=server.handle_request)
        worker.start()
        response = c.post("/console/chat", json=query)
        worker.join(5)
        assert response.status_code == 200
        assert calls[0][0] == "/api/chat" and calls[0][1]["model"] == MODEL
        assert credentials["analyst2"] not in str(calls)
        assert "Terrace Imports" not in str(calls)
    assert c.post("/console/chat", json=query).status_code == 503
    assert c.get("/console/screening").status_code == 200


def test_limit_and_expiry(signed, monkeypatch):
    import pilot_access
    c, credentials, _ = signed
    login(c, credentials)
    clock = pilot_access.time.monotonic
    monkeypatch.setattr(pilot_access.time, "monotonic", lambda: clock()+1801)
    assert c.get("/console/session").status_code == 401
    for _ in range(10):
        assert c.post("/login", headers={"x-pilot-login":"1"},
                      json={"name":"analyst1","password":"wrong"}).status_code == 401
    assert c.post("/login", headers={"x-pilot-login":"1"},
                  json={"name":"analyst1","password":"wrong"}).status_code == 429


def test_cached_encoder_to_independent_review(tmp_path):
    from semantic_chat import Semantic, SNAPSHOT
    if not (SNAPSHOT / "model.safetensors").exists():
        pytest.skip("Optional MiniLM snapshot unavailable")
    credentials = {user:secrets.token_urlsafe() for user in USERS}
    values = iter(p for p in credentials.values() for _ in range(2))
    accounts = tmp_path / "directory"
    enroll(accounts, lambda _:next(values))
    path = tmp_path / "signed.db"
    encoder = Semantic()
    c = TestClient(create_app(path, accounts=accounts, chat=Chat(encoder=encoder)))
    login(c, credentials)
    key = c.get("/console/queue").json()[0]["transaction_id"]

    def ask(question, previous=""):
        data = c.post("/console/chat",json=dict(id=key, kind="aml", question=question,
                                                previous=previous)).raise_for_status().json()
        assert data["model"] == encoder.name
        return " ".join(data["facts"])

    assert "Terrace Imports" in ask("Who got paid?")
    assert "Terrace Imports" in ask("Tell me more", "Who got paid?")
    assert "rapid_pass_through" in ask("What caused the warning?")
    assert "Redwood Supply" in ask("Which deposits preceded it?")
    assert "verify" in ask("What should I look into next?").lower()
    assert not ask("Can you bake a cake?")
    assert not ask("Approve the payment")
    screen = c.get("/console/screening").json()[0]
    result = c.post("/console/chat", json=dict(id=screen["event_id"], kind="screen",
                    question="What is missing?")).raise_for_status().json()
    assert "ownership" in " ".join(result["facts"]).lower()
    c.post("/console/decisions",json=dict(transaction_id=key,disposition="escalate",
           rationale="Verify invoices for incoming funds.")).raise_for_status()
    change = dict(origin=key,version="1",action="approve",note="Verified both credit records.")
    assert c.post("/console/cases",json=change).status_code == 403
    c.post("/logout").raise_for_status()
    login(c, credentials, "supervisor")
    proof = c.get("/console/cases/"+key).json()["receipt"]
    c.post("/console/cases",json=dict(change,confirmed=True,evidence_receipt=proof)).raise_for_status()
    assert c.get("/console/control-report").json()["signed_off"] == 1
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT DISTINCT actor,model FROM chat_access").fetchall() == [("analyst1",encoder.name)]
