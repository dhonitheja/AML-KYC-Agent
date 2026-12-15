"""Small offline multinomial text classifier. Topics only, never a risk decision."""
import math
import re
from collections import Counter

TRAINING = {
    "Ownership": ["verify ownership records", "confirm beneficial owner identity", "missing ownership chain",
                  "check company shareholders", "request beneficial owner register", "ownership documents required"],
    "Payment purpose": ["review invoice for transfer", "confirm payment purpose", "check supplier invoices",
                        "verify transfer purpose", "request wire documentation", "unexplained invoice payment"],
    "Identity screening": ["resolve watchlist match", "compare name and birth date", "review sanctions screening",
                           "verify conflicting birth dates", "check alias match", "screening name discrepancy"],
    "Source of funds": ["confirm funding source", "review incoming credits", "trace cash deposits",
                        "establish source of funds", "investigate rapid inflows", "verify deposit origin"],
}


def tokens(text):
    return re.findall("[a-z]{3,}", text.casefold())


COUNTS = {label: Counter(tokens(" ".join(examples))) for label, examples in TRAINING.items()}
VOCAB = set().union(*COUNTS.values())


def topic(text):
    terms = [word for word in tokens(text) if word in VOCAB]
    if len(set(terms)) < 2:
        return "Unclassified"
    scores = sorted((sum(math.log((counts[word]+1)/(sum(counts.values())+len(VOCAB)))
                         for word in terms), label) for label, counts in COUNTS.items())
    return scores[-1][1] if scores[-1][0]-scores[-2][0] >= 0.65 else "Unclassified"
