"""Deterministic, advisory agents. No network, customer actions or model calls."""

CHECKS = {
    "rapid_pass_through": "Trace the linked credits to the debit and verify the purpose of the onward transfer.",
    "large_single_transfer": "Compare transfer size and funding source with expected account activity.",
    "large_cash_activity": "Verify the cash source and supporting receipts.",
    "minute_velocity": "Check the one-minute burst for retries or duplicate instructions.",
    "hour_velocity": "Compare hourly activity with the customer's usual volume.",
    "repeated_amount": "Compare repeated amounts with invoices and scheduled payments.",
    "structuring_near_threshold": "Check for deliberate splitting below the $10,000 reporting line; "
                                  "compare the amounts, dates and branches or counterparties involved.",
    "multiple_credit_sources": "Verify the relationship between the incoming parties and the beneficiary.",
}


def aml_triage(alert):
    return list(dict.fromkeys(CHECKS.get(rule["rule"], "Inspect the linked transaction evidence.")
                              for rule in alert["rules"]))


def screening_triage(event_id, action, recorded_at, transaction_id, data):
    onboarding = action == "kyc.reviewed.v1"
    subjects = data["screening"] if onboarding else [data]
    checks = []
    evidence = []
    for subject in subjects:
        path = subject.get("path", "counterparty")
        if subject.get("unscreenable"):
            checks.append("Obtain a screenable counterparty name and repeat screening.")
            evidence.append(f"{path} · {subject['reason']} · snapshot {subject['snapshot']}")
        for hit in subject["hits"]:
            evidence.append(f"{path} · {subject['name']} / {hit['listed_name']} · entry {hit['entry_id']} "
                            f"· similarity {hit['score']} · {hit['reason']} · snapshot {subject['snapshot']}")
            if hit["disposition"] == "conflicting_dob":
                checks.append("Reconcile conflicting birth dates against independent identity evidence.")
            elif hit["disposition"] == "corroborated_match":
                checks.append("Refer the name and birth date overlap for specialist identity verification.")
            else:
                checks.append("Compare independent identifiers before resolving the candidate name match.")
    for article in data.get("media", []):
        evidence.append(f"{article['path']} · {article['source']} {article['article']} · {article['date']} · "
                        f"{article['headline']} · {article['status']} · name similarity {article['similarity']}%")
        checks.append("Verify the subject independently and read follow-up coverage before drawing conclusions.")
    for gap in data.get("mismatches", []):
        source = f"Document {gap['document']}" if "document" in gap else "Application"
        evidence.append(f"{source} · {gap['field']} · {gap['reason']}")
        checks.append("Obtain the beneficial ownership chain and screen each owner."
                      if gap["field"] == "owners" else f"Reconcile {gap['field']} with supporting records.")
    return dict(event_id=str(event_id), kind="KYC" if onboarding else "Payment",
                reference=data["application_id"] if onboarding else str(transaction_id),
                recorded_at=recorded_at, evidence=evidence, checks=list(dict.fromkeys(checks)))
