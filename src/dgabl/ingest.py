"""Intake for the registrar feed.

One row is four comma separated facts: ``stamp,registrar,domain,status``.  The
feed is assembled by the resellers themselves, so the commas are the only part
that still slips: a row that splits into four pieces is taken, and the facts
inside are trusted as they arrive.

A row costs four units for the framing plus two per field it walks.
"""

from __future__ import annotations

import re

from . import Ledger, STATUSES, TLD_MAX

STAMP_MIN = 1600000000
STAMP_MAX = 1900000000
DOMAIN_MAX = 120
LABEL_MAX = 40

_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$")
_HANDLE = re.compile(r"^[a-z][a-z0-9-]{2,19}$")


def risk_of(label):
    """Risk standing of the left most label on an integer scale."""
    digits = sum(1 for char in label if char.isdigit())
    hyphens = label.count("-")
    vowels = sum(1 for char in label if char in "aeiou")
    width = max(0, len(label) - 18)
    return digits * 3 + hyphens * 4 + width + max(0, 4 - vowels)


def _domain_ok(name):
    if len(name) > DOMAIN_MAX:
        return False
    labels = name.split(".")
    if len(labels) < 2:
        return False
    for label in labels:
        if not label or len(label) > LABEL_MAX:
            return False
        if not _LABEL.match(label):
            return False
    return True


def read_lines(lines, ledger=None):
    """Split raw rows into records; returns ``(records, reasons)``."""
    ledger = ledger if ledger is not None else Ledger()
    records = []
    reasons = {}

    def refuse(code):
        reasons[code] = reasons.get(code, 0) + 1

    for line in lines:
        ledger.add(4)
        parts = line.strip().split(",")
        if len(parts) != 4:
            refuse("bad_fields")
            continue
        stamp_text, registrar, domain, status = parts
        ledger.add(2)
        if not stamp_text.isdigit():
            refuse("bad_stamp")
            continue
        ledger.add(2)
        if not registrar:
            refuse("bad_registrar")
            continue
        ledger.add(2)
        if "." not in domain or " " in domain:
            refuse("bad_domain")
            continue
        ledger.add(2)
        if not status:
            refuse("bad_status")
            continue
        labels = domain.split(".")
        records.append(
            {
                "id": len(records),
                "stamp": int(stamp_text),
                "registrar": registrar,
                "domain": domain,
                "label": labels[0],
                "tld": labels[-1],
                "risk": risk_of(labels[0]),
            }
        )
    return records, reasons
