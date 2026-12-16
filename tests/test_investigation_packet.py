from investigation_packet import build_packet, usd


def transaction(**changes):
    row = dict(id="t1", account="demo", customer="Example", counterparty="Sample", direction="credit",
               amount_cents=199, channel="wire", occurred_at="2026-11-01",
               alert=dict(score=65, rules=[dict(rule="example", evidence=["t1"])]))
    return {**row, **changes}


def test_match_requires_all_fields_and_preserves_escalations():
    rows = [transaction(id="prior", disposition="close_no_action"),
            transaction(id="other", disposition="escalate")]
    for field, value in [("direction", "debit"), ("amount_cents", 200), ("counterparty", "Other"),
                         ("channel", "cash"), ("alert", None), ("alert", {"rules": []})]:
        rows.append(transaction(disposition="close_no_action", **{field: value}))
    packet = build_packet(transaction(), rows, [])
    assert len(packet["similar"]) == 2 and packet["prior_closures"] == 1
    assert any("escalated" in warning for warning in packet["warnings"])
    assert packet["debits"] == 199 and packet["credits"] == 1394


def test_network_and_timeline_limits_are_disclosed():
    packet = build_packet(transaction(), [transaction()] * 101,
                          [dict(id=i, account="other") for i in range(51)])
    assert len(packet["shared_accounts"]["other"]) == 50
    assert len(packet["timeline"]) == 100
    assert any("truncated" in warning for warning in packet["warnings"])


def test_missing_identity_and_evidence_are_flagged():
    packet = build_packet(transaction(customer=None, alert={"score": 75, "rules": []}), [], [])
    assert "Customer unverified" in packet["narrative"]
    assert "transaction t1" in packet["narrative"]
    assert any("incomplete" in warning for warning in packet["warnings"])
    assert any("baseline" in warning for warning in packet["warnings"])
    assert usd(9007199254740993) == "$90,071,992,547,409.93"


def test_packet_carries_tipping_off_warning():
    from investigation_packet import build_packet
    txn = dict(id="t", account="A", counterparty="P", amount_cents=100, direction="debit", channel="wire",
               occurred_at="2026-01-01T00:00:00+00:00", customer="C", alert=dict(score=65, rules=[dict(rule="x", evidence=["t"])]))
    assert any("tipping-off" in w for w in build_packet(txn, [], [])["warnings"])
