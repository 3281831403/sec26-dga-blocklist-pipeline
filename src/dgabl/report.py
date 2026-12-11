"""Run summary.

The summary is the fixed eleven-column contract: intake counters, the reason
ledger, index shape, request/row tallies, cache counters, the busiest tlds and
the schema version.  It contains no wall-clock or random value, so building the
same batch twice renders byte identical text and rejecting a malformed
question (which never touches state) leaves the text untouched.
"""

from __future__ import annotations

import json

from . import __version__

FIELDS = (
    "accepted",
    "rejected",
    "reject_reasons",
    "records",
    "tlds",
    "requests",
    "rows",
    "cache_hits",
    "cache_misses",
    "top_tlds",
    "version",
)


def compose(state):
    """Collect the counters for a run into the fixed eleven-column report."""
    stats = state.get("stats", {})
    index = state.get("index", {})
    cache = state.get("cache")
    buckets = index.get("buckets", {})

    reject_reasons = {
        code: int(count)
        for code, count in stats.get("reject_reasons", {}).items()
    }
    bucket_sizes = {tld: len(ids) for tld, ids in buckets.items()}
    # Busiest tlds first; ties broken by tld name so the column is canonical.
    top_tlds = [
        tld
        for tld, _ in sorted(
            bucket_sizes.items(), key=lambda item: (-item[1], item[0])
        )[:3]
    ]

    accepted = int(stats.get("accepted", stats.get("seen", 0)))
    return {
        "accepted": accepted,
        "rejected": int(stats.get("rejected", 0)),
        "reject_reasons": reject_reasons,
        "records": int(stats.get("records", accepted)),
        "tlds": len(buckets),
        "requests": int(stats.get("requests", 0)),
        "rows": int(stats.get("rows", 0)),
        "cache_hits": int(getattr(cache, "hits", 0)),
        "cache_misses": int(getattr(cache, "misses", 0)),
        "top_tlds": top_tlds,
        "version": __version__,
    }


def plain(report):
    """Render a summary as deterministic JSON text."""
    return json.dumps(report, indent=1)
