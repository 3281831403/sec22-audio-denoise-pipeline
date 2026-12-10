"""Intake for raw audio take lines.

A raw line is the six-segment pipe format::

    <take>|<codec>|<db>|<hz>|<ms>|<channels>

The acceptance rules mirror the independent reference reader used by the
measurement and test scripts exactly:

* exactly six ``|``-separated segments (the line is stripped first);
* the take name matches ``[a-z][a-z0-9_-]{1,15}``;
* the codec is one of ``pcm``/``flac``/``aac``/``opus`` after stripping and
  lower-casing;
* each numeric segment matches ``-?[0-9]{1,7}`` and lies inside its documented
  range (db ``[-80, 0]``, hz ``[8000, 192000]``, ms ``[200, 1800000]`` and
  channels ``[1, 16]``).

Every rejected line is counted under a stable per-field reason code and never
becomes a record, so malformed input can neither enter the library nor move
the accepted counters.

Accounting: one meter unit is charged per raw line touched.
"""

from __future__ import annotations

import re

from . import Meter

KINDS = ("pcm", "flac", "aac", "opus")
KIND_SET = frozenset(KINDS)

NAME_PATTERN = re.compile(r"[a-z][a-z0-9_-]{1,15}\Z")
NUMBER_PATTERN = re.compile(r"-?[0-9]{1,7}\Z")

# (field key, inclusive low, inclusive high), in segment order.
FIELD_SPECS = (
    ("db", -80, 0),
    ("hz", 8000, 192000),
    ("ms", 200, 1800000),
    ("channels", 1, 16),
)


def clean_kind(kind):
    """Normalise a codec spelling for storage: stripped and lower-cased."""
    return kind.strip().lower()


def _bump(reasons, code):
    reasons[code] = reasons.get(code, 0) + 1


def parse_number(text):
    """Parse a strict integer token.

    Returns the integer, or ``None`` when the text is not a canonical
    ``-?[0-9]{1,7}`` token (so ``"two"``, ``""`` and ``" 45"`` all fail).
    """
    if not isinstance(text, str) or NUMBER_PATTERN.match(text) is None:
        return None
    return int(text)


def check_line(line):
    """Validate one raw line.

    Returns ``(record_without_id, "")`` for an accepted line or
    ``(None, reason_code)`` for a rejection.  Ids are assigned later in
    acceptance order.
    """
    parts = line.strip().split("|")
    if len(parts) != 6:
        return None, "bad_fields"

    name, kind_text, t_db, t_hz, t_ms, t_channels = parts

    if NAME_PATTERN.match(name) is None:
        return None, "bad_name"

    codec = clean_kind(kind_text)
    if codec not in KIND_SET:
        return None, "bad_codec"

    texts = (t_db, t_hz, t_ms, t_channels)
    values = {}
    for (key, low, high), text in zip(FIELD_SPECS, texts):
        value = parse_number(text)
        if value is None:
            return None, "bad_" + key
        if value < low or value > high:
            return None, "bad_" + key
        values[key] = value

    record = {
        "take": name,
        "codec": codec,
        "db": values["db"],
        "hz": values["hz"],
        "ms": values["ms"],
        "channels": values["channels"],
    }
    return record, ""


def parse_lines(lines, meter=None):
    """Split and validate raw lines into records.

    Returns ``(records, reasons)`` where ``reasons`` maps a short reason code
    to the number of lines dropped for it.  Record ids are assigned in
    acceptance order starting at 0.
    """
    meter = meter if meter is not None else Meter()
    records = []
    reasons = {}
    for line in lines:
        meter.charge(1)
        record, reason = check_line(line)
        if record is None:
            _bump(reasons, reason)
            continue
        record["id"] = len(records)
        records.append(record)
    return records, reasons
