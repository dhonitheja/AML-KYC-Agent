"""Independent sign-off for AML and screening recommendations."""


def allowed(case, actor, supervisors):
    if case["state"] == "approved":
        return []
    if actor == case["owner"] and case["state"] == "returned":
        return ["resubmit"]
    if actor not in supervisors or actor in {case["author"], case["owner"]} or actor in case["contributors"]:
        return []
    return ["assign", "approve", "return"] if case["state"] == "pending" else ["assign"]


def advance(case, actor, supervisors, action, note, assignee=None, revision=None):
    if action not in allowed(case, actor, supervisors):
        raise PermissionError("Action not available to this reviewer")
    if action == "assign" and (not assignee or assignee in {actor, case["owner"]}):
        raise ValueError("Choose a different analyst")
    disposition = case.get("disposition")
    if revision is not None:
        choices = {"request_information", "escalate", "resolved" if case.get("screening_id") else "close_no_action"}
        if action != "resubmit" or revision not in choices:
            raise ValueError("Invalid revision for this recommendation")
        disposition = revision
    states = {"approve": "approved", "return": "returned", "resubmit": "pending"}
    contributors = set(case["contributors"])
    if action == "resubmit":
        contributors.add(actor)
    return dict(origin=case["origin"], previous=case["version"],
                owner=assignee if action == "assign" else case["owner"],
                state=states.get(action, case["state"]), contributors=sorted(contributors),
                actor=actor, action=action, note=note, disposition=disposition)


CASES = """
    SELECT a.event_id::text AS origin, coalesce(h.event_id,a.event_id)::text AS version,
           a.inputs->>'analyst' AS author, coalesce(h.inputs->>'owner',a.inputs->>'analyst') AS owner,
           coalesce(h.inputs->>'state','pending') AS state,
           coalesce(h.inputs->'contributors','[]'::jsonb) AS contributors,
           a.inputs->>'disposition' AS original_disposition,
           coalesce(h.inputs->>'disposition',a.inputs->>'disposition') AS disposition, a.inputs->>'rationale' AS rationale,
           coalesce(a.inputs->>'reference',a.transaction_id::text) AS reference,
           a.recorded_at, h.inputs->>'note' AS note, h.inputs->>'actor' AS last_actor,
           t.counterparty, a.transaction_id, a.case_id, a.inputs->>'source_event_id' AS screening_id
    FROM audit a LEFT JOIN transactions t ON t.id=a.transaction_id LEFT JOIN LATERAL (
        SELECT event_id,inputs FROM audit WHERE action='case.transition.v1'
        AND inputs->>'origin'=a.event_id::text ORDER BY event_id DESC LIMIT 1
    ) h ON true
    WHERE a.action IN ('analyst.decided.v1','screening.reviewed.v1')
"""
