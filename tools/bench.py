"""Print the current value of every counted target next to its threshold.

Run from the repository root::

    python tools/bench.py

The batch is generated here, so the numbers move only when the implementation
moves.  Every line is one target: current value, comparison, threshold, verdict.
The last line is the same set of numbers in machine readable form.
"""

from __future__ import annotations

import gc
import json
import random
import re
import sys
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from dgabl import Ledger, index, pipeline  # noqa: E402

CORPUS = 360
BAD = 18
QUERIES = 30
CAPACITY = 6

LARGE_CORPUS = 3600
LARGE_BAD = 180
LARGE_QUERIES = 300

ACC_MIN = 0.95
QOPS_MAX = 208
QOPS_ONE_MAX = 79
WARM_RATIO_MAX = 0.05
BYTES_MAX = 25753
BUILD_MAX = 2174
LARGE_QOPS_MAX = 2749
LARGE_MEM_MAX = 2293691
ACCEPTED = CORPUS - BAD
LARGE_ACCEPTED = LARGE_CORPUS - LARGE_BAD

TLDS = ("com", "net", "io", "xyz", "top", "info")
REGISTRARS = ("alpine-reg", "bluefin", "cobalt-ltd", "delta-names", "eastwave", "fjord-dom")
STATUSES = ("nx", "a", "aaaa")
WORDS = ("amber", "birch", "cedar", "dune", "ember", "fern", "grove", "harbor",
         "isle", "juniper", "kelp", "larch", "meadow", "north", "oak", "pine",
         "quarry", "ridge", "stone", "tide", "umber", "vale", "willow", "yarrow")
CHARS = "abcdefghijklmnopqrstuvwxyz0123456789"

_DIGIT = re.compile(r"^[0-9]+$")
_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$")
_HANDLE = re.compile(r"^[a-z][a-z0-9-]{2,19}$")
_TLD = re.compile(r"^[a-z]{2,12}$")

EXPECTED_FIELDS = {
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
}


def risk_ref(label):
    digits = sum(1 for char in label if char.isdigit())
    hyphens = label.count("-")
    vowels = sum(1 for char in label if char in "aeiou")
    return digits * 3 + hyphens * 4 + max(0, len(label) - 18) + max(0, 6 - vowels) * 2


def make_rows(seed, n):
    """Deterministic batch of well formed registrar rows."""
    rng = random.Random(seed)
    stamp = 1700000000
    out = []
    for _ in range(n):
        stamp += rng.randint(1, 7)
        tld = rng.choice(TLDS)
        if rng.random() < 0.45:
            width = rng.choice((10, 12, 14, 16, 18, 20, 24))
            label = "".join(rng.choice(CHARS) for _ in range(width))
            if rng.random() < 0.25:
                spot = rng.randint(1, len(label) - 2)
                label = label[:spot] + "-" + label[spot + 1:]
        else:
            label = rng.choice(WORDS) + (str(rng.randint(0, 99)) if rng.random() < 0.4 else "")
        out.append(
            "%d,%s,%s.%s,%s"
            % (stamp, rng.choice(REGISTRARS), label, tld, rng.choice(STATUSES))
        )
    return out


def bad_lines():
    """Eighteen broken rows, spread over the five refusal codes."""
    t = "1700000000"
    r = "alpine-reg"
    return [
        "no-commas-here",
        "%s,%s,example.com" % (t, r),
        "%s,%s,example.com,a,extra" % (t, r),
        "",
        "170000000,%s,example.com,a" % r,
        "1950000000,%s,example.com,a" % r,
        "17000000x00,%s,example.com,a" % r,
        "1600000000000,%s,example.com,a" % r,
        "%s,ALPINE,example.com,a" % t,
        "%s,-reg,example.com,a" % t,
        "%s,ab,example.com,a" % t,
        "%s,%s,localhost,a" % (t, r),
        "%s,%s,-bad.example.com,a" % (t, r),
        "%s,%s,bad..example.com,a" % (t, r),
        "%s,%s,%s.example.com,a" % (t, r, "k" * 41),
        "%s,%s,bad_.example.com,a" % (t, r),
        "%s,%s,example.com,nxdomain" % (t, r),
        "%s,%s,example.com," % (t, r),
    ]


