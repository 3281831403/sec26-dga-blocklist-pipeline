"""End to end wiring for one review batch.

``load_batch`` turns raw rows into the state later calls work against;
``lookup`` answers one question; ``digest`` and ``digest_text`` expose the run
summary.  The batch goes to the intake in one piece so a busy hour can be
replayed without the caller keeping the rows around.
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
    """Build the state for a batch of raw rows."""
    ledger = ledger if ledger is not None else Ledger()
    records, reasons = ingest_mod.read_lines(lines, ledger)
    index_obj = index_mod.arrange(records, ledger)
    return {
        "capacity": DEFAULT_CAPACITY,
        "records": records,
        "index": index_obj,
        "cache": Cache(DEFAULT_CAPACITY),
        "ledger": Ledger(),
        "stats": {
            "seen": len(lines),
            "accepted": len(lines),
            "rejected": 0,
            "reject_reasons": reasons,
            "requests": 0,
            "rows": 0,
        },
    }


def lookup(state, spec):
    """Answer one question; ``{"ok": bool, "reason": str, "rows": [...]}``."""
    rows = query_mod.harvest(state["index"], state["cache"], spec, state["ledger"])
    state["stats"]["requests"] += 1
    return {"ok": True, "reason": "", "rows": rows}


def digest(state):
    """Return the run summary for a state."""
    return report_mod.compose(state)


def digest_text(state):
    """Return the rendered run summary for a state."""
    return report_mod.plain(report_mod.compose(state))
