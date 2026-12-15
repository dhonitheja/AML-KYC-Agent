import base64
import json
import os
import uuid

import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from incident_monitor import Monitor
from keyring_local import Ring, TransactionVault, read_ring
from pipeline import event
from relationship_review import note_entities, relationships
from stage_keys import stage


def test_rotation_preserves_legacy_records_and_does_not_overwrite(tmp_path):
    old = tmp_path / "data.key"
    key = os.urandom(32)
    old.write_bytes(base64.b64encode(key))
    nonce = os.urandom(12)
    blob = AESGCM(key).encrypt(nonce, b'{"test":true}', b"v1:demo:123:application")
    record = {"sealed_v1": base64.b64encode(nonce + blob).decode()}
    rotated = tmp_path / "next.key"
    stage(rotated, "second", previous=old)
    ring = Ring("demo", read_ring(rotated))
    assert ring.open("123", "application", record) == {"test": True}
    assert ring.seal("123", "application", {})["kid"] == "second"
    with pytest.raises(FileExistsError):
        stage(old, "third")
    assert old.read_bytes() == base64.b64encode(key)


def test_encrypted_event_rotation_replay_and_tamper(tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    stage(first, "one", payment=True)
    stage(second, "two", payment=True, previous=first)
    a = TransactionVault("sample", read_ring(first))
    b = TransactionVault("sample", read_ring(second))
    row = event(uuid.uuid4(), 2, None, True)
    msg = json.loads(json.dumps(a.protect(row)))
    assert row["counterparty"] not in json.dumps(msg) and row["account"] not in json.dumps(msg)
    assert b.reveal(msg)["counterparty"] == row["counterparty"]
    assert msg["account"] == b.protect(row)["account"]
    assert b.protect(row)["protected"]["kid"] == "two"
    with pytest.raises(ValueError):
        b.reveal(dict(msg, amount_cents=5))
    with pytest.raises(InvalidTag):
        TransactionVault("other", read_ring(second)).reveal(msg)


def test_incident_expiry_and_once_per_burst():
    now = [0]
    monitor = Monitor(lambda: now[0])
    assert [monitor.record(403) for _ in range(4)] == [None, None, "permission", None]
    assert monitor.active() == [{"kind": "permission", "count": 4}]
    now[0] = 300
    assert monitor.active() == []


def test_graph_deduplicates_and_excludes_self_and_unrelated():
    txn = dict(account="a", id="1", counterparty="p")
    history = [dict(id="2", counterparty="q")]
    peers = [dict(id=str(i), account=a, counterparty=p) for i, (a,p) in enumerate(
        [("a","q"), ("b","p"), ("b","q"), ("c","q"), ("d","other")])]
    result = relationships(txn, history, peers + peers)
    assert [len(peer["links"]) for peer in result] == [2, 1]
    assert result[0]["links"][0]["peer_ids"] == ["1"]


def test_reference_and_amount_extraction():
    text = "Review invoice #DEMO-310 and USD 1,200.30"
    entities = note_entities(text)
    assert entities[1]["amount_cents"] == 120030
    assert text[entities[0]["offset"]:entities[0]["end"]] == "invoice #DEMO-310"
    assert "DEMO-310" not in json.dumps(entities)
