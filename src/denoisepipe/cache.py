"""Bounded store for assembled request results.

The key of an entry is the full request -- shelf, score floor and limit all
decide the result list, so two requests sharing only a shelf never share an
entry.  When the store is full the oldest resident is evicted first (FIFO);
insertion order is deterministic, so replaying the same batch yields the
same residents and answers.  A capacity of zero (or below) never retains
anything.

Values are owned by the store; callers receive copies from
:mod:`denoisepipe.query` and can never mutate a resident in place.
"""

from __future__ import annotations


class Cache:
    """A small key/value store with a bounded resident count."""

    def __init__(self, capacity=8):
        self.capacity = int(capacity)
        self._data = {}
        self.hits = 0
        self.misses = 0

    @staticmethod
    def key_of(spec):
        return (spec.get("shelf"), spec.get("min_score"), spec.get("limit"))

    def get(self, spec):
        key = self.key_of(spec)
        if key in self._data:
            self.hits += 1
            return self._data[key]
        self.misses += 1
        return None

    def put(self, spec, value):
        if self.capacity <= 0:
            return
        key = self.key_of(spec)
        if key not in self._data:
            while len(self._data) >= self.capacity:
                oldest = next(iter(self._data))
                del self._data[oldest]
        self._data[key] = value

    def stats(self):
        return {"hits": self.hits, "misses": self.misses, "size": len(self._data)}

    def keys(self):
        return sorted(self._data, key=repr)
