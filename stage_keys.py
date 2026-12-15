"""Stage new local key files without replacing deployed keys."""
import argparse
import base64
import json
import os


from keyring_local import Ring, TransactionVault, read_ring


def random_key():
    return base64.b64encode(os.urandom(32)).decode()


def stage(target, version, payment=False, previous=None):
    if version == "legacy":
        raise ValueError("Reserved version")
    config = {"keys": {}}
    if previous:
        config = read_ring(previous)
        if isinstance(config, bytes):
            config = {"active": "legacy", "keys": {"legacy": base64.b64encode(config).decode()}}
        if payment != ("index" in config):
            raise ValueError("Incorrect key type")
        Ring("test", config)
    elif payment:
        config["index"] = random_key()
    if version in config["keys"]:
        raise ValueError("Version already exists")
    config["keys"][version] = random_key()
    config["active"] = version
    (TransactionVault if payment else Ring)("test", config)
    with open(target, "x", encoding="utf8", opener=lambda path, flags: os.open(path, flags, 0o600)) as handle:
        json.dump(config, handle)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("target")
    parser.add_argument("version")
    parser.add_argument("--payment", action="store_true")
    parser.add_argument("--previous")
    options = parser.parse_args()
    stage(**vars(options))
