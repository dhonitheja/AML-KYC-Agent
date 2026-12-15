"""Synthetic news review. Only approved local sources, no remote identity lookups."""
import re
import unicodedata

from rapidfuzz.fuzz import ratio

ARTICLES = (
    dict(source="Fictional Trade Bulletin", article="SIM-001", date="2026-01-15",
         entities=["Larkspur Quay Imports", "Larkspur Quay Imports LLC"],
         headline="Inquiry opened into alleged invoice fraud at Larkspur Quay Imports",
         status="Allegation only. No finding of wrongdoing."),
    dict(source="Fictional Trade Bulletin", article="SIM-002", date="2026-02-19",
         entities=["Larkspur Quay Imports", "Larkspur Quay Imports LLC"],
         headline="Invoice inquiry closed without charges at Larkspur Quay Imports",
         status="Follow-up. Inquiry closed without charges."),
    dict(source="Fictional Financial Digest", article="SIM-003", date="2026-03-03",
         entities=["Briarmist Trading Cooperative"],
         headline="Briarmist Trading Cooperative disputes money laundering allegations",
         status="Allegations disputed."),
)


def normalized(name):
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", name).casefold()))


def screen_media(subjects, articles=ARTICLES):
    findings = []
    for subject in subjects:
        name = normalized(subject.get("name") or "")
        if not name:
            continue
        for article in articles:
            score = max(ratio(name, normalized(alias)) for alias in article["entities"])
            if score >= 94 and (len(name) >= 12 or score == 100):
                findings.append(dict(path=subject["path"], similarity=round(score, 1),
                                     **{k: article[k] for k in ("source", "article", "date", "headline", "status")}))
    return findings


def organization_mentions(text):
    pattern = r"\b(?:[A-Z][\w&'-]*[ ]+){1,5}(?:LLC|Inc|Ltd|Corp|PLC|LLP|GmbH|Cooperative)\b"
    for match in re.finditer(pattern, text):
        start = match.start()
        first = match.group().split(" ", 1)[0]
        if first in {"Check", "Verify", "Review", "From", "To", "Investigate", "Contact", "The"}:
            start += len(first) + 1
        if " " in text[start:match.end()]:
            yield dict(kind="organization_candidate", offset=start, end=match.end())
