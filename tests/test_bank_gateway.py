from datetime import datetime, timezone
from uuid import uuid4

import pytest

from bank_gateway import normalize, synthetic_statement


def test_statement_maps_exact_cents_and_stable_keys():
    data = synthetic_statement(str(uuid4()), datetime.now(timezone.utc))
    rows = normalize(data)
    assert rows == normalize(data)
    assert len({row["id"] for row in rows}) == 3
    assert [row["direction"] for row in rows] == ["credit", "credit", "debit"]
    assert sum(row["amount_cents"] for row in rows[:2]) == 8380000
    assert rows[-1]["amount_cents"] == 8090000


@pytest.mark.parametrize("field,value", [
    ("reference", "0"), ("signed_cents", False), ("signed_cents", 1.25),
    ("signed_cents", 0), ("posted", "2025-01-01"), ("party", ""), ("channel", "unknown")
])
def test_invalid_entries_reject_batch(field, value):
    data = synthetic_statement(str(uuid4()), datetime.now(timezone.utc))
    data["entries"][-1][field] = value
    with pytest.raises(ValueError):
        normalize(data)


@pytest.mark.parametrize("field", ["account", "bank", "currency"])
def test_only_training_source(field):
    data = synthetic_statement(str(uuid4()), datetime.now(timezone.utc))
    data[field] = "other"
    with pytest.raises(ValueError):
        normalize(data)