def malformed_24():
    """Twenty four broken rows: five / five / five / five / four by code."""
    t = "1700000000"
    r = "alpine-reg"
    return [
        "no-commas-at-all",
        "%s,%s,example.com" % (t, r),
        "%s,%s,example.com,a,extra" % (t, r),
        "",
        ";;;",
        "170000000,%s,example.com,a" % r,
        "1950000000,%s,example.com,a" % r,
        "17000000x00,%s,example.com,a" % r,
        "1600000000000,%s,example.com,a" % r,
        "abcdefghij,%s,example.com,a" % r,
        "%s,ALPINE,example.com,a" % t,
        "%s,-reg,example.com,a" % t,
        "%s,ab,example.com,a" % t,
        "%s,%s,example.com,a" % ("1700000000x", r),
        "%s,%s,ExAmPle.com,a" % (t, r),
        "%s,%s,localhost,a" % (t, r),
        "%s,%s,-bad.example.com,a" % (t, r),
        "%s,%s,bad..example.com,a" % (t, r),
        "%s,%s,%s.example.com,a" % (t, r, "k" * 41),
        "%s,%s,bad_.example.com,a" % (t, r),
        "%s,%s,example.com,nxdomain" % (t, r),
        "%s,%s,example.com," % (t, r),
        "%s,%s,example.com,A" % (t, r),
        "%s,%s,example.com,aaaaa" % (t, r),
    ]


