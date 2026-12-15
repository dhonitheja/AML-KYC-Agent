"""Short-lived, reviewer-specific evidence receipts. No raw customer data in tokens."""
import hashlib
import hmac
import json
import secrets
import time

SIGNING_KEY = secrets.token_bytes(32)
TTL = 900


def digest(value):
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode()).hexdigest()


def receipt(case, reviewer, evidence, now=None):
    timestamp = int(time.time()) if now is None else now
    if not evidence:
        raise ValueError("Source evidence unavailable. Return the case for investigation.")
    payload = [case["origin"], case["version"], reviewer, case["disposition"], case["rationale"],
               digest(evidence), timestamp]
    signature = hmac.digest(SIGNING_KEY, digest(payload).encode(), "sha256").hex()
    return f"{timestamp}.{signature}"


def attest(case, reviewer, evidence, token, confirmed, now=None):
    current = int(time.time()) if now is None else now
    stamp, _, _ = (token or "").partition(".")
    if confirmed is not True:
        raise ValueError("Confirm independent review before approval.")
    if (not stamp.isascii() or not stamp.isdigit() or len(stamp) > 12 or not token.isascii()
            or not 0 <= current - int(stamp) <= TTL
            or not hmac.compare_digest(token, receipt(case, reviewer, evidence, int(stamp)))):
        raise ValueError("Open the current evidence again before approving.")
    return dict(evidence_sha256=digest(evidence), reviewed_version=case["version"],
                evidence_opened_at=int(stamp), independent_review=True, policy="dual-review-v1")
