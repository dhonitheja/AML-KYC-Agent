from review_agents import aml_triage, screening_triage


def test_aml_checks_follow_fired_rules_once():
    rules = [{"rule": key} for key in ["rapid_pass_through", "hour_velocity", "hour_velocity"]]
    checks = aml_triage({"rules": rules})
    assert len(checks) == 2 and "credits" in checks[0] and "hourly" in checks[1]


def test_owner_and_gap_evidence_excludes_identity_fields():
    subject = dict(path="owners[0].owners[1]", name="Example", snapshot="sample",
                   id_number="PRIVATE", hits=[dict(entry_id="123", score=95, listed_name="Example",
                   disposition="conflicting_dob", reason="Different birth dates")])
    result = dict(application_id="abc", screening=[subject],
                  mismatches=[dict(field="owners", reason="Missing")])
    item = screening_triage(11, "kyc.reviewed.v1", "now", None, result)
    assert "PRIVATE" not in str(item)
    assert "owners[0].owners[1]" in item["evidence"][0]
    assert "birth dates" in item["checks"][0] and "ownership" in item["checks"][1]


def test_unscreenable_payment_without_hit():
    item = screening_triage(12, "payment.screened.v1", "now", "tx",
                            dict(hits=[], snapshot="demo", unscreenable=True, reason="Missing name"))
    assert item["reference"] == "tx" and "repeat screening" in item["checks"][0]
