"""One bank per deployment. Only the trusted gateway signs access tokens."""
import json
import os
import re
from pathlib import Path

import jwt
from cryptography.hazmat.primitives.serialization import load_pem_public_key
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from keyring_local import Ring
from managed_ring import deployment_ring


class Bank(Ring):
    def __init__(self, bank, issuer, audience, public_key, directory, key):
        if not re.fullmatch(r"[a-z0-9-]{1,48}", bank) or not issuer.startswith("https://") or not audience:
            raise ValueError("Missing bank identity settings")
        self.bank, self.issuer, self.audience = bank, issuer, audience
        self.public_key = load_pem_public_key(public_key)
        if not isinstance(self.public_key, RSAPublicKey) or self.public_key.key_size < 2048:
            raise ValueError("Expected an RSA public key of at least 2048 bits")
        self.directory = directory
        self.roles = {}
        for subject, record in directory.items():
            name, role = record["name"], record["role"]
            if (not subject or not re.fullmatch(r"[a-z0-9_.-]{1,64}", name)
                    or name in self.roles or role not in {"analyst", "supervisor"}):
                raise ValueError("Invalid or duplicate bank identity")
            self.roles[name] = role
        if set(self.roles.values()) != {"analyst", "supervisor"}:
            raise ValueError("Independent reviewer and analyst required")
        super().__init__(bank, key)

    def authenticate(self, token):
        claims = jwt.decode(token, self.public_key, algorithms=["RS256"], issuer=self.issuer,
                            audience=self.audience, options={"strict_aud": True, "require": [
                                "iss", "aud", "exp", "iat", "sub", "bank_id", "amr", "auth_time"]})
        if (claims["bank_id"] != self.bank or not isinstance(claims["amr"], list)
                or "mfa" not in claims["amr"] or claims["sub"] not in self.directory
                or any(type(claims[k]) is not int for k in ("exp", "iat", "auth_time"))
                or not 0 < claims["exp"] - claims["iat"] <= 900
                or not 0 <= claims["iat"] - claims["auth_time"] <= 3600):
            raise ValueError("Identity policy failed")
        return self.directory[claims["sub"]]["name"]


def configured_bank():
    mode = os.getenv("AUTH_MODE", "demo")
    if mode == "demo":
        return None
    if mode != "bank":
        raise ValueError("Unknown authentication mode")
    secrets = Path("/run/secrets")
    return Bank(os.environ["BANK_ID"], os.environ["BANK_ISSUER"], os.environ["BANK_AUDIENCE"],
                (secrets / "bank_public").read_bytes(), json.loads((secrets / "bank_directory").read_text()),
                deployment_ring(secrets / "bank_key", "kyc"))
