"""Evidence-linked relationship summaries and local note parsing."""
import re
from collections import defaultdict

REFERENCE = re.compile(r"(?i)\b(invoice|wire|transfer|case|payment)\s+(?:(?:no\.?|ref(?:erence)?)\s*|#\s*)([a-z0-9][a-z0-9-]{2,39})\b")
AMOUNT = re.compile(r"(?i)(?:\$|\bUSD\s*)(\d{1,3}(?:,\d{3})+|\d{1,14})(?:\.(\d{2}))?(?![\w.,]\d|\w)")


def note_entities(text):
    """Identify candidate references without returning full identifiers to the dashboard."""
    from media_review import organization_mentions
    entities = list(organization_mentions(text))
    for match in REFERENCE.finditer(text):
        entities.append(dict(kind=match[1].lower(), offset=match.start(), end=match.end()))
    for match in AMOUNT.finditer(text):
        if len(match[1]) <= 20:
            cents = int(match[1].replace(",", "")) * 100 + int(match[2] or "0")
            entities.append(dict(kind="USD", amount_cents=cents, offset=match.start(), end=match.end()))
    return sorted(entities, key=lambda item: item["offset"])[:30]


def relationships(txn, prior, neighbors):
    source = defaultdict(list)
    for row in [txn, *prior]:
        source[row["counterparty"]].append(str(row["id"]))
    paths = defaultdict(lambda: defaultdict(set))
    for row in neighbors:
        party = row["counterparty"]
        if party in source and row["account"] != txn["account"]:
            paths[row["account"]][party].add(str(row["id"]))
    ranked = sorted(paths, key=lambda account: (-len(paths[account]), account))
    return [dict(account=account, links=[
        dict(party=party, source_ids=source[party], peer_ids=sorted(ids))
        for party, ids in sorted(paths[account].items())]) for account in ranked]


def parallel_flows(txn, prior, neighbors):
    """Two accounts receiving from the same name then paying the same other name."""
    if txn["direction"] != "debit":
        return []
    target = txn["counterparty"]
    credits = {row["counterparty"]: row for row in reversed(prior)
               if row["direction"] == "credit" and row["counterparty"] != target
               and row["occurred_at"] < txn["occurred_at"]}
    paths = {}
    for debit in neighbors:
        if (debit.get("direction") != "debit" or debit["counterparty"] != target
                or debit["account"] == txn["account"] or debit["occurred_at"] >= txn["occurred_at"]):
            continue
        for credit in neighbors:
            source = credit["counterparty"]
            if (credit["account"] == debit["account"] and credit.get("direction") == "credit"
                    and source in credits and credit["occurred_at"] < debit["occurred_at"]):
                pair = (debit["account"], source)
                paths.setdefault(pair, dict(peer=debit["account"], source=source, destination=target,
                    subject_ids=[str(credits[source]["id"]), str(txn["id"])],
                    peer_ids=[str(credit["id"]), str(debit["id"])]))
    return list(paths.values())
