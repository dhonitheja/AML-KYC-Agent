"""Read-only investigation helpers for synthetic USD events."""


def usd(cents):
    return f"${cents // 100:,}.{cents % 100:02d}"


def signature(row):
    return (row["direction"], row["amount_cents"], row["channel"], row["counterparty"],
            sorted(rule["rule"] for rule in row["alert"]["rules"]))


def build_packet(txn, history, peers, neighbors=()):
    from relationship_review import relationships, parallel_flows
    # Inputs are newest first, with one extra row to detect truncation.
    prior = history[:100]
    related = peers[:50]
    matched = [row for row in prior if row.get("alert") and signature(row) == signature(txn)]
    closed = [row for row in matched if row.get("disposition") == "close_no_action"]
    groups = {}
    for row in related:
        groups.setdefault(row["account"], []).append(str(row["id"]))
    rules = txn["alert"]["rules"]
    warnings = []
    if not txn.get("customer"):
        warnings.append("Customer missing from case records. Verify account ownership.")
    if len(history) > 100 or len(peers) > 50:
        warnings.append("Results truncated. Check the full transaction history.")
    if not prior:
        warnings.append("No earlier activity in scope. Obtain a baseline.")
    if not rules or any(not rule.get("evidence") for rule in rules):
        warnings.append("Rule evidence is incomplete. Retrieve the original score.")
    if any(row.get("disposition") == "escalate" for row in matched):
        warnings.append("A similar alert was escalated. Compare the earlier investigation.")
    if groups:
        warnings.append("Verify shared counterparty names against independent identifiers.")
    warnings.append("Confidential: do not tell the customer or counterparty about this alert, review or any report (tipping-off).")
    warnings.append("Confirm the transaction purpose and document supporting records before disposition.")
    customer = txn.get("customer") or "Customer unverified"
    narrative = (
        f"On {txn['occurred_at']}, account {txn['account']} ({customer}) recorded a "
        f"{txn['channel']} {txn['direction']} of {usd(txn['amount_cents'])} "
        f"with counterparty {txn['counterparty']} [transaction {txn['id']}]. "
        f"The monitoring score was {txn['alert']['score']}. "
        f"Triggered rules: {', '.join(r['rule'] for r in rules) or 'unavailable'}. "
        "The purpose and any basis for suspicion require analyst verification."
    )
    flows = parallel_flows(txn, prior, neighbors)
    if flows:
        warnings.append("Check repeated source-to-destination paths against invoices and ownership records.")
    return dict(parallel_flows=flows, network=relationships(txn, prior, neighbors), customer=customer, account=txn["account"], prior_count=len(prior),
                credits=sum(r["amount_cents"] for r in prior if r["direction"] == "credit"),
                debits=sum(r["amount_cents"] for r in prior if r["direction"] == "debit"),
                timeline=[dict(id=str(r["id"]), time=str(r["occurred_at"]), direction=r["direction"],
                               amount_cents=r["amount_cents"], party=r["counterparty"],
                               outcome=r.get("disposition") or ("Undecided" if r.get("alert") else "No alert recorded"))
                          for r in prior],
                similar=[dict(id=str(r["id"]), outcome=r.get("disposition") or "Undecided") for r in matched],
                prior_closures=len(closed), shared_accounts=groups, narrative=narrative,
                evidence=rules, warnings=warnings)
