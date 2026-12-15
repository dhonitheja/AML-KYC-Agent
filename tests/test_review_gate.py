import pytest

from case_flow import advance
from review_gate import attest, receipt, TTL

CASE = dict(origin="1", version="5", owner="alice", author="alice", state="pending",
            contributors=[], disposition="escalate", rationale="Demo rationale")
SOURCE = ["Synthetic alert 42"]


def test_receipt_has_no_source_data_and_audit_proof_is_minimal():
    token = receipt(CASE, "bob", SOURCE, 10)
    audit = attest(CASE, "bob", SOURCE, token, True, 11)
    assert audit["independent_review"] and audit["reviewed_version"] == "5"
    assert SOURCE[0] not in token and SOURCE[0] not in str(audit) and token not in str(audit)


@pytest.mark.parametrize("override", [
    {"reviewer": "someone"}, {"case": dict(CASE, version="6")}, {"case": dict(CASE, origin="2")},
    {"case": dict(CASE, disposition="close_no_action")}, {"evidence": ["different"]},
    {"evidence": []}, {"confirmed": False}, {"now": 9}, {"now": 11 + TTL},
    {"token": ""}, {"token": "10.forged"}, {"token": None}, {"token": "10.é"}])
def test_reject_invalid_approval(override):
    args = dict(case=CASE, reviewer="bob", evidence=SOURCE, token=receipt(CASE, "bob", SOURCE, 10),
                confirmed=True, now=11)
    with pytest.raises(ValueError):
        attest(**{**args, **override})


def test_only_owner_can_revise_returned_recommendation():
    returned = dict(CASE, state="returned")
    result = advance(returned, "alice", {"bob"}, "resubmit", "New evidence", revision="close_no_action")
    assert result["disposition"] == "close_no_action" and CASE["disposition"] == "escalate"
    with pytest.raises(ValueError):
        advance(CASE, "bob", {"bob"}, "approve", "Changed decision", revision="close_no_action")
    with pytest.raises(ValueError):
        advance(dict(returned, screening_id="7"), "alice", {"bob"}, "resubmit", "New evidence",
                revision="close_no_action")
