"""Question vetting and row assembly.

A question names a tld, a floor on the risk standing and a cap on rows.  Vet
stays light: the caller is the review entry point and the segments are typed
there, so only the shape of the question is looked at.

Assembly sweeps the tld bucket for rows over the floor, keeps them in arrival
order and trims to the cap, so a cap never looks at more rows than asked for.
"""

from __future__ import annotations

import re

from . import Ledger

RISK_MAX = 120
CAP_MAX = 40

_TLD = re.compile(r"^[a-z]{2,12}$")


def vet(spec):
    """Return ``(ok, reason)`` for a question."""
    if not isinstance(spec, dict):
        return False, "bad_shape"
    tld = spec.get("tld")
    if not isinstance(tld, str) or not tld:
        return False, "bad_tld"
    floor = spec.get("floor")
    if isinstance(floor, bool) or not isinstance(floor, int):
        return False, "bad_floor"
    limit = spec.get("limit")
    if isinstance(limit, bool) or not isinstance(limit, int):
        return False, "bad_limit"
    return True, ""


def _hit(record):
    return {
        "id": record["id"],
        "stamp": record["stamp"],
        "registrar": record["registrar"],
        "domain": record["domain"],
        "risk": record["risk"],
    }


def harvest(index, cache, spec, ledger=None):
    """Assemble the rows for an already vetted question."""
    ledger = ledger if ledger is not None else Ledger()
    tld = spec["tld"]
    floor = spec["floor"]
    limit = spec["limit"]
    key = (tld, limit)
    cached = cache.probe(key)
    if cached is not None:
        return cached
    ledger.add(1)
    rows = []
    by_id = index["by_id"]
    for rid in index["buckets"].get(tld, ()):
        ledger.add(1)
        record = by_id[rid]
        if record["risk"] >= floor:
            rows.append(_hit(record))
            ledger.add(1)
    rows.sort(key=lambda row: row["id"])
    del rows[limit:]
    cache.remember(key, rows)
    return rows
