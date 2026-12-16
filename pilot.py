"""Synthetic-only local pilot. The CLI defaults to local account sign-in."""
import json
import secrets
import sqlite3
import statistics
import uuid
from contextlib import closing
from datetime import datetime, timezone, timedelta
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from pilot_access import Access, enroll, sign_in
from pilot_chat import Chat
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.exceptions import RequestValidationError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from case_flow import advance, allowed
from investigation_packet import build_packet
from media_review import screen_media
from note_model import topic
from bank_gateway import normalize, synthetic_statement
from relationship_review import note_entities
from review_agents import aml_triage, screening_triage
from review_gate import attest, receipt
from rules import assess

ROOT = Path(__file__).parent
SUPERVISORS = {"supervisor"}
ROLES = SUPERVISORS | {"analyst1", "analyst2"}


def now():
    return datetime.now(timezone.utc).isoformat()


def generate(db, batch):
    if db.execute("SELECT 1 FROM batches WHERE id=?", (batch,)).fetchone():
        return False
    db.execute("INSERT INTO batches VALUES (?,?)", (batch, now()))
    run = uuid.UUID(batch)
    history = []
    start = datetime.now(timezone.utc) - timedelta(minutes=3)
    statement = synthetic_statement(batch, start)
    for i, row in enumerate(normalize(statement)):
        score = assess(row, i + 1, i + 1, history)
        db.execute("INSERT INTO payments VALUES (?,?,?,?)", (row["id"], batch, json.dumps(row), json.dumps(score)))
        if score["alert"]:
            card = dict(row, transaction_id=row["id"], alert=score, checks=aml_triage(score),
                        draft_event_id=None, skip_reason="Local rules only")
            packet = build_packet(dict(row, customer=statement["customer"], alert=score), history[::-1], [])
            evidence = [f"{row['direction']} {row['amount_cents']} cents · {row['counterparty']}"]
            evidence.extend(json.dumps(rule) for rule in score["rules"])
            db.execute("INSERT INTO items VALUES (?,?,?,?,?)", (row["id"], "aml", json.dumps(card),
                       json.dumps(packet), json.dumps(evidence)))
        history.append(row)
    app_id = str(uuid.uuid5(run, "application"))
    data = dict(application_id=app_id, screening=[], mismatches=[dict(field="owners", reason="Missing ownership records")],
                media=screen_media([dict(path="applicant", name="Larkspur Quay Imports LLC")]))
    card = screening_triage(app_id, "kyc.reviewed.v1", now(), None, data)
    db.execute("INSERT INTO items VALUES (?,?,?,?,?)", (app_id, "kyc", json.dumps(card), None, json.dumps(card["evidence"])))
    return True


