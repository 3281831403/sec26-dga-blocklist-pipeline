"""Bounded store for answered question lists.

Keys are the full question identity ``(tld, floor, limit)``; the floor is
part of the key, so two questions that share a tld and cap but differ in the
risk floor never alias.

The resident cap is exact: at most ``capacity`` answers are retained and the
least recently probed resident is evicted.  A capacity of ``0`` disables the
store.  Eviction policy can never change an answer: assembly is a pure
function of the index and the spec, and the cache only memoises it.

The store keeps canonical answer tuples; callers always receive freshly built
row dicts (see :mod:`dgabl.query`), so mutating a returned list cannot touch a
later answer.
"""

from __future__ import annotations

from collections import OrderedDict


class Cache:
    """A small LRU key/value store with a hard resident cap."""

    def __init__(self, capacity=6):
        self.capacity = int(capacity)
        self._data: "OrderedDict[tuple, object]" = OrderedDict()
        self.hits = 0
        self.misses = 0

    def probe(self, key):
        """Return the cached value, or ``None`` on a miss.

        A hit refreshes the key's recency.  Counters move here so the summary
        can report hit/miss tallies without the query stage knowing them.
        """
        if key in self._data:
            self._data.move_to_end(key)
            self.hits += 1
            return self._data[key]
        self.misses += 1
        return None

    def remember(self, key, value):
        """Store ``key -> value``, evicting the LRU resident when full."""
        if self.capacity <= 0:
            return
        if key in self._data:
            self._data.move_to_end(key)
            self._data[key] = value
            return
        while len(self._data) >= self.capacity:
            self._data.popitem(last=False)
        self._data[key] = value

    def stats(self):
        return {"hits": self.hits, "misses": self.misses, "size": len(self._data)}

    def keys(self):
        return sorted(self._data)
