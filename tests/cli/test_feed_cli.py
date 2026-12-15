import argparse

import pytest

from musectl.cli import build_parser
from musectl.cli.feed import _timezone


@pytest.mark.parametrize("value", ["UTC", "Europe/London", "GMT", "Japan", "EST5EDT"])
def test_timezone_accepts_iana_shape_without_zoneinfo(monkeypatch, value):
    import zoneinfo

    monkeypatch.setattr(zoneinfo, "ZoneInfo", lambda _: pytest.fail("ZoneInfo called"))
    assert _timezone(value) == value


@pytest.mark.parametrize("value", ["../etc", "a b"])
def test_timezone_rejects_invalid_shape(value):
    with pytest.raises(argparse.ArgumentTypeError):
        _timezone(value)


def test_default_timezone_is_utc_even_when_tz_is_set(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/London")
    assert build_parser().parse_args(["feed", "sync"]).timezone == "UTC"
