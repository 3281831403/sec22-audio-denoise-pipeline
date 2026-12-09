"""Noise estimates and noise-shelf postings.

The four shelves are the recording levels the engineer grades against.  A
record can serve a shelf only when its noise floor is at least as quiet as
the shelf budget (``record["db"] <= level["db"]``); it is then filed under
that shelf's posting list.  Postings keep acceptance (record id) order, so
their ids are strictly increasing and the archive can delta-encode them.

The score is the engineer's ground-truth estimate, worked in integer
arithmetic and clamped to ``[0, SCORE_MAX]``::

    off = abs(record["db"] - level["db"])
    score = clamp(1000 - 8 * off, 0, 1000)

Serialisation is a compact canonical binary container (magic ``DNP1``):
the record table (take name, codec byte and every integer field) followed by
one delta-encoded id posting list per shelf.  There are no clock readings,
random values or whitespace, so the same index always writes the same bytes
and ``serialize(deserialize(data)) == data``.

Accounting: one unit is charged per accepted record registered while
building the structure; the per-shelf fan-out is internal to that
registration and stays linear in the sample count.
"""

from __future__ import annotations

from . import Meter

LEVELS = (
    {"name": "studio", "db": -58},
    {"name": "booth", "db": -44},
    {"name": "room", "db": -28},
    {"name": "hall", "db": -12},
)

LEVEL_BY_NAME = {level["name"]: level for level in LEVELS}
LEVEL_NAMES = tuple(level["name"] for level in LEVELS)

SCORE_MAX = 1000

_MAGIC = b"DNP1"
_VERSION = 1

#: Codec byte order matches :data:`denoisepipe.ingest.KINDS`.
_KIND_CODES = {"pcm": 0, "flac": 1, "aac": 2, "opus": 3}
_KIND_NAMES = ("pcm", "flac", "aac", "opus")

#: ``db`` is validated to ``[-80, 0]``; the bias stores it in one byte.
_DB_BIAS = 80


def score_of(record, level):
    """Predicted score for one record at one shelf, in ``[0, 1000]``."""
    off = int(record["db"]) - int(level["db"])
    if off < 0:
        off = -off
    score = 1000 - 8 * off
    if score < 0:
        return 0
    if score > SCORE_MAX:
        return SCORE_MAX
    return int(score)


def feeds(record, level):
    """True when this record's noise floor can serve the shelf at all."""
    return int(record["db"]) <= int(level["db"])


def _structure(records, postings):
    return {
        "records": list(records),
        "levels": [dict(level) for level in LEVELS],
        "postings": postings,
        "indexed": sum(len(ids) for ids in postings.values()),
    }


def build(records, meter=None):
    """File every eligible record under each shelf; one unit per record."""
    meter = meter if meter is not None else Meter()
    postings = {name: [] for name in LEVEL_NAMES}
    for record in records:
        meter.charge(1)
        for level in LEVELS:
            if feeds(record, level):
                postings[level["name"]].append(int(record["id"]))
    return _structure(records, postings)


# --------------------------------------------------------------------------- #
# Canonical compact binary serialisation
# --------------------------------------------------------------------------- #
def _write_varint(out, value):
    value = int(value)
    while value > 0x7F:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    out.append(value)


def _read_varint(data, pos):
    value = 0
    shift = 0
    while True:
        byte = data[pos]
        pos += 1
        value |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            return value, pos
        shift += 7


def serialize(index):
    """Write the index out as deterministic canonical bytes."""
    records = index["records"]
    postings = index["postings"]

    out = bytearray(_MAGIC)
    out.append(_VERSION)
    _write_varint(out, len(records))

    for record in records:
        take = str(record["take"]).encode("utf-8")
        _write_varint(out, len(take))
        out.extend(take)
        out.append(_KIND_CODES[str(record["codec"])])
        out.append(int(record["db"]) + _DB_BIAS)
        _write_varint(out, int(record["hz"]))
        _write_varint(out, int(record["ms"]))
        out.append(int(record["channels"]))

    for level in LEVELS:
        ids = postings[level["name"]]
        _write_varint(out, len(ids))
        previous = 0
        for record_id in ids:
            _write_varint(out, int(record_id) - previous)
            previous = int(record_id)

    return bytes(out)


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    if not isinstance(data, (bytes, bytearray)):
        raise ValueError("unknown index payload")
    data = bytes(data)
    if data[: len(_MAGIC)] != _MAGIC:
        raise ValueError("unknown index payload")
    pos = len(_MAGIC)
    version = data[pos]
    pos += 1
    if version != _VERSION:
        raise ValueError("unsupported index payload version %d" % version)

    record_count, pos = _read_varint(data, pos)
    records = []
    for record_id in range(record_count):
        name_len, pos = _read_varint(data, pos)
        take = data[pos : pos + name_len].decode("utf-8")
        pos += name_len

        codec = _KIND_NAMES[data[pos]]
        pos += 1
        db = data[pos] - _DB_BIAS
        pos += 1
        hz, pos = _read_varint(data, pos)
        ms, pos = _read_varint(data, pos)
        channels = data[pos]
        pos += 1

        records.append(
            {
                "id": record_id,
                "take": take,
                "codec": codec,
                "db": db,
                "hz": hz,
                "ms": ms,
                "channels": channels,
            }
        )

    postings = {}
    for level in LEVELS:
        count, pos = _read_varint(data, pos)
        ids = []
        previous = 0
        for _ in range(count):
            delta, pos = _read_varint(data, pos)
            previous += delta
            ids.append(previous)
        postings[level["name"]] = ids

    if pos != len(data):
        raise ValueError("trailing bytes in index payload")
    return _structure(records, postings)
