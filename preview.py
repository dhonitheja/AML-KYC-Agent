"""Generate a local simulation from fictional records, without database credentials."""
import json
from pathlib import Path

from review_agents import aml_triage, screening_triage
from rules import assess
from investigation_packet import build_packet


def preview():
    txn = dict(id="demo-3", case_id="AML-1042", run_id="demo", direction="debit",
               amount_cents=8050000, channel="wire", account="DEMO-001",
               counterparty="Juniper Orchard Services", occurred_at="10:04 UTC")
    history = [dict(id=f"demo-{i}", direction="credit", amount_cents=4050000,
                    channel="wire", counterparty=f"Example {i}") for i in (1, 2)]
    alert = assess(txn, 3, 3, history)
    card = dict(txn, transaction_id=txn["id"], alert=alert, checks=aml_triage(alert))
    prior = [dict(row, occurred_at=f"10:0{1-i} UTC") for i, row in enumerate(reversed(history))]
    prior.append(dict(txn, id="demo-previous", occurred_at="Previous week", alert=alert,
                      disposition="close_no_action"))
    card["packet"] = build_packet(dict(txn, customer="Northstar Trading", alert=alert), prior,
                                  [dict(account="DEMO-007", id="demo-peer")],
                                  [dict(account="DEMO-007", id="demo-peer", counterparty=txn["counterparty"], direction="debit", occurred_at="10:02 UTC"),
                                   dict(account="DEMO-007", id="demo-peer-2", counterparty="Example 1", direction="credit", occurred_at="10:01 UTC")])
    business = dict(application_id="DEMO-KYC-01", screening=[], mismatches=[
        dict(document=1, field="address", reason="Application and document values differ"),
        dict(field="owners", reason="Beneficial ownership details missing")])
    from media_review import screen_media
    business["media"] = screen_media([dict(path="applicant", name="Larkspur Quay Imports LLC")])
    payment = dict(name="Cobalt Meridian Exports", snapshot="fictional-v1", hits=[
        dict(entry_id="990001", listed_name="Cobalt Meridian Exports", disposition="possible_match",
             score=100, reason="Name similarity alone does not confirm identity.")])
    reviews = [screening_triage(1, "kyc.reviewed.v1", "10:01 UTC", None, business),
               screening_triage(2, "payment.screened.v1", "10:03 UTC", "demo-2B", payment)]
    html = Path(__file__).with_name("console.html").read_text(encoding="utf8")
    case = dict(origin="3", version="5", actions=["resubmit"], assignees=[], state="returned", owner="analyst1", author="analyst1",
                disposition="request_information", reference="DEMO-KYC-02", screening_id="4",
                rationale="Ownership records are missing for invoice #DEMO-310.", recorded_at="10:05 UTC",
                note="Specify which ownership records are needed.", last_actor="supervisor")
    case["history"] = dict(case=dict(evidence=["Beneficial ownership details missing"]),
                           events=[dict(recorded_at="10:08 UTC", inputs=dict(actor="supervisor", action="return", disposition="request_information",
                                        owner="analyst1", note=case["note"]))])
    from relationship_review import note_entities
    from note_model import topic
    case["history"]["case"]["topic"] = topic(case["rationale"])
    case["history"]["case"]["entities"] = note_entities(case["rationale"])
    data = json.dumps([[card], reviews, [case]]).replace("<", r"\u003c")
    return html.replace("<script>", "<script>window.syntheticPreview=" + data + ";", 1)


if __name__ == "__main__":
    Path("analyst-preview.html").write_text(preview(), encoding="utf8")
