import uuid
from datetime import datetime, timezone
import psycopg
from pipeline import DSN, event, record_transaction


def test_replay_is_idempotent_and_multiple_audit_actions_allowed():
    row = event(uuid.uuid4(),0,None,True)
    with psycopg.connect(DSN) as db:
        record_transaction(db,row,{"topic":"test"})
        record_transaction(db,row,{"topic":"test"})
        assert db.execute("SELECT count(*) FROM transactions WHERE id=%s",(row["id"],)).fetchone()[0] == 1
        db.execute("""INSERT INTO audit(actor, action, transaction_id, inputs)
                   VALUES ('pytest','scored.v1',%s,'{}')""",(row["id"],))
        assert db.execute("SELECT count(*) FROM audit WHERE transaction_id=%s",(row["id"],)).fetchone()[0] == 2
        db.rollback()


def test_batch_with_duplicate_message_records_once():
    from pipeline import record_transactions
    rows = [event(uuid.uuid4(), i, datetime.now(timezone.utc)) for i in range(3)]
    with psycopg.connect(DSN) as db:
        new = record_transactions(db, [(r, {"topic": "test"}) for r in rows + [rows[1]]])
        assert new == {r["id"] for r in rows}
        assert record_transactions(db, [(rows[0], {"topic": "test"})]) == set()  # replay inserts nothing
        assert db.execute("SELECT count(*) FROM audit WHERE action='transaction.recorded' AND transaction_id = ANY(%s::uuid[])",
                          ([r["id"] for r in rows],)).fetchone()[0] == 3
        db.rollback()


def test_private_replay_and_screening_keep_identifiers_out_of_audit(monkeypatch, tmp_path):
    import json
    import kyc
    import pipeline
    from stage_keys import stage
    from keyring_local import TransactionVault, read_ring

    path = tmp_path / "payment.key"
    stage(path, "one", payment=True)
    vault = TransactionVault("fixture", read_ring(path))
    monkeypatch.setattr(pipeline, "payment_vault", lambda: vault)
    monkeypatch.setattr(kyc, "payment_vault", lambda: vault)
    row = event(uuid.uuid4(), 2, None, True)
    row.update(account="PRIVATE-ACCOUNT", counterparty="Cobalt Meridan Exports")
    with psycopg.connect(DSN) as db:
        for _ in range(2):
            message = vault.protect(row)
            record_transaction(db, message, {"topic": "test"})
            kyc.payment_screen_batch(db, [message])
        result = db.execute("SELECT account,counterparty FROM transactions WHERE id=%s", (row["id"],)).fetchall()
        assert result == [(message["account"], message["counterparty"])]
        events = db.execute("SELECT action,inputs FROM audit WHERE transaction_id=%s ORDER BY event_id",
                            (row["id"],)).fetchall()
        assert [r[0] for r in events] == ["transaction.recorded", "payment.screened.v1"]
        assert events[1][1]["hits"][0]["entry_id"] == "990002"
        assert row["account"] not in json.dumps(events) and row["counterparty"] not in json.dumps(events)
        assert vault.reveal(events[0][1]["record"])["account"] == row["account"]
        db.rollback()
