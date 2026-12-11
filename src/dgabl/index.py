"""Tld postings over accepted rows.

A review question names a tld, so every row is filed under the last label of
its domain.  Each bucket is kept in the *answer* order: the reference ranking
key ``(-risk, domain, id)``.  With that ordering a question only walks the
prefix that can still matter and the first ``limit`` qualifying rows are
exactly the standard answer.

The archive is a compact, deterministic JSON document: no clock, no random
choice, fixed key set, so writing the same index twice yields byte identical
output and :func:`thaw` restores an index the query stage can work against.
"""

from __future__ import annotations

import json

from . import Ledger

_MAGIC = "DGB1"
_FORMAT = 2


def rank_key(record):
    """Sort key used by the standard answer: risk desc, domain, id asc."""
    return (-record["risk"], record["domain"], record["id"])


def order_buckets(records, buckets):
    """Sort every tld bucket in answer order (in place) and return it."""
    for ids in buckets.values():
        ids.sort(key=lambda rid: rank_key(records[rid]))
    return buckets


def arrange(records, ledger=None):
    """File every row under its tld and order the buckets for answering.

    One ledger unit per filed row and one per bucket ordered.  The records are
    the frozen Record dicts; ``id`` is their ordinal, so ``records[rid]`` is
    the row a bucket id points at.
    """
    ledger = ledger if ledger is not None else Ledger()
    buckets: dict[str, list[int]] = {}
    for record in records:
        ledger.add(1)  # one filing action per accepted row
        buckets.setdefault(record["tld"], []).append(record["id"])
    order_buckets(records, buckets)
    ledger.add(len(buckets))  # one ordering action per tld bucket
    return {
        "records": records,
        "buckets": buckets,
    }


def freeze(index):
    """Write the index out as deterministic, compact bytes."""
    rows = [
        [record["stamp"], record["registrar"], record["domain"], record["risk"]]
        for record in index["records"]
    ]
    payload = {
        "magic": _MAGIC,
        "format": _FORMAT,
        "rows": rows,
        "buckets": index["buckets"],
    }
    return json.dumps(
        payload, separators=(",", ":"), sort_keys=True, ensure_ascii=False
    ).encode("utf-8")


def thaw(data):
    """Rebuild an index from :func:`freeze` output.

    The compact row arrays carry ``[stamp, registrar, domain, risk]``; the id
    is the array position and the remaining Record fields are derived, which
    reproduces the intake reading exactly.  Buckets are re-ordered so the
    restored index answers identically to the one that was frozen.
    """
    payload = json.loads(data.decode("utf-8"))
    if payload.get("magic") != _MAGIC:
        raise ValueError("unknown index payload")
    raw_rows = payload.get("rows", [])
    records = []
    for rid, row in enumerate(raw_rows):
        stamp, registrar, domain, risk = row
        labels = domain.split(".")
        records.append(
            {
                "id": rid,
                "stamp": stamp,
                "registrar": registrar,
                "domain": domain,
                "label": labels[0],
                "tld": labels[-1],
                "risk": risk,
            }
        )
    buckets = {
        tld: [int(rid) for rid in ids]
        for tld, ids in payload.get("buckets", {}).items()
    }
    order_buckets(records, buckets)
    return {
        "records": records,
        "buckets": buckets,
    }
