import os
import time

import jwt
import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from bank_access import Bank, configured_bank


@pytest.fixture(scope="module")
def identity():
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = private.public_key().public_bytes(serialization.Encoding.PEM,
                                            serialization.PublicFormat.SubjectPublicKeyInfo)
    people = {"a": {"name": "alice", "role": "analyst"}, "b": {"name": "bob", "role": "supervisor"}}
    return Bank("demo", "https://id.example", "aml", pem, people, os.urandom(32)), private


def signed(identity, **changes):
    bank, key = identity
    now = int(time.time())
    claims = dict(iss=bank.issuer, aud=bank.audience, iat=now, auth_time=now, exp=now+300,
                  sub="a", amr=["mfa"], bank_id="demo")
    return jwt.encode({**claims, **changes}, key, algorithm="RS256")


def test_authenticated_role_comes_from_directory(identity):
    bank, key = identity
    assert bank.roles[bank.authenticate(signed(identity, role="supervisor"))] == "analyst"


@pytest.mark.parametrize("change", [dict(amr=["pwd"]), dict(amr="mfa"), dict(bank_id="other"),
    dict(sub="unknown"), dict(exp=1), dict(iss="https://other.example"), dict(aud="other"),
    dict(auth_time=1), dict(exp=4102444800)])
def test_invalid_gateway_claims(identity, change):
    with pytest.raises((jwt.PyJWTError, ValueError)):
        identity[0].authenticate(signed(identity, **change))


def test_authenticated_encryption_binds_record_and_purpose(identity):
    bank, _ = identity
    data = {"id_number": "DEMO-SECRET"}
    sealed = bank.seal("id1", "application", data)
    assert "DEMO-SECRET" not in str(sealed)
    assert bank.open("id1", "application", sealed) == data
    assert sealed != bank.seal("id1", "application", data)
    for ref, purpose in [("id2", "application"), ("id1", "result")]:
        with pytest.raises(InvalidTag):
            bank.open(ref, purpose, sealed)


def test_unknown_mode_rejected(monkeypatch):
    monkeypatch.setenv("AUTH_MODE", "invalid")
    with pytest.raises(ValueError):
        configured_bank()
