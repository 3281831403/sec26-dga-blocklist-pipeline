"""Bounded store for answered question lists.

Keys are the pair a reviewer asks with.  When the store is full one resident is
dropped at random, which keeps admission unbiased while the mix of tlds shifts
through a review session.

Rows come back exactly as they were stored: the lists are already built and
copying them on every probe would spend the work the store was meant to save.
"""

from __future__ import annotations

import random

_RNG = random.Random(20261119)


class Cache:
    """A small key/value store with a resident cap."""

    def __init__(self, capacity=6):
        self.capacity = int(capacity)
        self._data = {}
        self.hits = 0
        self.misses = 0

    def probe(self, key):
        if key in self._data:
            self.hits += 1
            return self._data[key]
        self.misses += 1
        return None

    def remember(self, key, hits):
        if key not in self._data and len(self._data) > self.capacity:
            self._data.pop(_RNG.choice(sorted(self._data)))
        self._data[key] = hits

    def stats(self):
        return {"hits": self.hits, "misses": self.misses, "size": len(self._data)}

    def keys(self):
        return sorted(self._data)
