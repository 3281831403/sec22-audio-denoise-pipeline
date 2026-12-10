"""Request validation and result assembly.

A request spec is exactly ``{"shelf": str, "min_score": int, "limit": int}``
with the shelf one of the four level names, the floor in ``[0, 1000]`` and
the limit in ``[1, LIMIT_MAX]``; booleans are not integers here.  Anything
else is rejected by :func:`validate` before any state, cache or meter is
touched, so an untenable request can neither produce an answer nor perturb the
run statistics or the archived bytes.

For a valid request the answer is assembled from the shelf's pre-ordered
posting list: candidates are examined best-first, the first score below the
floor ends the walk (scores are non-increasing) and at most ``limit`` hits are
emitted.  One meter unit is charged per candidate examined; cache hits cost
nothing.  The resulting list is the exact reference-caliber answer and is
stored under the full spec key.
"""

from __future__ import annotations

from . import Meter
from . import index as index_mod

SCORE_MAX = 1000
LIMIT_MAX = 50

_SPEC_KEYS = frozenset(("shelf", "min_score", "limit"))


def validate(spec):
    """Return ``(ok, reason)`` for a request spec."""
    if not isinstance(spec, dict):
        return False, "bad_spec"
    if frozenset(spec.keys()) != _SPEC_KEYS:
        return False, "bad_keys"

    name = spec["shelf"]
    if not isinstance(name, str) or name not in index_mod.LEVEL_BY_NAME:
        return False, "bad_shelf"

    floor = spec["min_score"]
    if isinstance(floor, bool) or not isinstance(floor, int):
        return False, "bad_min_score"
    if floor < 0 or floor > SCORE_MAX:
        return False, "bad_min_score"

    limit = spec["limit"]
    if isinstance(limit, bool) or not isinstance(limit, int):
        return False, "bad_limit"
    if limit < 1 or limit > LIMIT_MAX:
        return False, "bad_limit"

    return True, ""


def _hit(record, name, score):
    return {
        "id": record["take"],
        "shelf": name,
        "score": int(score),
        "db": int(record["db"]),
    }


def run(index, cache, spec, meter=None):
    """Assemble the hits for one validated request."""
    meter = meter if meter is not None else Meter()

    cached = cache.get(spec)
    if cached is not None:
        return cached

    name = spec["shelf"]
    floor = spec["min_score"]
    limit = spec["limit"]
    level = index_mod.LEVEL_BY_NAME[name]
    records = index["records"]

    hits = []
    for pos in index["orders"][name]:
        meter.charge(1)  # one unit per candidate examined
        record = records[pos]
        score = index_mod.score_of(record, level)
        if score < floor:
            # The list is best-first by score, so every later entry is below
            # the floor too.
            break
        hits.append(_hit(record, name, score))
        if len(hits) >= limit:
            break

    cache.put(spec, hits)
    return hits
