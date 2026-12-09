"""Request validation and result assembly.

A request is accepted only when it is a mapping with exactly the three
documented keys: a known shelf name, an integer score floor in
``[0, 1000]`` (booleans rejected) and an integer limit in ``[1, 50]``.
Invalid requests are rejected with a stable reason before any work,
accounting or cache access happens.

Assembly walks the shelf posting list -- it already contains exactly the
records whose noise floor can serve that shelf -- keeps the rows that clear
the floor, orders them best first (score descending, take name ascending as
the tie breaker) and trims to the limit.  This is the same rule as the
engineer's reference table, and :func:`denoisepipe.index.score_of` is the
single score caliber used by both the table and every cached answer.

One meter unit is charged per emitted hit on a cold assembly, so a
limit-one request costs at most one unit; a cache hit performs no measured
work and returns an independent copy of the resident answer.
"""

from __future__ import annotations

from . import Meter
from . import index as index_mod

SCORE_MAX = 1000
LIMIT_MAX = 50
MIN_SCORE_MIN = 0
LIMIT_MIN = 1

_FIELDS = ("shelf", "min_score", "limit")


def validate(spec):
    """Return ``(ok, reason)`` for a request."""
    if not isinstance(spec, dict):
        return False, "bad_spec"
    if set(spec) != set(_FIELDS):
        return False, "bad_keys"

    name = spec["shelf"]
    if not isinstance(name, str) or name not in index_mod.LEVEL_BY_NAME:
        return False, "bad_shelf"

    floor = spec["min_score"]
    if isinstance(floor, bool) or not isinstance(floor, int):
        return False, "bad_floor"
    if not (MIN_SCORE_MIN <= floor <= SCORE_MAX):
        return False, "bad_floor"

    limit = spec["limit"]
    if isinstance(limit, bool) or not isinstance(limit, int):
        return False, "bad_limit"
    if not (LIMIT_MIN <= limit <= LIMIT_MAX):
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
    """Assemble the hits for a validated request.

    Invalid specs yield an empty list; the wiring layer validates first and
    turns a rejection into its ``ok: False`` envelope.
    """
    meter = meter if meter is not None else Meter()
    ok, _reason = validate(spec)
    if not ok:
        return []

    name = spec["shelf"]
    limit = spec["limit"]
    floor = spec["min_score"]
    level = index_mod.LEVEL_BY_NAME[name]

    cached = cache.get(spec)
    if cached is not None:
        return [dict(hit) for hit in cached]

    records = index["records"]
    picked = []
    for record_id in index["postings"][name]:
        record = records[record_id]
        score = index_mod.score_of(record, level)
        if score < floor:
            continue
        picked.append((score, record))

    picked.sort(key=lambda pair: (-pair[0], pair[1]["take"]))
    hits = [_hit(record, name, score) for score, record in picked[:limit]]

    meter.charge(len(hits))
    cache.put(spec, hits)
    # Hand back a copy so a caller mutating the answer cannot corrupt the
    # resident that later replays share.
    return [dict(hit) for hit in hits]
