"""Noise-shelf table, ordered postings and the compact structure archive.

Every accepted record can serve a shelf when its noise floor is at or below
the shelf level (``record["db"] <= level["db"]``).  For each shelf the index
keeps the matching record positions in the exact answer order: score
descending, take name ascending, with the record table order breaking exact
ties (Python's stable sort preserves it).  A request then walks only that
short ordered list and stops at the score floor / trim limit, so query cost
is bounded by the requested limit and does not grow with the corpus.

The archive is a deterministic compact binary container (magic ``DNP2``):
count, then per record a length-prefixed UTF-8 take name, a one-byte codec
enum and varint-encoded numeric fields.  It carries every accepted field,
contains no wall clock or randomness, and a deserialised index re-serialises
to the identical bytes.  Ordering is rebuilt from the records and the fixed
level table on load.

Accounting: one meter unit per filed record in :func:`build`; the query stage
charges per candidate it examines.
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
SCORE_STEP = 8

_MAGIC = b"DNP2"
_CODECS = ("pcm", "flac", "aac", "opus")
_CODEC_ID = {name: i for i, name in enumerate(_CODECS)}
_ID_CODEC = dict(enumerate(_CODECS))


def score_of(record, level):
    """Predicted denoise score for one record at one shelf.

    Ground-truth formula shared with the independent reference reader::

        score = clamp(1000 - 8 * |record.db - level.db|, 0, 1000)

    The result is always an ``int`` in ``[0, 1000]``.
    """
    off = abs(int(record["db"]) - int(level["db"]))
    score = SCORE_MAX - SCORE_STEP * off
    if score < 0:
        return 0
    if score > SCORE_MAX:
        return SCORE_MAX
    return int(score)


def feeds(record, level):
    """True when this record can serve the shelf at all (quiet enough)."""
    return int(record["db"]) <= int(level["db"])


def _order_positions(records, name, positions):
    """Best-first answer order for one shelf's feeding positions."""
    level = LEVEL_BY_NAME[name]
    return sorted(
        positions,
        key=lambda pos: (-score_of(records[pos], level), records[pos]["take"]),
    )


def assemble(records):
    """Build the postings and ordered shelf lists for a record table."""
    postings = {name: [] for name in LEVEL_NAMES}
    for pos, record in enumerate(records):
        for level in LEVELS:
            if feeds(record, level):
                postings[level["name"]].append(pos)
    orders = {
        name: _order_positions(records, name, postings[name])
        for name in LEVEL_NAMES
    }
    return {
        "records": records,
        "levels": [dict(level) for level in LEVELS],
        "postings": postings,
        "orders": orders,
        "indexed": sum(len(ids) for ids in postings.values()),
    }


def build(records, meter=None):
    """File every record under every shelf it can feed.

    One unit is charged per filed record.
    """
    meter = meter if meter is not None else Meter()
    for _record in records:
        meter.charge(1)
    return assemble(records)


# ---------------------------------------------------------------------------
# Compact deterministic binary archive
# ---------------------------------------------------------------------------

def _encode_uvar(value):
    """Encode a non-negative integer as an unsigned LEB128 varint."""
    value = int(value)
    if value < 0:
        raise ValueError("uvar requires a non-negative integer")
    out = bytearray()
    while value >= 0x80:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def _decode_uvar(data, offset):
    result = 0
    shift = 0
    while True:
        byte = data[offset]
        offset += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return result, offset
        shift += 7


def _encode_signed(value):
    """Zig-zag varint for signed integers."""
    value = int(value)
    zigzag = (value << 1) if value >= 0 else ((-value) << 1) - 1
    return _encode_uvar(zigzag)


def _decode_signed(data, offset):
    zigzag, offset = _decode_uvar(data, offset)
    return (zigzag >> 1) ^ -(zigzag & 1), offset


def serialize(index):
    """Write the index structure as deterministic compact bytes."""
    records = index["records"]
    out = bytearray(_MAGIC)
    out += _encode_uvar(len(records))
    for record in records:
        name = str(record["take"]).encode("utf-8")
        out += _encode_uvar(len(name))
        out += name
        codec = record["codec"]
        if codec not in _CODEC_ID:
            raise ValueError("unknown codec in archive: %r" % codec)
        out.append(_CODEC_ID[codec])
        out += _encode_signed(record["db"])
        out += _encode_uvar(record["hz"])
        out += _encode_uvar(record["ms"])
        out += _encode_uvar(record["channels"])
    return bytes(out)


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    if not isinstance(data, (bytes, bytearray)):
        raise ValueError("archive payload must be bytes")
    if bytes(data[: len(_MAGIC)]) != _MAGIC:
        raise ValueError("unknown index payload")
    offset = len(_MAGIC)
    count, offset = _decode_uvar(data, offset)
    records = []
    for pos in range(count):
        name_len, offset = _decode_uvar(data, offset)
        name = bytes(data[offset:offset + name_len]).decode("utf-8")
        offset += name_len
        codec_id = data[offset]
        offset += 1
        if codec_id not in _ID_CODEC:
            raise ValueError("unknown codec id in archive: %d" % codec_id)
        db, offset = _decode_signed(data, offset)
        hz, offset = _decode_uvar(data, offset)
        ms, offset = _decode_uvar(data, offset)
        channels, offset = _decode_uvar(data, offset)
        records.append(
            {
                "id": pos,
                "take": name,
                "codec": _ID_CODEC[codec_id],
                "db": db,
                "hz": hz,
                "ms": ms,
                "channels": channels,
            }
        )
    return assemble(records)
