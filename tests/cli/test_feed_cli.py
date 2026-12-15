import argparse

import pytest

from musectl.cli.feed import _default_timezone, _timezone


@pytest.mark.parametrize("value", ["UTC", "Europe/London", "GMT", "Japan", "EST5EDT"])
def test_timezone_accepts_iana_shape_without_zoneinfo(monkeypatch, value):
    import zoneinfo

    monkeypatch.setattr(zoneinfo, "ZoneInfo", lambda _: pytest.fail("ZoneInfo called"))
    assert _timezone(value) == value


@pytest.mark.parametrize("value", ["../etc", "a b"])
def test_timezone_rejects_invalid_shape(value):
    with pytest.raises(argparse.ArgumentTypeError):
        _timezone(value)


def test_default_timezone_uses_valid_tz_shape(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/London")
    assert _default_timezone() == "Europe/London"
    monkeypatch.setenv("TZ", "../etc")
    assert _default_timezone() == "UTC"


def test_default_timezone_uses_single_segment_tz(monkeypatch):
    monkeypatch.setenv("TZ", "Japan")
    assert _default_timezone() == "Japan"
