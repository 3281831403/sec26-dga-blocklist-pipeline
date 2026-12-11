"""End to end wiring for one review batch.

``load_batch`` turns raw rows into the state later calls work against;
``lookup`` answers one question (malformed questions are rejected without
touching any counter); ``digest`` and ``digest_text`` expose the run summary.
``dump``/``restore`` move the index through the deterministic archive bytes.

The build ledger (optionally supplied by the caller) accounts for intake and
indexing only; query work is accumulated on a fresh ledger held by the state,
so the two counted phases never mix.
"""

from __future__ import annotations

from . import Ledger
from .cache import Cache
from . import index as index_mod
from . import ingest as ingest_mod
from . import query as query_mod
from . import report as report_mod

DEFAULT_CAPACITY = 6


def load_batch(lines, capacity=DEFAULT_CAPACITY, ledger=None):
    """Build the state for a batch of raw rows.

    ``capacity`` is the hot-path answer cache resident cap (``0`` disables
    caching); it is honoured rather than forced to the default.
    """
    build_ledger = ledger if ledger is not None else Ledger()
    records, reasons = ingest_mod.read_lines(lines, build_ledger)
    index_obj = index_mod.arrange(records, build_ledger)
    accepted = len(records)
    seen = len(lines)
    return {
        "capacity": int(capacity),
        "records": records,
        "index": index_obj,
        "cache": Cache(int(capacity)),
        "ledger": Ledger(),
        "stats": {
            "seen": seen,
            "accepted": accepted,
            "rejected": seen - accepted,
            "reject_reasons": reasons,
            "requests": 0,
            "rows": 0,
        },
    }


def lookup(state, spec):
    """Answer one question; ``{"ok": bool, "reason": str, "rows": [...]}``.

    A malformed spec is refused up front: no ledger, cache or statistic moves
    and the returned rows list is empty.
    """
    ok, reason = query_mod.vet(spec)
    if not ok:
        return {"ok": False, "reason": reason, "rows": []}

    cache = state.get("cache")
    if cache is None:
        cache = Cache(int(state.get("capacity", DEFAULT_CAPACITY)))
        state["cache"] = cache
    ledger = state.get("ledger")
    if ledger is None:
        ledger = Ledger()
        state["ledger"] = ledger
    stats = state.get("stats")
    if not isinstance(stats, dict):
        stats = {}
        state["stats"] = stats
    stats.setdefault("requests", 0)
    stats.setdefault("rows", 0)

    rows = query_mod.harvest(state["index"], cache, spec, ledger)
    stats["requests"] += 1
    stats["rows"] += len(rows)
    return {"ok": True, "reason": "", "rows": rows}


def digest(state):
    """Return the run summary for a state."""
    return report_mod.compose(state)


def digest_text(state):
    """Return the rendered run summary for a state."""
    return report_mod.plain(report_mod.compose(state))


def dump(state):
    """Serialize a state's index to deterministic archive bytes."""
    return index_mod.freeze(state["index"])


def restore(data, capacity=DEFAULT_CAPACITY):
    """Rebuild a queryable state from :func:`dump` / :func:`index.freeze` bytes."""
    index_obj = index_mod.thaw(data)
    accepted = len(index_obj["records"])
    return {
        "capacity": int(capacity),
        "records": index_obj["records"],
        "index": index_obj,
        "cache": Cache(int(capacity)),
        "ledger": Ledger(),
        "stats": {
            "seen": accepted,
            "accepted": accepted,
            "rejected": 0,
            "reject_reasons": {},
            "requests": 0,
            "rows": 0,
        },
        "restored": True,
    }
