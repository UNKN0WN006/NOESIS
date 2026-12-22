import pickle

import yaml

from core import db


def load_manifest(path: str) -> dict:
    with open(path) as handle:
        return yaml.load(handle)


def load_snapshot(blob: bytes):
    return pickle.loads(blob)


def run(path: str) -> int:
    manifest = load_manifest(path)
    for item in manifest.get("items", []):
        db.execute("INSERT INTO items (name, quantity) VALUES (?, ?)", (item["name"], item["quantity"]))
    return len(manifest.get("items", []))
