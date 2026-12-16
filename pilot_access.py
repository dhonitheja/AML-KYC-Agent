"""Loopback training accounts. Never accept a browser-selected role in signed-in mode."""
import hashlib
import json
import secrets
import threading
import time
from getpass import getpass

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse

COOKIE = "pilot_session"
HARDENING = {"Cache-Control": "no-store", "X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff",
             "Referrer-Policy": "no-referrer",
             "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                                        "connect-src 'self'; img-src 'self' data: blob:; base-uri 'none'; "
                                        "form-action 'self'; frame-ancestors 'none'"}
USERS = ("analyst1", "analyst2", "supervisor")


def digest(password, salt):
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=32768, r=8, p=1,
                          maxmem=64 * 1024 * 1024).hex()


def enroll(path, prompt=getpass):
    if path.exists():
        raise SystemExit("Accounts already configured.")
    records = {}
    for name in USERS:
        password = prompt(f"Create a unique training password for {name} (14-128 characters): ")
        if not 14 <= len(password) <= 128 or password != prompt("Confirm password: "):
            raise SystemExit("Invalid length or confirmation. No accounts saved.")
        if any(digest(password, salt) == value for salt, value in records.values()):
            raise SystemExit("Use different passwords. No accounts saved.")
        salt = secrets.token_hex(16)
        records[name] = [salt, digest(password, salt)]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf8") as stream:
        json.dump(records, stream)


class Access:
    def __init__(self, path, audit=None):
        self.audit = audit or (lambda actor, action: None)
        self.accounts = json.loads(path.read_text(encoding="utf8"))
        if set(self.accounts) != set(USERS):
            raise ValueError("Invalid training directory")
        self.sessions = {}
        self.failures = {}
        self.lock_logged = set()  # one audit row per lockout, not one per blocked attempt
        self.lock = threading.Lock()

    def identity(self, request):
        key = request.cookies.get(COOKIE, "")
        with self.lock:
            session = self.sessions.get(key)
            if session and session[2] > time.monotonic():
                return session[:2]
            self.sessions.pop(key, None)
        return None

    def mount(self, app):
        @app.post("/login")
        def login(request: Request, body: dict):
            if request.headers.get("x-pilot-login") != "1":
                raise HTTPException(403)
            name, password = body.get("name"), body.get("password")
            if not isinstance(name, str) or not isinstance(password, str) or len(password) > 128:
                raise HTTPException(401)
            bucket = name if name in self.accounts else "unknown"  # never log or key on attacker-chosen text
            with self.lock:
                now = time.monotonic()
                recent = [t for t in self.failures.get(bucket, []) if now-t < 60]
                self.failures[bucket] = recent
                if len(recent) >= 5:
                    if bucket not in self.lock_logged:
                        self.audit(bucket, "login.locked")
                        self.lock_logged.add(bucket)
                    raise HTTPException(429)
                self.lock_logged.discard(bucket)
                salt, expected = self.accounts.get(name, self.accounts["analyst1"])
                if not secrets.compare_digest(digest(password, salt), expected) or name not in self.accounts:
                    recent.append(now)
                    self.audit(bucket, "login.fail")
                    raise HTTPException(401)
                self.failures.pop(bucket, None)
                self.sessions = {k:v for k,v in self.sessions.items() if v[2] > now and v[0] != name}
                self.sessions.pop(request.cookies.get(COOKIE), None)
                key = secrets.token_urlsafe(32)
                self.sessions[key] = (name, secrets.token_urlsafe(32), now + 1800)
                self.audit(name, "login.ok")
            result = JSONResponse({"ok":True}, headers={"Cache-Control":"no-store"})
            result.set_cookie(COOKIE, key, max_age=1800, httponly=True, samesite="strict")
            return result

        @app.post("/logout")
        def logout(request: Request):
            identity = self.identity(request)
            if not identity or request.headers.get("x-pilot-token") != identity[1]:
                raise HTTPException(403)
            with self.lock:
                self.sessions.pop(request.cookies.get(COOKIE), None)
            self.audit(identity[0], "logout")
            response = JSONResponse({"ok":True})
            response.delete_cookie(COOKIE)
            return response


def sign_in():
    return HTMLResponse("""<!doctype html><html lang="en"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>AML/KYC Pilot · Sign in</title>
    <style>body{background:#eef5f6;font:16px system-ui;color:#103544;margin:16px}
    main{max-width:380px;margin:10vh auto;background:white;padding:30px;border-radius:18px}
    input,button{font:inherit;display:block;margin:8px 0 20px;padding:12px;width:100%;box-sizing:border-box;
    border:1px solid #adc3c4;border-radius:8px}button{background:#075e58;color:white;cursor:pointer}</style>
    <main><b>AML/KYC Pilot</b><h1>Sign in</h1><p>Local training · Fictional records only</p>
    <form method="post"><label>Username<input id="user" autocomplete="username" required></label>
    <label>Password<input id="pw" type="password" autocomplete="current-password" required maxlength="128"></label>
    <button>Open workbench</button><p role="alert"></p></form></main>
    <script>document.querySelector("form").onsubmit=async event=>{
      event.preventDefault();
      const pw=document.querySelector("#pw"), status=document.querySelector("[role=alert]");
      try {
        const response=await fetch("/login",{method:"POST",headers:{"Content-Type":"application/json","X-Pilot-Login":"1"},
          body:JSON.stringify({name:document.querySelector("#user").value,password:pw.value})});
        if(response.ok) location.replace("/");
        else status.textContent=response.status===429?"Wait one minute and retry.":"Sign-in failed.";
      } catch {status.textContent="Pilot unavailable."} finally {pw.value=""}
    };</script></html>""", headers=HARDENING)
