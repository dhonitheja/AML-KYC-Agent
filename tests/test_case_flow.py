import pytest

from case_flow import advance, allowed
from document_flow import document_workflow


def original():
    return dict(origin="1", version="1", author="sam", owner="sam", contributors=[], state="pending")


def step(case, actor, action, target=None):
    event = advance(case, actor, {"sam", "lee", "pat"}, action, "Synthetic reviewer note", target)
    return {**case, **event, "version": str(int(case["version"]) + 1)}


def test_return_reassignment_and_independent_approval():
    case = original()
    with pytest.raises(PermissionError):
        step(case, "sam", "approve")
    returned = step(case, "lee", "return")
    with pytest.raises(PermissionError):
        step(returned, "lee", "approve")
    assigned = step(returned, "lee", "assign", "pat")
    with pytest.raises(PermissionError):
        step(assigned, "sam", "resubmit")
    pending = step(assigned, "pat", "resubmit")
    moved = step(pending, "lee", "assign", "other")
    for actor in ("sam", "pat", "other", "outsider"):
        with pytest.raises(PermissionError):
            step(moved, actor, "approve")
    final = step(moved, "lee", "approve")
    assert final["state"] == "approved" and final["previous"] == moved["version"]
    assert not allowed(final, "lee", {"lee"})


def test_assignment_cannot_be_to_self():
    with pytest.raises(ValueError):
        step(original(), "lee", "assign", "lee")


def test_compare_redacts_values_and_flags_incomplete():
    applicant = dict(name="Sample A", address="Example Road", id_number="PRIVATE", date_of_birth="2000-01-01")
    result = document_workflow(applicant, "Name: sample A\nID number: private\nDate of birth: 2000-13-32")
    assert "private" not in str(result).lower()
    assert {f["field"]: f["status"] for f in result["findings"]} == {
        "name": "match", "id_number": "different", "address": "missing", "date_of_birth": "invalid date"}


@pytest.mark.parametrize("text", ["Name: A\nNAME: B", "Unknown: field", "No labels"])
def test_reject_ambiguous_document(text):
    with pytest.raises(ValueError):
        document_workflow({}, text)


def test_matched_document_requires_authenticity_check():
    result = document_workflow(dict(name="Example", address="A", id_number="B"),
                               "Name: Example\nAddress: A\nID number: B")
    assert "authenticity" in result["next_step"]


def test_review_migration_blocks_two_successors(tmp_path):
    """Exercise the migration indexes locally even when PostgreSQL is unavailable."""
    import json
    import sqlite3
    from pathlib import Path

    migration = Path(__file__).resolve().parents[1] / "sql" / "008-signoff.sql"
    with sqlite3.connect(tmp_path / "reviews.db") as db:
        db.execute("CREATE TABLE audit(event_id INTEGER PRIMARY KEY, action TEXT, inputs TEXT)")
        db.executescript(migration.read_text())
        db.executescript(migration.read_text())
        insert = "INSERT INTO audit(action, inputs) VALUES ('case.transition.v1', ?)"
        event = step(original(), "lee", "return")
        db.execute(insert, (json.dumps(event),))
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(insert, (json.dumps(step(original(), "pat", "approve")),))
        db.execute(insert, (json.dumps(step(event, "sam", "resubmit")),))
        assert db.execute("SELECT count(*) FROM audit").fetchone()[0] == 2