def batch_with_rejects(seed, total, bad):
    """A batch of ``total`` rows that carries ``bad`` broken ones."""
    good = make_rows(seed, total - bad)
    half = len(good) // 2
    noisy = bad_lines() * (bad // len(bad_lines()))
    return good[:half] + noisy + good[half:]


def parse_reference(lines):
    """Independent reading of a batch, used as ground truth."""
    records = []
    for line in lines:
        parts = line.strip().split(",")
        if len(parts) != 4:
            continue
        stamp_text, registrar, domain, status = parts
        if len(stamp_text) != 10 or not _DIGIT.match(stamp_text):
            continue
        stamp = int(stamp_text)
        if not 1600000000 <= stamp <= 1900000000:
            continue
        if not _HANDLE.match(registrar):
            continue
        if len(domain) > 120:
            continue
        labels = domain.split(".")
        if len(labels) < 2:
            continue
        if any(not label or len(label) > 40 or not _LABEL.match(label) for label in labels):
            continue
        if not _TLD.match(labels[-1]):
            continue
        if status not in STATUSES:
            continue
        records.append(
            {
                "id": len(records),
                "stamp": stamp,
                "registrar": registrar,
                "domain": domain,
                "label": labels[0],
                "tld": labels[-1],
                "risk": risk_ref(labels[0]),
            }
        )
    return records


def reference_rows(records, spec):
    rows = [
        {
            "id": row["id"],
            "stamp": row["stamp"],
            "registrar": row["registrar"],
            "domain": row["domain"],
            "risk": row["risk"],
        }
        for row in records
        if row["tld"] == spec["tld"] and row["risk"] >= spec["floor"]
    ]
    rows.sort(key=lambda item: (-item["risk"], item["domain"], item["id"]))
    return rows[: spec["limit"]]


def make_specs(seed, n, limit=5):
    rng = random.Random(seed)
    return [
        {"tld": rng.choice(TLDS), "floor": rng.choice((0, 8, 16, 24)), "limit": limit}
        for _ in range(n)
    ]


def f1(got, want):
    got_ids = {row["id"] for row in got}
    want_ids = {row["id"] for row in want}
    if not want_ids:
        return 1.0 if not got_ids else 0.0
    if not got_ids:
        return 0.0
    common = len(got_ids & want_ids)
    if not common:
        return 0.0
    precision = common / len(got_ids)
    recall = common / len(want_ids)
    return 2 * precision * recall / (precision + recall)


def ids(rows):
    return [row["id"] for row in rows]


BAD_SPECS = [
    "not a question",
    None,
    5,
    {},
    {"tld": "com", "floor": 0},
    {"tld": "com", "floor": 0, "limit": 5, "extra": 1},
    {"tld": "", "floor": 0, "limit": 5},
    {"tld": "c0m", "floor": 0, "limit": 5},
    {"tld": "com", "floor": -1, "limit": 5},
    {"tld": "com", "floor": 121, "limit": 5},
    {"tld": "com", "floor": 0, "limit": 0},
    {"tld": "com", "floor": 0, "limit": 41},
    {"tld": "com", "floor": True, "limit": 5},
    {"tld": 3, "floor": 0, "limit": 5},
]



def rows():
    out = []
    lines = batch_with_rejects(21, CORPUS, BAD)
    reference = parse_reference(lines)

    ledger = Ledger()
    state = pipeline.load_batch(lines, capacity=CAPACITY, ledger=ledger)
    out.append(("intake+index units", ledger.spent, "<=", BUILD_MAX))
    report = pipeline.digest(state)
    out.append(("accepted rows", report["accepted"], "==", ACCEPTED))
    out.append(("dump bytes", len(index.freeze(state["index"])), "<=", BYTES_MAX))

    asked = pipeline.load_batch(lines, capacity=CAPACITY)
    scores = []
    for spec in make_specs(31, QUERIES):
        scores.append(f1(pipeline.lookup(asked, spec)["rows"], reference_rows(reference, spec)))
    out.append(("mean overlap", round(sum(scores) / len(scores), 4), ">=", ACC_MIN))
    out.append(("question units", asked["ledger"].spent, "<=", QOPS_MAX))

    tight = pipeline.load_batch(lines, capacity=CAPACITY)
    for spec in make_specs(32, QUERIES, limit=1):
        pipeline.lookup(tight, spec)
    out.append(("cap1 units", tight["ledger"].spent, "<=", QOPS_ONE_MAX))

    warm = pipeline.load_batch(lines, capacity=CAPACITY)
    warm_specs = [
        {"tld": TLDS[position % 6], "floor": (0, 8, 16, 24)[position % 4], "limit": 5}
        for position in range(CAPACITY)
    ]
    before = warm["ledger"].spent
    first = [pipeline.lookup(warm, spec)["rows"] for spec in warm_specs]
    first_cost = warm["ledger"].spent - before
    before = warm["ledger"].spent
    second = [pipeline.lookup(warm, spec)["rows"] for spec in warm_specs]
    second_cost = warm["ledger"].spent - before
    out.append(("warm ratio", round(0.0 if not first_cost else second_cost / first_cost, 3),
                "<=", WARM_RATIO_MAX))
    wrong = sum(
        1 for spec, rows_ in zip(warm_specs, second)
        if ids(rows_) != ids(reference_rows(reference, spec))
    )
    out.append(("warm mismatch", wrong + (0 if first == second else 1), "==", 0))

    large_lines = batch_with_rejects(71, LARGE_CORPUS, LARGE_BAD)
    large_reference = parse_reference(large_lines)
    large = pipeline.load_batch(large_lines, capacity=CAPACITY)
    large_scores = []
    for spec in make_specs(201, LARGE_QUERIES):
        large_scores.append(
            f1(pipeline.lookup(large, spec)["rows"], reference_rows(large_reference, spec))
        )
    out.append(("tenfold overlap", round(sum(large_scores) / len(large_scores), 4),
                ">=", ACC_MIN))
    out.append(("tenfold units", large["ledger"].spent, "<=", LARGE_QOPS_MAX))

    memory_lines = batch_with_rejects(72, LARGE_CORPUS, LARGE_BAD)
    memory_specs = make_specs(202, 90)
    gc.collect()
    tracemalloc.start()
    memory_state = pipeline.load_batch(memory_lines, capacity=CAPACITY)
    for spec in memory_specs:
        pipeline.lookup(memory_state, spec)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    out.append(("tenfold peak", peak, "<=", LARGE_MEM_MAX))

    faulty = pipeline.load_batch(bad_lines())
    out.append(("faulty refused", pipeline.digest(faulty)["rejected"], "==", BAD))

    probe = pipeline.load_batch(make_rows(22, 90), capacity=CAPACITY)
    leaked = 0
    for spec in BAD_SPECS[:12]:
        try:
            answer = pipeline.lookup(probe, spec)
            if answer.get("ok"):
                leaked += 1
        except Exception:
            leaked += 1
    out.append(("invalid accepted", leaked, "==", 0))

    one = pipeline.load_batch(make_rows(23, CORPUS), capacity=CAPACITY)
    two = pipeline.load_batch(make_rows(23, CORPUS), capacity=CAPACITY)
    out.append(("same dump", 1 if index.freeze(one["index"]) == index.freeze(two["index"]) else 0, "==", 1))
    out.append(("same summary", 1 if pipeline.digest_text(one) == pipeline.digest_text(two) else 0, "==", 1))
    out.append(("summary keys", len(pipeline.digest(one)), "==", len(EXPECTED_FIELDS)))
    return out


def main():
    print("%-22s %14s   %-10s %s" % ("target", "value", "threshold", "verdict"))
    failures = 0
    try:
        measured = rows()
    except Exception as exc:  # pragma: no cover - the shipped build can raise
        print("measurement failed: %r" % (exc,))
        return 1
    metrics = {}
    for name, value, op, limit in measured:
        if op == "<=":
            ok = value <= limit
        elif op == ">=":
            ok = value >= limit
        else:
            ok = value == limit
        failures += 0 if ok else 1
        metrics[name] = value
        print("%-22s %14s   %-10s %s" % (name, value, op + " " + str(limit), "PASS" if ok else "FAIL"))
    print("\n%d/%d targets met" % (len(measured) - failures, len(measured)))
    print("METRICS " + json.dumps(metrics, sort_keys=True))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
