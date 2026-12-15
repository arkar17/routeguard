import os
import time
from datetime import UTC, datetime

import pytest

from routing.domain.departure import DepartureTimeError, local_departure_to_utc


def test_chicago_winter_morning_is_1400_utc():
    utc = local_departure_to_utc(datetime(2026, 12, 16, 8, 0), "America/Chicago")
    assert utc == datetime(2026, 12, 16, 14, 0, tzinfo=UTC)


def test_chicago_summer_morning_uses_daylight_offset():
    utc = local_departure_to_utc(datetime(2027, 7, 1, 8, 0), "America/Chicago")
    assert utc == datetime(2027, 7, 1, 13, 0, tzinfo=UTC)


def test_bangkok_process_timezone_does_not_change_chicago_departure(monkeypatch):
    """The origin zone is explicit; the host or browser zone must never leak in."""
    monkeypatch.setenv("TZ", "Asia/Bangkok")
    time.tzset()
    try:
        utc = local_departure_to_utc(datetime(2026, 12, 16, 8, 0), "America/Chicago")
    finally:
        monkeypatch.delenv("TZ")
        time.tzset()
    assert utc == datetime(2026, 12, 16, 14, 0, tzinfo=UTC)
    assert os.environ.get("TZ") is None


def test_spring_forward_gap_is_rejected():
    with pytest.raises(DepartureTimeError) as exc:
        local_departure_to_utc(datetime(2027, 3, 14, 2, 30), "America/Chicago")
    assert exc.value.code == "nonexistent_local_time"


def test_fall_back_overlap_is_rejected():
    with pytest.raises(DepartureTimeError) as exc:
        local_departure_to_utc(datetime(2026, 11, 1, 1, 30), "America/Chicago")
    assert exc.value.code == "ambiguous_local_time"


def test_unknown_zone_and_aware_input_are_rejected():
    with pytest.raises(DepartureTimeError) as exc:
        local_departure_to_utc(datetime(2026, 12, 16, 8), "Mars/Olympus")
    assert exc.value.code == "invalid_timezone"
    with pytest.raises(DepartureTimeError):
        local_departure_to_utc(datetime(2026, 12, 16, 8, tzinfo=UTC), "America/Chicago")
