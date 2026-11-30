"""Independent acceptance checker for task maintenance_001.

Runs OUTSIDE the agent workspace by the trusted verifier; the agent cannot
edit this file. Encodes the upstream-0.15.7 semantics of timestamp
normalization (see issue.md).
"""
import pytest

import arrow
from arrow import util

US = 1591161115194556          # microseconds
MS = 1591161115194             # milliseconds
S_FLOAT = 1591161115.194556    # seconds, float


def test_normalize_timestamp_exists():
    assert hasattr(util, "normalize_timestamp")


def test_normalize_timestamp_semantics():
    assert util.normalize_timestamp(S_FLOAT) == S_FLOAT
    assert util.normalize_timestamp(MS) == 1591161115.194
    assert util.normalize_timestamp(US) == 1591161115.194556
    with pytest.raises(ValueError):
        util.normalize_timestamp(1e18)  # beyond MAX_TIMESTAMP_US (2.53e17)


def test_get_microseconds():
    a = arrow.get(US)
    assert a.timestamp == 1591161115
    assert a.format("YYYY-MM-DD HH:mm:ss.SSSSSSZZ") == "2020-06-03 05:11:55.194556+00:00"


def test_get_milliseconds():
    a = arrow.get(MS)
    assert a.timestamp == 1591161115
    assert a.format("YYYY-MM-DD HH:mm:ss.SSSZZ") == "2020-06-03 05:11:55.194+00:00"


def test_utcfromtimestamp_microseconds():
    a = arrow.Arrow.utcfromtimestamp(US)
    assert a.timestamp == 1591161115
    assert a.microsecond == 194556


def test_fromtimestamp_microseconds():
    from dateutil.tz import tzutc
    a = arrow.Arrow.fromtimestamp(US, tzinfo=tzutc())
    assert a.timestamp == 1591161115


def test_seconds_unchanged():
    assert arrow.get(1591161115).timestamp == 1591161115
    assert arrow.get(1591161115.5).timestamp == 1591161115
    assert arrow.Arrow.utcfromtimestamp(1591161115).timestamp == 1591161115
