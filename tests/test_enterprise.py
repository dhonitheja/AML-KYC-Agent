import json
import os
from datetime import datetime
import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.exceptions import InvalidTag

from managed_ring import unwrap, wrap, deployment_ring
from stage_keys import random_key
from media_review import screen_media
from relationship_review import parallel_flows, note_entities
from review_agents import screening_triage


class FakeKMS:
    def __init__(self):
        self.key = AESGCM(os.urandom(32))

    def encrypt(self, KeyId, EncryptionContext, Plaintext):
        nonce = os.urandom(12)
        aad = json.dumps([KeyId, EncryptionContext], sort_keys=True).encode()
        return {"CiphertextBlob": nonce + self.key.encrypt(nonce, Plaintext, aad)}

    def decrypt(self, KeyId, EncryptionContext, CiphertextBlob):
        aad = json.dumps([KeyId, EncryptionContext], sort_keys=True).encode()
        raw = self.key.decrypt(CiphertextBlob[:12], CiphertextBlob[12:], aad)
        return {"KeyId": KeyId, "Plaintext": raw}


def test_managed_keys_bind_purpose_bank_and_key():
    kms = FakeKMS()
    ring = dict(active="first", keys=dict(first=random_key()))
    blob = wrap(kms, "key1", "bank1", "kyc", ring)
    assert ring["keys"]["first"] not in json.dumps(blob)
    assert unwrap(kms, "key1", "bank1", "kyc", blob) == ring
    for key, bank, purpose in [("key2","bank1","kyc"), ("key1","bank2","kyc"), ("key1","bank1","payment")]:
        with pytest.raises(InvalidTag):
            unwrap(kms, key, bank, purpose, blob)


def test_provider_refuses_cleartext_and_wrong_purpose(tmp_path, monkeypatch):
    path = tmp_path / "ring"
    ring = dict(active="first", keys=dict(first=random_key()))
    path.write_text(json.dumps(ring))
    monkeypatch.setenv("RING_PROVIDER", "aws")
    with pytest.raises(ValueError):
        deployment_ring(path, "kyc")
    with pytest.raises(ValueError):
        wrap(FakeKMS(), "key", "demo", "payment", ring)


def test_news_keeps_follow_up_and_avoids_unrelated_matches():
    findings = screen_media([dict(path="owners[0]", name="Larkspur Quay ImportS, LLC")])
    assert [f["article"] for f in findings] == ["SIM-001", "SIM-002"]
    assert not screen_media([dict(path="applicant", name="Larkspur")])
    data = dict(screening=[], application_id="example", media=findings)
    review = screening_triage(1, "kyc.reviewed.v1", None, None, data)
    assert "closed without charges" in review["evidence"][1]
    assert all("owners[0]" in e for e in review["evidence"])


def test_organization_offsets():
    note = "Check Larkspur Quay Imports LLC for invoice #X-123."
    candidate = note_entities(note)[0]
    assert candidate["kind"] == "organization_candidate"
    assert note[candidate["offset"]:candidate["end"]] == "Larkspur Quay Imports LLC"


def test_parallel_paths_require_order_and_direction():
    def row(i, account, party, direction):
        return dict(id=i, account=account, counterparty=party, direction=direction,
                    occurred_at=datetime(2026, 1, 1, i))
    txn = row(4, "a", "dst", "debit")
    prior = [row(1, "a", "src", "credit")]
    peers = [row(2, "b", "src", "credit"), row(3, "b", "dst", "debit")]
    hit, = parallel_flows(txn, prior, peers)
    assert hit["subject_ids"] == ["1","4"] and hit["peer_ids"] == ["2","3"]
    for other in [row(1,"b","dst","debit"), row(3,"c","dst","debit"), row(3,"b","dst","credit"),
                  row(5,"b","dst","debit"), row(3,"b","other","debit")]:
        assert not parallel_flows(txn, prior, [peers[0], other])
