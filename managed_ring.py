"""Optional AWS KMS envelope for a small, versioned local ring."""
import argparse
import base64
import json
import os
import re
from pathlib import Path


def context(bank, purpose):
    if not re.fullmatch("[a-z0-9-]{1,48}", bank) or purpose not in ("kyc", "payment"):
        raise ValueError("Invalid key scope")
    return {"deployment": bank, "purpose": purpose, "format": "aml-ring-v1"}


def client(arn):
    import boto3
    from botocore.config import Config
    if not re.fullmatch(r"arn:aws[a-z-]*:kms:[a-z0-9-]+:[0-9]{12}:key/[a-z0-9-]+", arn):
        raise ValueError("Use the full symmetric KMS key ARN")
    return boto3.client("kms", region_name=arn.split(":")[3],
                        config=Config(connect_timeout=3, read_timeout=5, retries={"total_max_attempts": 2}))


def wrap(kms, arn, bank, purpose, ring):
    from keyring_local import Ring, TransactionVault
    if not isinstance(ring, dict) or ("index" in ring) != (purpose == "payment"):
        raise ValueError("Expected a versioned ring for this purpose")
    (TransactionVault if purpose == "payment" else Ring)(bank, ring)
    raw = json.dumps(ring, separators=(",", ":")).encode()
    if len(raw) > 4096:
        raise ValueError("Key ring too large for direct wrapping")
    result = kms.encrypt(KeyId=arn, Plaintext=raw, EncryptionContext=context(bank, purpose))
    return {"kms_v1": base64.b64encode(result["CiphertextBlob"]).decode()}


def unwrap(kms, arn, bank, purpose, envelope):
    result = kms.decrypt(KeyId=arn, CiphertextBlob=base64.b64decode(envelope["kms_v1"], validate=True),
                         EncryptionContext=context(bank, purpose))
    if result["KeyId"] != arn:
        raise ValueError("Unexpected key")
    return json.loads(result["Plaintext"])


def deployment_ring(path, purpose):
    from keyring_local import read_ring
    config = read_ring(path)
    mode = os.getenv("RING_PROVIDER", "file")
    if mode == "file" and not (isinstance(config, dict) and "kms_v1" in config):
        return config
    if mode != "aws" or not isinstance(config, dict) or set(config) != {"kms_v1"}:
        raise ValueError("Key provider and file format do not match")
    arn = os.environ["RING_KEY_ARN"]
    return unwrap(client(arn), arn, os.environ["BANK_ID"], purpose, config)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("purpose", choices=["payment", "kyc"])
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    key = os.environ["RING_KEY_ARN"]
    envelope = wrap(client(key), key, os.environ["BANK_ID"], args.purpose,
                    json.loads(args.source.read_text()))
    with args.target.open("x") as output:
        json.dump(envelope, output)
