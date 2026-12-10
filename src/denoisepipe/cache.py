"""Bounded store for assembled request answers.

The cache key is the full request triple ``(shelf, min_score, limit)``: the
noise tier, the score floor and the trim limit together define one answer
caliber.  Two requests that merely share a shelf must never share a stored
answer, otherwise a floor or limit from one request can leak into another.

The resident set is bounded by ``capacity`` with deterministic FIFO eviction;
``capacity == 0`` means nothing is resident (and the reported size is 0).
Answers are stored as the exact final hit lists produced by the query stage,
so a cache hit and a fresh computation use the same caliber by construction.
"""

from __future__ import annotations


class Cache:
    """A small key/value store with a bounded resident count."""

    def __init__(self, capacity=8):
        self.capacity = max(0, int(capacity))
        self._data = {}
        self.hits = 0
        self.misses = 0

    @staticmethod
    def key_of(spec):
        """Canonical cache key for a validated request spec."""
        return (spec["shelf"], spec["min_score"], spec["limit"])

    def get(self, spec):
        key = self.key_of(spec)
        if key in self._data:
            self.hits += 1
            return self._data[key]
        self.misses += 1
        return None

    def put(self, spec, value):
        key = self.key_of(spec)
        if key in self._data:
            self._data[key] = value
            return
        if self.capacity == 0:
            return
        if len(self._data) >= self.capacity:
            # Deterministic FIFO victim: the oldest resident entry.
            oldest = next(iter(self._data))
            del self._data[oldest]
        self._data[key] = value

    def stats(self):
        return {"hits": self.hits, "misses": self.misses, "size": len(self._data)}

    def keys(self):
        return sorted(self._data)
