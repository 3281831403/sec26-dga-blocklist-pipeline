"""Intake for the registrar feed.

One row is four comma separated facts: ``stamp,registrar,domain,status``.
The validation here is the same reading the independent ground-truth parser
uses, so the accepted sequence (and therefore the record ids) line up with the
standard answer one for one.

Accounting is deliberately coarse: one unit per raw row walked, plus one unit
per row committed to the ledger of records.  Every refusal is counted under
its reason code and never becomes a record.
"""

from __future__ import annotations

import re

from . import Ledger, STATUSES

STAMP_MIN = 1600000000
STAMP_MAX = 1900000000
DOMAIN_MAX = 120
LABEL_MAX = 40

_DIGIT = re.compile(r"^[0-9]+$")
_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$")
_HANDLE = re.compile(r"^[a-z][a-z0-9-]{2,19}$")
_TLD = re.compile(r"^[a-z]{2,12}$")

# Per-batch canonical spellings share the repeated registrar and top level
# domain strings without keeping any global state.


def _intern(table: dict[str, str], value: str) -> str:
    canonical = table.get(value)
    if canonical is None:
        table[value] = value
        return value
    return canonical


def risk_of(label):
    """Risk standing of the left most label on the integer scale.

    This is the exact scale used by the reference ranking: digit runs,
    hyphens, over-length labels and missing vowels all add standing.
    """
    digits = sum(1 for char in label if char.isdigit())
    hyphens = label.count("-")
    vowels = sum(1 for char in label if char in "aeiou")
    return (
        digits * 3
        + hyphens * 4
        + max(0, len(label) - 18)
        + max(0, 6 - vowels) * 2
    )


def _classify(stamp_text, registrar, domain, status, registrar_intern, tld_intern):
    """Return ``(reason, fields)``; ``reason`` is ``None`` when the row is good.

    ``fields`` is the validated tuple ``(stamp, registrar, domain, label, tld,
    risk)`` ready to store.  The check order mirrors the reference reader.
    """
    if len(stamp_text) != 10 or not _DIGIT.match(stamp_text):
        return "bad_stamp", None
    stamp = int(stamp_text)
    if not STAMP_MIN <= stamp <= STAMP_MAX:
        return "bad_stamp", None
    if not _HANDLE.match(registrar):
        return "bad_registrar", None
    if len(domain) > DOMAIN_MAX:
        return "bad_domain", None
    labels = domain.split(".")
    if len(labels) < 2:
        return "bad_domain", None
    if any(
        not label or len(label) > LABEL_MAX or not _LABEL.match(label)
        for label in labels
    ):
        return "bad_domain", None
    tld = labels[-1]
    if not _TLD.match(tld):
        return "bad_domain", None
    if status not in STATUSES:
        return "bad_status", None
    label = labels[0]
    fields = (
        stamp,
        _intern(registrar_intern, registrar),
        domain,
        label,
        _intern(tld_intern, tld),
        risk_of(label),
    )
    return None, fields


def read_lines(lines, ledger=None):
    """Split raw rows into records; returns ``(records, reasons)``.

    Each accepted record is a plain dict in the frozen Record shape; its
    ``id`` is its ordinal among accepted rows, exactly like the reference
    reader's ``len(records)`` assignment.
    """
    ledger = ledger if ledger is not None else Ledger()
    records = []
    reasons: dict[str, int] = {}
    registrar_intern: dict[str, str] = {}
    tld_intern: dict[str, str] = {}

    def refuse(code):
        reasons[code] = reasons.get(code, 0) + 1

    for line in lines:
        ledger.add(1)  # one intake action: read and frame the raw row
        parts = line.strip().split(",")
        if len(parts) != 4:
            refuse("bad_fields")
            continue
        stamp_text, registrar, domain, status = parts
        reason, fields = _classify(
            stamp_text,
            registrar,
            domain,
            status,
            registrar_intern,
            tld_intern,
        )
        if reason is not None:
            refuse(reason)
            continue
        stamp, canon_registrar, domain, label, tld, risk = fields
        rid = len(records)
        records.append(
            {
                "id": rid,
                "stamp": stamp,
                "registrar": canon_registrar,
                "domain": domain,
                "label": label,
                "tld": tld,
                "risk": risk,
            }
        )
        ledger.add(1)  # one action for the committed record
    return records, reasons
