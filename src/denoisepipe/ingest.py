"""Intake for raw audio take lines.

A line is kept only when an independent reading would keep it: exactly six
pipe separated segments, a take name matching
``[a-z][a-z0-9_-]{1,15}``, a known codec (spelling normalised to lower
case) and four integer fields inside their documented ranges:

    db        noise floor in dBFS,      -80 .. 0
    hz        sample rate,              8000 .. 192000
    ms        duration in milliseconds,  200 .. 1800000
    channels  channel count,            1 .. 16

Every rejection is counted once under a stable short reason code and never
touches the accepted records or any downstream statistic.

Each raw line presented to intake is charged exactly one meter unit (one
line touched); normalisation and validation are part of that touch.
"""

from __future__ import annotations

import re

from . import Meter

KINDS = ("pcm", "flac", "aac", "opus")
_KIND_SET = frozenset(KINDS)

#: Field order and ``(minimum, maximum)`` bounds, matching the recording
#: engineer's reference reading of the batch.
RULES = {
    "db": (-80, 0),
    "hz": (8000, 192000),
    "ms": (200, 1800000),
    "channels": (1, 16),
}
FIELD_ORDER = ("db", "hz", "ms", "channels")

_NAME_RE = re.compile(r"[a-z][a-z0-9_-]{1,15}\Z")
_NUMBER_RE = re.compile(r"-?[0-9]{1,7}\Z")

_SEGMENTS = 6


def clean_kind(kind):
    """Normalise a codec spelling for storage and display."""
    return kind.strip().lower()


def _bump(reasons, code):
    reasons[code] = reasons.get(code, 0) + 1


def check_line(line):
    """Validate one raw line.

    Return ``(record_without_id, "")`` for an accepted line or
    ``(None, reason_code)`` when it must be dropped.  The function is pure
    and never charges a meter.
    """
    parts = line.strip().split("|")
    if len(parts) != _SEGMENTS:
        return None, "bad_fields"

    name, kind_text, t_db, t_hz, t_ms, t_ch = parts

    if not _NAME_RE.match(name):
        return None, "bad_name"

    kind = clean_kind(kind_text)
    if kind not in _KIND_SET:
        return None, "bad_codec"

    texts = (t_db, t_hz, t_ms, t_ch)
    values = {}
    for field, text in zip(FIELD_ORDER, texts):
        if not _NUMBER_RE.match(text):
            return None, "bad_" + field
        value = int(text)
        low, high = RULES[field]
        if not low <= value <= high:
            return None, "bad_" + field
        values[field] = value

    record = {"take": name, "codec": kind}
    record.update(values)
    return record, ""


def parse_lines(lines, meter=None):
    """Split and validate raw lines into records.

    Returns ``(records, reasons)``.  ``reasons`` maps a short code to the
    number of lines dropped for it; ids are assigned in acceptance order
    starting at 0.
    """
    meter = meter if meter is not None else Meter()
    records = []
    reasons = {}
    for line in lines:
        meter.charge(1)
        payload, reason = check_line(line)
        if payload is None:
            _bump(reasons, reason)
            continue
        payload["id"] = len(records)
        records.append(payload)
    return records, reasons
