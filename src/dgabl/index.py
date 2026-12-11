"""Tld postings over accepted rows.

A review question names a tld, so every row is filed under the last label of
its domain.  Buckets keep the order rows arrived in, which follows the batch
the reviewer handed over and makes a later sweep easy to follow by eye.

The payload travels with the buckets so a rebuild never has to touch the feed
again, written with one space of indentation while the field list settles.
"""

from __future__ import annotations

import json
import time

from . import Ledger

_MAGIC = "DGB1"


def arrange(records, ledger=None):
    """File every row under its tld; one unit per row and per filing."""
    ledger = ledger if ledger is not None else Ledger()
    buckets = {}
    for record in records:
        ledger.add(1)
        ledger.add(1)
        buckets.setdefault(record["tld"], []).append(record["id"])
    return {
        "records": list(records),
        "by_id": {record["id"]: record for record in records},
        "buckets": buckets,
        "payload": [dict(record) for record in records],
    }


def freeze(index):
    """Write the index out as bytes."""
    payload = {
        "magic": _MAGIC,
        "frozen_at": round(time.time(), 6),
        "rows": index["payload"],
        "buckets": index["buckets"],
    }
    return json.dumps(payload, indent=1, sort_keys=True).encode("utf-8")


def thaw(data):
    """Rebuild an index from :func:`freeze` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("magic") != _MAGIC:
        raise ValueError("unknown index payload")
    records = payload["rows"]
    buckets = {tld: list(ids) for tld, ids in payload["buckets"].items()}
    return {
        "records": list(records),
        "by_id": {record["id"]: record for record in records},
        "buckets": buckets,
        "payload": [dict(record) for record in records],
    }
