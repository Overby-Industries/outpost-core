"""OTF-1 timestamps: read and written the way telemetry-protocol defines them.

OTF-1 (telemetry-protocol, schema/otf-1.schema.json and docs/canonical-form.md)
takes an RFC 3339 instant with an uppercase T, a `Z` or a numeric offset, an
optional fraction, and a date and time that really exist. A seconds value of
60 is a leap second. Only instants whose UTC year is 0000 to 9999 are valid,
because nothing else has a four-digit `Z` form to be written back in.

`parse_ms` follows telemetry-protocol's `tools/validate.py` rule for rule, so
outpost-core and the fleet agree on which timestamps are real. `fmt` writes
the canonical form: UTC, `Z`, and `.mmm` only when the milliseconds are not
zero.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Optional

_RFC3339 = re.compile(
    r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})"
    r"(?:\.([0-9]+))?(?:Z|([+-])([0-9]{2}):([0-9]{2}))"
)
_DAYS_IN_MONTH = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_MS = timedelta(milliseconds=1)


def _days_from_civil(year: int, month: int, day: int) -> int:
    """Days from 1970-01-01 to a proleptic-Gregorian date (any year)."""
    year -= month <= 2
    era = (year if year >= 0 else year - 399) // 400
    year_of_era = year - era * 400
    day_of_year = (153 * (month - 3 if month > 2 else month + 9) + 2) // 5 + day - 1
    day_of_era = year_of_era * 365 + year_of_era // 4 - year_of_era // 100 + day_of_year
    return era * 146097 + day_of_era - 719468


# 0000-01-01T00:00:00Z through 9999-12-31T23:59:59.999Z.
EARLIEST_MS = _days_from_civil(0, 1, 1) * 86400000
LATEST_MS = _days_from_civil(10000, 1, 1) * 86400000 - 1


def parse_ms(text: str) -> Optional[int]:
    """An OTF-1 timestamp as milliseconds since the Unix epoch, or None if it
    is not a valid OTF-1 timestamp. A fraction finer than a millisecond is
    truncated; a leap second reads as the first instant of the next minute."""
    if not isinstance(text, str):
        return None
    match = _RFC3339.fullmatch(text)
    if not match:
        return None
    year, month, day, hour, minute, second = (int(g) for g in match.groups()[:6])
    fraction, sign, offset_hour, offset_minute = match.groups()[6:]
    leap = (year % 4 == 0 and year % 100 != 0) or year % 400 == 0
    if not 1 <= month <= 12:
        return None
    days_in_month = 29 if month == 2 and leap else _DAYS_IN_MONTH[month - 1]
    if not 1 <= day <= days_in_month or hour > 23 or minute > 59 or second > 60:
        return None
    offset = 0
    if sign is not None:
        if int(offset_hour) > 23 or int(offset_minute) > 59:
            return None
        offset = int(offset_hour) * 60 + int(offset_minute)
        if sign == "-":
            offset = -offset
    ms = int((fraction or "0")[:3].ljust(3, "0"))
    seconds = hour * 3600 + minute * 60 + second - offset * 60
    instant = _days_from_civil(year, month, day) * 86400000 + seconds * 1000 + ms
    # An offset can carry a written year of 0000 or 9999 past what four digits
    # can say (9999-12-31T23:59:59-01:00 is in the year 10000 UTC).
    if not EARLIEST_MS <= instant <= LATEST_MS:
        return None
    return instant


def to_ms(dt: datetime) -> int:
    """A timezone-aware datetime as milliseconds since the Unix epoch
    (sub-millisecond precision is truncated)."""
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("OTF-1 instants need a timezone-aware datetime")
    return (dt - _EPOCH) // _MS


def parse(s: str) -> datetime:
    """An OTF-1 timestamp as a UTC datetime. Raises ValueError if it is not a
    valid OTF-1 timestamp, or if it is valid but before 0001-01-01 (which a
    Python datetime cannot hold; compare with `parse_ms` instead)."""
    ms = parse_ms(s)
    if ms is None:
        raise ValueError(f"not an OTF-1 timestamp: {s!r}")
    try:
        return _EPOCH + ms * _MS
    except OverflowError:
        raise ValueError(f"OTF-1 timestamp before year 1: {s!r}") from None


def fmt(dt: datetime) -> str:
    """The canonical OTF-1 form of an instant. Raises ValueError for an
    instant whose UTC year has more than four digits."""
    ms = to_ms(dt)
    if not EARLIEST_MS <= ms <= LATEST_MS:
        raise ValueError(f"{dt!r} has no four-digit UTC year, so no OTF-1 form")
    utc = _EPOCH + ms * _MS
    out = (f"{utc.year:04d}-{utc.month:02d}-{utc.day:02d}"
           f"T{utc.hour:02d}:{utc.minute:02d}:{utc.second:02d}")
    if utc.microsecond:
        out += f".{utc.microsecond // 1000:03d}"
    return out + "Z"
