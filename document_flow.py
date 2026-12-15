"""Local agents for labelled text from synthetic identity documents."""
from datetime import date
from functools import lru_cache
from typing import TypedDict

FIELDS = {"name", "date_of_birth", "address", "id_number"}


def extract(text):
    values = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        label, sep, value = line.partition(":")
        field = "_".join(label.lower().split())
        if not sep or field not in FIELDS or field in values or len(value.strip()) > 256:
            raise ValueError("Use one labelled line per field with no duplicate or unknown labels.")
        values[field] = value.strip()
    return values


def reconcile(applicant, values):
    findings = []
    for field in sorted(FIELDS):
        expected = applicant.get(field)
        actual = values.get(field)
        if field == "date_of_birth" and not expected and not actual:
            continue
        if not actual or not expected:
            status = "missing"
        elif field == "date_of_birth":
            try:
                status = "match" if date.fromisoformat(actual).isoformat() == expected else "different"
            except ValueError:
                status = "invalid date"
        elif field == "id_number":
            status = "match" if expected == actual else "different"
        else:
            status = "match" if actual.casefold().split() == expected.casefold().split() else "different"
        findings.append(dict(field=field, status=status))
    return findings


class DocumentState(TypedDict, total=False):
    text: str
    applicant: dict
    values: dict
    findings: list
    next_step: str


def extraction_agent(state):
    return {"values": extract(state["text"])}


def reconciliation_agent(state):
    return {"findings": reconcile(state["applicant"], state["values"])}


def followup_agent(state):
    issues = [item["field"] for item in state["findings"] if item["status"] != "match"]
    step = ("Resolve discrepancies in " + ", ".join(issues) if issues else
            "Fields agree. Verify document authenticity independently.")
    return {"next_step": step}


STAGES = (extraction_agent, reconciliation_agent, followup_agent)


@lru_cache
def build_graph():
    try:
        from langgraph.graph import END, START, StateGraph
    except ModuleNotFoundError as exc:
        if exc.name == "langgraph":
            return None
        raise
    graph = StateGraph(DocumentState)
    previous = START
    for stage in STAGES:
        graph.add_node(stage.__name__, stage)
        graph.add_edge(previous, stage.__name__)
        previous = stage.__name__
    graph.add_edge(previous, END)
    return graph.compile()


def document_workflow(applicant, text):
    state = {"applicant": applicant, "text": text}
    graph = build_graph()
    if graph is None:
        for stage in STAGES:
            state.update(stage(state))
    else:
        state = graph.invoke(state)
    return dict(findings=state["findings"], next_step=state["next_step"],
                engine="langgraph" if graph is not None else "sequential")
