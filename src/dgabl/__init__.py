"""DGA blocklist review pipeline.

Stages pass plain dicts.  These shapes are the frozen contract:

    Record = {"id": int, "stamp": int, "registrar": str, "domain": str,
              "label": str, "tld": str, "risk": int}
    Hit    = {"id": int, "stamp": int, "registrar": str, "domain": str,
              "risk": int}
    Spec   = {"tld": str, "floor": int, "limit": int}

``status`` on the wire is nx, a or aaaa; the tld is the last label of the
domain.

Every stage charges abstract units for what it touches.  A caller may hand in a
:class:`Ledger`; without one the stage charges a throw-away Ledger, so
accounting never survives a call and two runs over one batch read the same.
"""

__all__ = ["Ledger", "STATUSES", "TLD_MAX", "__version__"]

__version__ = "1"

STATUSES = ("nx", "a", "aaaa")
TLD_MAX = 12


class Ledger:
    """Accumulates abstract work units."""

    __slots__ = ("spent",)

    def __init__(self):
        self.spent = 0

    def add(self, amount=1):
        amount = int(amount)
        if amount > 0:
            self.spent += amount

    def wipe(self):
        self.spent = 0

    def __repr__(self):  # pragma: no cover - debugging aid
        return "Ledger(spent=%d)" % self.spent
