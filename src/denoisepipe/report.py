"""Run summary.

The summary is the only thing most operators look at, so it stays small and
flat: acceptance/rejection counters, the index placement count, plan and
candidate counters, cache traffic and the three busiest codecs as
``[name, count]`` pairs ranked by count descending then name ascending.

The payload is fully deterministic: no wall-clock reading, no randomness and
no iteration over unordered sets, so two replays of the same batch render
byte-identical text and the rendered JSON parses back to the same report.
"""

from __future__ import annotations

import json


def build(state):
    """Collect the counters for a run."""
    stats = state["stats"]

    per_kind = {}
    for record in state["records"]:
        name = record["codec"]
        per_kind[name] = per_kind.get(name, 0) + 1
    top_codecs = [
        [name, count]
        for name, count in sorted(per_kind.items(), key=lambda item: (-item[1], item[0]))[:3]
    ]

    accepted = int(stats.get("accepted", 0))
    rejected = int(stats.get("rejected", 0))
    cache_stats = state["cache"].stats()
    index_obj = state.get("index", {})

    return {
        "takes": accepted,
        "rejected": rejected,
        "reject_reasons": dict(stats.get("reject_reasons", {})),
        "total": accepted + rejected,
        "indexed": int(index_obj.get("indexed", 0)),
        "plans": int(stats.get("plans", 0)),
        "candidates": int(stats.get("candidates", 0)),
        "cache_hits": int(cache_stats.get("hits", 0)),
        "cache_misses": int(cache_stats.get("misses", 0)),
        "top_codecs": top_codecs,
        "version": "1",
    }


def render(report):
    """Render a summary as deterministic JSON text."""
    return json.dumps(report, indent=1)
