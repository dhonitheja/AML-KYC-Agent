"""Paired synthetic review evaluation. Only use independent adjudicated labels."""
import csv
import json
import math
import statistics
import sys


def compare(rows):
    cohorts = {"manual": {}, "assisted": {}}
    for row in rows:
        mode, key = row["mode"], row["case_id"].strip()
        seconds = float(row["seconds"])
        if (not key or mode not in cohorts or key in cohorts[mode] or not math.isfinite(seconds)
                or seconds <= 0 or row["expected"] not in ("escalate", "clear")
                or row["decision"] not in ("escalate", "clear")):
            raise ValueError("Invalid or duplicate observation")
        cohorts[mode][key] = (seconds, row["expected"], row["decision"])
    manual, assisted = cohorts.values()
    if not manual or manual.keys() != assisted.keys() or any(manual[k][1] != assisted[k][1] for k in manual):
        raise ValueError("Both arms require identical cases and adjudication")
    result = {"paired_cases": len(manual)}
    for mode, arm in cohorts.items():
        negatives = sum(label == "clear" for _, label, _ in arm.values())
        fp = sum(label == "clear" and decision == "escalate" for _, label, decision in arm.values())
        missed = sum(label == "escalate" and decision == "clear" for _, label, decision in arm.values())
        result[mode] = dict(accuracy=1 - (missed + fp) / len(arm),
                            median_seconds=statistics.median(x[0] for x in arm.values()),
                            false_positives=fp, false_positive_rate=fp/negatives if negatives else None,
                            missed_escalations=missed)
    result["median_paired_seconds_saved"] = statistics.median(manual[k][0]-assisted[k][0] for k in manual)
    return result


if __name__ == "__main__":
    with open(sys.argv[1], newline="", encoding="utf-8-sig") as stream:
        print(json.dumps(compare(csv.DictReader(stream)), indent=2))