def initialize(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
          PRAGMA journal_mode=WAL;
          CREATE TABLE IF NOT EXISTS batches(id TEXT PRIMARY KEY, created TEXT);
          CREATE TABLE IF NOT EXISTS chat_access(at TEXT DEFAULT CURRENT_TIMESTAMP,actor TEXT,item TEXT,model TEXT);
          CREATE TRIGGER IF NOT EXISTS protect_chat_update BEFORE UPDATE ON chat_access BEGIN SELECT RAISE(ABORT,'immutable'); END;
          CREATE TRIGGER IF NOT EXISTS protect_chat_delete BEFORE DELETE ON chat_access BEGIN SELECT RAISE(ABORT,'immutable'); END;
          CREATE TABLE IF NOT EXISTS payments(id TEXT PRIMARY KEY, batch TEXT, body TEXT, score TEXT);
          CREATE TABLE IF NOT EXISTS items(id TEXT PRIMARY KEY, kind TEXT, card TEXT, packet TEXT, evidence TEXT);
          CREATE TABLE IF NOT EXISTS reviews(id TEXT PRIMARY KEY, created TEXT, data TEXT);
          CREATE TABLE IF NOT EXISTS history(id TEXT, version INTEGER, at TEXT, data TEXT, PRIMARY KEY(id,version));
          CREATE TRIGGER IF NOT EXISTS no_change BEFORE UPDATE ON history BEGIN SELECT RAISE(ABORT,'immutable'); END;
          CREATE TRIGGER IF NOT EXISTS no_delete BEFORE DELETE ON history BEGIN SELECT RAISE(ABORT,'immutable'); END;
        """)
        generate(db, str(uuid.uuid5(uuid.NAMESPACE_URL, "local-pilot-seed")))


def visible(case, user):
    return user in SUPERVISORS or user in {case["owner"], case["author"]}


def report(db):
    dates = []
    timings = {"manual": [], "assisted": []}
    returned = screening = approved = exceptions = overdue = 0
    cutoff = datetime.now(timezone.utc)
    rows = db.execute("SELECT data FROM reviews WHERE created>=?", ((cutoff-timedelta(days=30)).isoformat(),)).fetchall()
    for (raw,) in rows:
        case = json.loads(raw)
        if "elapsed_seconds" in case:
            timings[case["review_mode"]].append(case["elapsed_seconds"])
        start = datetime.fromisoformat(case["recorded_at"])
        screening += bool(case["screening_id"])
        returned += bool(case.get("returned"))
        if case["state"] == "approved":
            approved += 1
            exceptions += not case.get("independent_review")
            dates.append((datetime.fromisoformat(case["signed_at"])-start).total_seconds()/60)
        elif cutoff - start > timedelta(hours=24):
            overdue += 1
    return dict(scope="SQLite simulation · fictional records", generated_at=now(),
                period_start=(cutoff-timedelta(days=30)).isoformat(), submitted=len(rows),
                approved=approved, signed_off=approved, returned=returned, pending=len(rows)-approved,
                screening=screening, aml=len(rows)-screening, pending_over_24h=overdue,
                signoff_exceptions=exceptions, median_minutes=statistics.median(dates) if dates else None,
                preparation={mode: dict(samples=len(values), median_seconds=statistics.median(values) if values else None)
                             for mode, values in timings.items()})


def handle(db, path, user, body):
    supervisor = user in SUPERVISORS
    if body is None:
        if path == "session":
            return dict(supervisor=supervisor, private=True, simulation=True, user=user)
        if path in {"metrics", "control-report", "incidents"}:
            if not supervisor:
                raise HTTPException(403)
            return [] if path == "incidents" else report(db)
        if path in {"queue", "screening"}:
            kind = "aml" if path == "queue" else "kyc"
            return [json.loads(r[0]) for r in db.execute("""SELECT card FROM items i
                    WHERE kind=? AND NOT EXISTS(SELECT 1 FROM reviews r WHERE r.id=i.id)
                    ORDER BY rowid DESC LIMIT 100""", (kind,))]
        if path.startswith("investigations/"):
            row = db.execute("SELECT packet FROM items WHERE id=? AND kind='aml'", (path.split("/")[1],)).fetchone()
            if row:
                return json.loads(row[0])
        if path.startswith("statements/"):
            key = str(uuid.UUID(path.removeprefix("statements/")))
            rows = db.execute("""SELECT p.body FROM payments p WHERE batch=(
                SELECT batch FROM payments WHERE id=?) ORDER BY p.rowid""", (key,)).fetchall()
            if rows:
                return [json.loads(r[0]) for r in rows]
        if path == "cases":
            cases = []
            for (raw,) in db.execute("SELECT data FROM reviews ORDER BY created"):
                case = json.loads(raw)
                if case["state"] != "approved" and visible(case, user):
                    case.update(actions=allowed(case, user, SUPERVISORS),
                                assignees=sorted(ROLES-SUPERVISORS-{case["owner"]}))
                    cases.append(case)
            return cases[:100]
    else:
        db.execute("BEGIN IMMEDIATE")
        if path == "generate" and not supervisor:
            return {"created": generate(db, str(uuid.UUID(body["batch"])))}
        if path in {"decisions", "screening"}:
            if supervisor:
                raise HTTPException(403)
            aml = path == "decisions"
            key = body["transaction_id" if aml else "source_event_id"]
            row = db.execute("SELECT card FROM items WHERE id=? AND kind=?", (key,"aml" if aml else "kyc")).fetchone()
            if not row:
                raise HTTPException(404)
            choice = body["disposition"]
            rationale = body["rationale"].strip()
            if choice not in {"escalate","request_information","close_no_action" if aml else "resolved"} or not 10 <= len(rationale) <= 2000:
                raise HTTPException(422, "Choose a disposition and enter 10–2000 characters.")
            case = dict(origin=key, reference=key, recorded_at=now(), author=user, owner=user, state="pending",
                        version="1", contributors=[], rationale=rationale, disposition=choice,
                        original_disposition=choice, screening_id=None if aml else key, transaction_id=key if aml else None,
                        counterparty=json.loads(row[0]).get("counterparty"))
            if "elapsed_seconds" in body:
                seconds = body["elapsed_seconds"]
                if (type(seconds) is not int or not 1 <= seconds <= 86400
                        or body.get("review_mode") not in ("manual", "assisted")):
                    raise HTTPException(422, "Invalid training measurement.")
                case.update(elapsed_seconds=seconds, review_mode=body["review_mode"])
            db.execute("INSERT INTO reviews VALUES (?,?,?)", (key,case["recorded_at"],json.dumps(case)))
            db.execute("INSERT INTO history VALUES (?,1,?,?)", (key,case["recorded_at"],json.dumps(case)))
            return case
    if (body is None and path.startswith("cases/")) or (body is not None and path == "cases"):
        key = path.split("/")[1] if body is None else body["origin"]
        row = db.execute("SELECT data,evidence FROM reviews JOIN items USING(id) WHERE id=?", (key,)).fetchone()
        if not row:
            raise HTTPException(404)
        case, evidence = map(json.loads, row)
        if not visible(case, user):
            raise HTTPException(404)
        if body is None:
            case.update(evidence=evidence, topic=topic(case["rationale"]), entities=note_entities(case["rationale"]))
            events = [dict(recorded_at=t, inputs=json.loads(v)) for t,v in db.execute(
                "SELECT at,data FROM history WHERE id=? AND version>1 ORDER BY version", (key,))]
            proof = receipt(case, user, evidence) if "approve" in allowed(case,user,SUPERVISORS) else None
            return dict(case=case,events=events,receipt=proof)
        if case["version"] != body["version"]:
            raise HTTPException(409, "Case version changed. Reload.")
        note = body["note"].strip()
        if not 10 <= len(note) <= 2000 or (body["action"] == "assign" and body.get("assignee") not in ROLES-SUPERVISORS):
            raise HTTPException(422)
        update = advance(case,user,SUPERVISORS,body["action"],note,body.get("assignee"),body.get("revision"))
        if update["state"] == "approved":
            update.update(attest(case,user,evidence,body.get("evidence_receipt"),body.get("confirmed")),signed_at=now())
        if update["state"] == "returned":
            case["returned"] = True
        version = int(case["version"])+1
        case.update(update,version=str(version),last_actor=user)
        db.execute("INSERT INTO history VALUES (?,?,?,?)", (key,version,now(),json.dumps(update)))
        db.execute("UPDATE reviews SET data=? WHERE id=?", (json.dumps(case),key))
        return update
    raise HTTPException(404)


def create_app(path, *, accounts=None, chat=None):
    access = Access(accounts) if accounts else None
    if chat and not access:
        raise ValueError("Local model requires signed-in mode")
    initialize(path)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1","localhost","testserver"])
    token = secrets.token_urlsafe(32)
    @app.exception_handler(RequestValidationError)
    async def invalid_input(request, error):
        return JSONResponse({"detail":"Invalid request."}, status_code=422)

    if access:
        access.mount(app)

    @app.get("/", response_class=HTMLResponse)
    @app.get("/console", response_class=HTMLResponse)
    def console(request: Request):
        identity = access.identity(request) if access else (None, token)
        if not identity:
            return sign_in()
        setup = (f'<script>window.pilotToken="{identity[1]}";'
                 f'window.pilotUser={json.dumps(identity[0])};window.localChat={json.dumps(chat.name if chat else None)};')
        html = (ROOT / "console.html").read_text(encoding="utf8")
        return HTMLResponse(html.replace("<script>", setup, 1),
                            headers={"Cache-Control":"no-store","X-Frame-Options":"DENY"})

    @app.api_route("/console/{route:path}", methods=["GET","POST"])
    def endpoint(route: str, request: Request, body: dict | None = None):
        identity = access.identity(request) if access else (request.headers.get("x-pilot-role"), token)
        if not identity:
            raise HTTPException(401)
        user, expected = identity
        if user not in ROLES or request.headers.get("x-pilot-token") != expected:
            raise HTTPException(403)
        if (request.method == "GET") != (body is None):
            raise HTTPException(400)
        try:
            with closing(sqlite3.connect(path)) as db, db:
                if route == "chat" and chat and body is not None:
                    result = chat.answer(db, user, body)
                    if access.identity(request) != identity:
                        raise HTTPException(401)
                else:
                    result = handle(db, route, user, body)
            return JSONResponse(result, headers={"Cache-Control":"no-store"})
        except sqlite3.IntegrityError:
            raise HTTPException(409,"Already recorded.")
        except PermissionError:
            raise HTTPException(403)
        except (KeyError, ValueError, TypeError, AttributeError):
            raise HTTPException(422,"Check fields and reopen evidence before approval.")
    return app


if __name__ == "__main__":
    import uvicorn
    import sys
    import threading
    import webbrowser
    import socket
    accounts = ROOT / "state" / "training-accounts.json"
    if "--enroll" in sys.argv:
        enroll(accounts)
        print("Training accounts created.")
        sys.exit(0)
    signed = "--simulate" not in sys.argv
    if not signed and any(flag in sys.argv for flag in ("--login","--ollama","--semantic")):
        raise SystemExit("Choose either sign-in or simulation.")
    if "--ollama" in sys.argv and "--semantic" in sys.argv:
        raise SystemExit("Choose one local model.")
    if signed and not accounts.exists():
        enroll(accounts)
    chat = Chat() if "--ollama" in sys.argv else None
    if "--semantic" in sys.argv:
        from semantic_chat import Semantic
        print("Loading local MiniLM model…", flush=True)
        chat = Chat(encoder=Semantic())
    server = create_app(ROOT / "state" / ("signed-pilot.sqlite3" if signed else "pilot.sqlite3"),
                        accounts=accounts if signed else None, chat=chat)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 8765))
        listener.listen()
        def check_startup():
            import http.client
            client = http.client.HTTPConnection("127.0.0.1", 8765, timeout=8)
            try:
                client.request("GET", "/")
                response = client.getresponse()
                if response.status == 200 and b"AML/KYC Pilot" in response.read():
                    print("Pilot ready at http://127.0.0.1:8765/", flush=True)
                    if "--open" in sys.argv:
                        webbrowser.open("http://127.0.0.1:8765/")
                else:
                    print("Pilot HTTP check failed", flush=True)
            except OSError:
                print("Pilot unreachable from startup check", flush=True)
            finally:
                client.close()
        threading.Timer(1, check_startup).start()
        uvicorn.Server(uvicorn.Config(server, access_log=False)).run(sockets=[listener])
