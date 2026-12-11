"""Public checks for the DGA blocklist review.

The batch is generated deterministically, so a failure is reproducible.  These
checks pin the contract the counted targets rest on: what a batch reports about
itself, what a row looks like, how the floor narrows a tld, and that a broken
row never reaches the payload.
"""

from __future__ import annotations

import json
import random
import re

from dgabl import pipeline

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



def test_batch_reports_clean_and_broken_rows():
    lines = make_rows(11, 44) + bad_lines()
    state = pipeline.load_batch(lines)
    report = pipeline.digest(state)
    assert report["accepted"] == 44
    assert report["rejected"] == 18
    assert report["records"] == 44
    assert sum(report["reject_reasons"].values()) == 18


def test_row_shape_and_ranking():
    lines = make_rows(12, 150)
    state = pipeline.load_batch(lines)
    spec = {"tld": "com", "floor": 0, "limit": 5}
    answer = pipeline.lookup(state, spec)
    assert answer["ok"] is True
    rows = answer["rows"]
    assert isinstance(rows, list)
    assert len(rows) == 5
    for row in rows:
        assert set(row) == {"id", "stamp", "registrar", "domain", "risk"}
        assert isinstance(row["id"], int) and not isinstance(row["id"], bool)
        assert isinstance(row["risk"], int)
        assert row["domain"].endswith("." + spec["tld"])
    order = [(-row["risk"], row["domain"], row["id"]) for row in rows]
    assert order == sorted(order)


def test_floor_narrows_a_tld():
    lines = make_rows(13, 240)
    reference = parse_reference(lines)
    state = pipeline.load_batch(lines)
    spec = {"tld": "io", "floor": 16, "limit": 7}
    got = [row["id"] for row in pipeline.lookup(state, spec)["rows"]]
    want = [row["id"] for row in reference_rows(reference, spec)]
    assert got == want
    assert all(row["risk"] >= 16 for row in pipeline.lookup(state, spec)["rows"])


def test_broken_rows_stay_out_of_the_payload():
    good = make_rows(14, 30)
    lines = good[:15] + bad_lines() + good[15:]
    state = pipeline.load_batch(lines)
    report = pipeline.digest(state)
    assert report["accepted"] == 30
    assert report["rejected"] == 18
    assert report["records"] == 30


def test_summary_columns():
    lines = make_rows(15, 60)
    state = pipeline.load_batch(lines)
    report = pipeline.digest(state)
    assert set(report) == EXPECTED_FIELDS
    assert report["version"] == "1"
    assert report["accepted"] == 60
    assert isinstance(report["top_tlds"], list)
    assert len(report["top_tlds"]) <= 3
    assert json.loads(pipeline.digest_text(state))["accepted"] == 60
