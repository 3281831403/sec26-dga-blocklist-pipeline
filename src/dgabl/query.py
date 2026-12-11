"""Question vetting and row assembly.

A question names a tld, a floor on the risk standing and a cap on rows.  The
shape is strict: exactly the three keys ``tld``, ``floor``, ``limit``, with
``tld`` a 2..12 lowercase letter code, ``floor`` an int in ``[0, 120]`` and
``limit`` an int in ``[1, 40]`` (booleans are not ints here).

Assembly walks the tld bucket that :mod:`dgabl.index` already keeps in answer
order ``(-risk, domain, id)``.  Risks are non-increasing along that order, so
the walk stops as soon as the cap is filled or the floor is passed: the first
``limit`` qualifying rows are exactly the standard answer, and a smaller cap is
always a prefix of a larger one for the same tld/floor.

The ledger charges one unit per cache miss start, one per bucket entry walked
and one per row admitted; cache probes and copies are not charged.  Answers
come back as fresh dicts, so callers may freely mutate the returned list.
"""

from __future__ import annotations

import re

from . import Ledger

RISK_MAX = 120
CAP_MAX = 40

_TLD = re.compile(r"^[a-z]{2,12}$")
_EXACT_KEYS = frozenset(("tld", "floor", "limit"))


def vet(spec):
    """Return ``(ok, reason)`` for a question.

    Every malformed question is rejected without touching state; the caller
    (pipeline) ensures no counters move on a rejection.
    """
    if not isinstance(spec, dict):
        return False, "bad_shape"
    if frozenset(spec.keys()) != _EXACT_KEYS:
        return False, "bad_shape"
    tld = spec["tld"]
    if not isinstance(tld, str) or not _TLD.match(tld):
        return False, "bad_tld"
    floor = spec["floor"]
    if isinstance(floor, bool) or not isinstance(floor, int):
        return False, "bad_floor"
    if not 0 <= floor <= RISK_MAX:
        return False, "bad_floor"
    limit = spec["limit"]
    if isinstance(limit, bool) or not isinstance(limit, int):
        return False, "bad_limit"
    if not 1 <= limit <= CAP_MAX:
        return False, "bad_limit"
    return True, ""


def _hit(record):
    """Project a Record onto the frozen Hit shape (new plain dict)."""
    return {
        "id": record["id"],
        "stamp": record["stamp"],
        "registrar": record["registrar"],
        "domain": record["domain"],
        "risk": record["risk"],
    }


def _clone_rows(rows):
    """Return independent Hit dicts for a canonical answer list."""
    return [dict(row) for row in rows]


def harvest(index, cache, spec, ledger=None):
    """Assemble the rows for an already vetted question.

    The returned list is owned by the caller: it is a fresh projection even
    when the answer was served from the cache.
    """
    ledger = ledger if ledger is not None else Ledger()
    tld = spec["tld"]
    floor = spec["floor"]
    limit = spec["limit"]
    key = (tld, floor, limit)

    cached = cache.probe(key)
    if cached is not None:
        return _clone_rows(cached)

    ledger.add(1)  # one assembly action for the miss
    records = index["records"]
    rows = []
    for rid in index["buckets"].get(tld, ()):  # answer-ordered id list
        ledger.add(1)  # one action per bucket entry walked
        record = records[rid]
        if record["risk"] < floor:
            # Non-increasing risk along the rank order: nothing later qualifies.
            break
        rows.append(_hit(record))
        ledger.add(1)  # one action per admitted row
        if len(rows) >= limit:
            break

    cache.remember(key, rows)
    return _clone_rows(rows)
