"""outpost-core reads and writes timestamps exactly as OTF-1 does
(telemetry-protocol docs/canonical-form.md and tools/validate.py)."""
from datetime import datetime, timedelta, timezone

import pytest

from outpost_core.timeutil import EARLIEST_MS, LATEST_MS, fmt, parse, parse_ms, to_ms

UTC = timezone.utc


@pytest.mark.parametrize("text,expected", [
    ("2025-02-18T14:05:22Z", "2025-02-18T14:05:22Z"),
    ("2025-02-18T15:05:00+01:00", "2025-02-18T14:05:00Z"),
    ("2025-02-18T14:05:30.2509Z", "2025-02-18T14:05:30.250Z"),   # truncated, not rounded
    ("2025-02-18T14:05:10.000Z", "2025-02-18T14:05:10Z"),
    ("2025-02-18T14:05:10.5Z", "2025-02-18T14:05:10.500Z"),
    ("2016-12-31T23:59:60Z", "2017-01-01T00:00:00Z"),            # leap second
    ("2024-02-29T00:00:00Z", "2024-02-29T00:00:00Z"),
    ("9999-12-31T23:59:59.999Z", "9999-12-31T23:59:59.999Z"),
    ("0001-01-01T00:00:00Z", "0001-01-01T00:00:00Z"),
])
def test_canonical_round_trip(text, expected):
    assert fmt(parse(text)) == expected


@pytest.mark.parametrize("text", [
    "9999-12-31T23:59:59-01:00",     # year 10000 in UTC
    "0000-01-01T00:00:00+00:01",     # before year 0000 in UTC
    "2026-11-21",                    # date only (used to come back naive)
    "2026-11-21t12:00:00z",          # lowercase
    "2026-11-21 12:00:00Z",          # space for T
    "2026-11-21T12:00:00",           # no offset
    "2026-11-21T12:00Z",             # no seconds
    "2025-02-29T00:00:00Z",          # not a leap year
    "2026-13-01T00:00:00Z",
    "2026-11-21T24:00:00Z",
    "2026-11-21T12:00:61Z",
    "2026-11-21T12:00:00+24:00",
    "+2026-11-21T12:00:00Z",
    "",
    None,
    1732190400,
])
def test_invalid_timestamps_refused(text):
    assert parse_ms(text) is None
    with pytest.raises(ValueError):
        parse(text)


def test_year_zero_is_valid_otf1_but_not_a_python_datetime():
    assert parse_ms("0000-01-01T00:00:00Z") == EARLIEST_MS
    with pytest.raises(ValueError):
        parse("0000-01-01T00:00:00Z")


def test_edges():
    assert parse_ms("9999-12-31T23:59:59.999Z") == LATEST_MS
    assert parse_ms("1970-01-01T00:00:00Z") == 0
    assert parse_ms("1969-12-31T23:59:59.999Z") == -1


def test_fmt_refuses_a_five_digit_year():
    late = datetime(9999, 12, 31, 23, 59, 59, tzinfo=timezone(timedelta(hours=-1)))
    with pytest.raises(ValueError):
        fmt(late)


def test_fmt_pads_the_year():
    assert fmt(datetime(999, 1, 1, tzinfo=UTC)) == "0999-01-01T00:00:00Z"


def test_naive_datetimes_refused():
    with pytest.raises(ValueError):
        fmt(datetime(2026, 11, 21))
    with pytest.raises(ValueError):
        to_ms(datetime(2026, 11, 21))
