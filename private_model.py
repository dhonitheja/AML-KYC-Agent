"""Reduce identifying fields before invoking the isolated investigation model."""
from copy import deepcopy


def check_private_model(env, mode):
    if env.get("PRIVATE_INFERENCE") == "1":
        if (mode not in {"stub", "local"} or env.get("INVESTIGATOR_EGRESS")
                or (mode == "local" and env.get("LOCAL_LLM_URL") != "http://llm:11434")):
            raise SystemExit("Private inference requires the offline stub or the internal model")


def minimize(evidence):
    packet = deepcopy(evidence)
    aliases = {}

    def alias(value):
        if not value:
            return "UNKNOWN"
        return aliases.setdefault(value, f"PARTY_{len(aliases) + 1}")

    for txn in [packet["transaction"], *packet["history"]]:
        txn["counterparty"] = alias(txn["counterparty"])
        if txn["channel"].casefold() not in {"ach", "wire", "cash", "card"}:
            txn["channel"] = "other"
    for screening in packet["screenings"]:
        screening["name"] = alias(screening.get("name"))
        for hit in screening["hits"]:
            for key in ("listed_name", "matched_name"):
                hit[key] = alias(hit.get(key))
    return packet
