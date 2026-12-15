"""Versioned local key files for the synthetic pilot. Never log key material."""
import base64
import hashlib
import hmac
import json
import os
import re
from functools import lru_cache
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def decode(value):
    key = base64.b64decode(value, validate=True)
    if len(key) != 32:
        raise ValueError("Expected a 32-byte key")
    return key


class Ring:
    def __init__(self, bank, config):
        self.bank = bank
        if isinstance(config, bytes):
            if len(config) != 32:
                raise ValueError("Expected a 32-byte key")
            config = {"active": "legacy", "keys": {"legacy": base64.b64encode(config).decode()}}
        self.active = config["active"]
        if self.active not in config["keys"] or not all(re.fullmatch("[a-z0-9_-]{1,40}", k) for k in config["keys"]):
            raise ValueError("Invalid key version")
        self.keys = {k: AESGCM(decode(v)) for k, v in config["keys"].items()}

    def seal(self, identifier, purpose, value):
        version = self.active
        nonce = os.urandom(12)
        aad = f"v2:{self.bank}:{identifier}:{purpose}:{version}".encode()
        data = self.keys[version].encrypt(nonce, json.dumps(value, sort_keys=True).encode(), aad)
        return {"kid": version, "sealed_v2": base64.b64encode(nonce + data).decode()}

    def open(self, identifier, purpose, value):
        if "sealed_v2" in value:
            version = value["kid"]
            raw = base64.b64decode(value["sealed_v2"], validate=True)
            aad = f"v2:{self.bank}:{identifier}:{purpose}:{version}".encode()
        else:
            version = "legacy"
            raw = base64.b64decode(value["sealed_v1"], validate=True)
            aad = f"v1:{self.bank}:{identifier}:{purpose}".encode()
        return json.loads(self.keys[version].decrypt(raw[:12], raw[12:], aad))


def read_ring(path):
    raw = Path(path).read_text(encoding="utf8").strip()
    return json.loads(raw) if raw.startswith("{") else decode(raw)


class TransactionVault(Ring):
    def __init__(self, bank, config):
        super().__init__(bank, config)
        self.index = decode(config["index"])
        if any(decode(v) == self.index for v in config["keys"].values()):
            raise ValueError("Use a separate index key")

    def token(self, field, text):
        message = json.dumps([self.bank, field, text]).encode()
        return field + "_" + hmac.new(self.index, message, hashlib.sha256).hexdigest()

    def protect(self, row):
        public = {k: row[k] for k in ("id", "run_id", "case_id", "amount_cents", "direction", "channel", "occurred_at")}
        private = {field: row[field] for field in ("account", "counterparty")}
        public.update({field: self.token(field, value) for field, value in private.items()})
        return dict(public, protected=self.seal(row["id"], "payment", dict(private=private, public=public)))

    def reveal(self, row):
        payload = self.open(row["id"], "payment", row["protected"])
        if payload["public"] != {k: v for k, v in row.items() if k != "protected"}:
            raise ValueError("Payment metadata changed")
        return payload["private"]


@lru_cache
def payment_vault():
    if os.getenv("PAYMENT_PRIVACY", "demo") == "demo":
        return None
    if os.environ["PAYMENT_PRIVACY"] != "bank":
        raise ValueError("Unknown payment privacy mode")
    from managed_ring import deployment_ring
    return TransactionVault(os.environ["BANK_ID"], deployment_ring("/run/secrets/payment_key", "payment"))
