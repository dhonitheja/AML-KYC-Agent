"""Read-only fictional bank feed and adapter for the pilot's transaction stream."""
from datetime import datetime, timezone, timedelta
from uuid import UUID, uuid5

from pipeline import SEED


def synthetic_statement(batch, start):
    run = UUID(batch)
    return {
        "bank": "training", "statement": str(run), "currency": "USD",
        "account": "DEMO-" + str(run), "customer": "Northstar Trading",
        "entries": [
            dict(reference=str(i), posted=(start + timedelta(minutes=i)).isoformat(),
                 party=party, channel=channel, signed_cents=cents if direction == "credit" else -cents)
            for i, (party, cents, direction, channel) in enumerate(SEED)
        ],
    }


def normalize(statement):
    """Validate the complete statement before yielding anything to the scorer."""
    run = UUID(statement["statement"])
    entries = statement["entries"]
    if (statement["bank"] != "training" or statement["currency"] != "USD"
            or statement["account"] != "DEMO-" + str(run)
            or not isinstance(entries, list) or not 1 <= len(entries) <= 100):
        raise ValueError("Unsupported statement")
    rows = []
    seen = set()
    last = None
    for entry in entries:
        ref, amount, party = entry["reference"], entry["signed_cents"], entry["party"]
        posted = datetime.fromisoformat(entry["posted"])
        if (not isinstance(ref, str) or not ref.isascii() or not ref.isdigit()
                or len(ref) > 24 or ref in seen or type(amount) is not int
                or not 0 < abs(amount) <= 10**12 or entry["channel"] not in ("ACH", "wire")
                or not isinstance(party, str) or not party.strip() or len(party) > 128
                or not party.isprintable() or posted.tzinfo is None or (last and posted < last)):
            raise ValueError("Invalid bank entry")
        seen.add(ref)
        last = posted
        rows.append(dict(id=str(uuid5(run, ref)), run_id=str(run), case_id="AML-1042",
                         account=statement["account"], counterparty=party, amount_cents=abs(amount),
                         direction="credit" if amount > 0 else "debit", channel=entry["channel"],
                         occurred_at=posted.astimezone(timezone.utc).isoformat()))
    return rows
