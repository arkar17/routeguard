"""Unit conversion and checkpoint forecast matching (pure, synthetic)."""

import math
from datetime import UTC, datetime, timedelta

import pytest

from routing.domain.weather import (
    LIQUID_TO_INCH,
    SNOW_TO_INCH,
    WIND_TO_MPH,
    HourlySeries,
    WeatherDataError,
    convert,
    match_forecast,
)

T0 = datetime(2026, 12, 16, 22, 0, tzinfo=UTC)


def at(hours: float) -> datetime:
    return T0 + timedelta(hours=hours)


def series(n=5, wind=None, rain=None, snow=None, gust=()):
    return HourlySeries(
        times=tuple(at(i) for i in range(n)),
        wind_mph=tuple(wind if wind is not None else [10.0 * (i + 1) for i in range(n)]),
        rain_in=tuple(rain if rain is not None else [0.01 * (i + 1) for i in range(n)]),
        snow_in=tuple(snow if snow is not None else [0.1 * (i + 1) for i in range(n)]),
        gust_mph=tuple(gust),
    )


# --- A. unit conversion --------------------------------------------------------------


def test_wind_kmh_to_mph_uses_exact_factor():
    assert convert([1.609344, 0.0], "km/h", WIND_TO_MPH, "wind") == [pytest.approx(1.0), 0.0]
    assert convert([88.51392], "km/h", WIND_TO_MPH, "wind")[0] == pytest.approx(55.0)


def test_rain_mm_and_snow_cm_use_their_own_factors():
    assert convert([25.4], "mm", LIQUID_TO_INCH, "rain")[0] == pytest.approx(1.0)
    assert convert([2.54], "cm", SNOW_TO_INCH, "snow")[0] == pytest.approx(1.0)
    # The same number means different depths in mm and cm.
    assert convert([2.54], "mm", LIQUID_TO_INCH, "rain")[0] == pytest.approx(0.1)


def test_already_normalized_units_are_identity():
    assert convert([30.0], "mp/h", WIND_TO_MPH, "wind") == [30.0]
    assert convert([0.3], "inch", LIQUID_TO_INCH, "rain") == [0.3]
    assert convert([1.2], "inch", SNOW_TO_INCH, "snow") == [1.2]


@pytest.mark.parametrize(
    ("unit", "table"),
    [
        ("m/s", WIND_TO_MPH),
        ("kn", WIND_TO_MPH),
        ("cm", LIQUID_TO_INCH),
        ("mm", SNOW_TO_INCH),
        ("", WIND_TO_MPH),
    ],
)
def test_unexpected_units_are_rejected(unit, table):
    with pytest.raises(WeatherDataError):
        convert([1.0], unit, table, "x")


def test_missing_values_stay_unknown_not_zero():
    assert convert([None, 2.54], "mm", LIQUID_TO_INCH, "rain") == [None, pytest.approx(0.1)]


@pytest.mark.parametrize("bad", [-0.1, math.inf, math.nan, "3", True])
def test_negative_or_non_finite_values_are_rejected(bad):
    with pytest.raises(WeatherDataError):
        convert([bad], "mm", LIQUID_TO_INCH, "rain")


def test_mismatched_arrays_and_unordered_times_are_rejected():
    with pytest.raises(WeatherDataError):
        HourlySeries(times=(at(0), at(1)), wind_mph=(1.0,), rain_in=(0, 0), snow_in=(0, 0))
    with pytest.raises(WeatherDataError):
        HourlySeries(times=(at(1), at(0)), wind_mph=(1, 1), rain_in=(0, 0), snow_in=(0, 0))


# --- B. forecast matching ------------------------------------------------------------


def test_exact_hour_uses_exact_wind_and_interval_ending_at_that_hour():
    m = match_forecast(series(), at(2))
    assert m.wind_method == "exact" and m.wind_mph == 30.0 and m.wind_times == (at(2),)
    # Record stamped 02:00 covers (01:00, 02:00]: the boundary belongs to the earlier hour.
    assert m.precip_interval == (at(1), at(2))
    assert m.rain_in_per_hour == pytest.approx(0.03) and m.snow_in_per_hour == pytest.approx(0.3)
    assert m.complete


def test_half_hour_interpolates_wind_and_uses_containing_accumulation():
    m = match_forecast(series(), at(1.5))
    assert m.wind_method == "interpolated" and m.wind_mph == pytest.approx(25.0)
    assert m.wind_times == (at(1), at(2))
    # 23:30 lies in (23:00, 00:00]; the record stamped 00:00 (not 23:00) is used.
    assert m.precip_interval == (at(1), at(2)) and m.rain_in_per_hour == pytest.approx(0.03)


def test_crossing_midnight_and_multiple_days():
    s = series(n=30)
    m = match_forecast(s, at(2.25))  # 00:15 next UTC day
    assert m.precip_interval == (at(2), at(3)) and m.precip_interval[1].day == 17
    m2 = match_forecast(s, at(27.75))  # a day later
    assert m2.wind_mph == pytest.approx(10 * 28 + 7.5) and m2.precip_interval == (at(27), at(28))


def test_non_utc_aware_eta_is_matched_on_the_same_instant():
    from zoneinfo import ZoneInfo

    local = at(1.5).astimezone(ZoneInfo("America/Chicago"))
    assert match_forecast(series(), local).wind_mph == pytest.approx(25.0)


def test_coverage_start_and_end():
    s = series()
    first = match_forecast(s, at(0))  # wind exact, but interval start (T0-1h) not in series
    assert first.wind_mph == 10.0 and first.rain_in_per_hour is None
    assert first.missing == ("rain", "snow") and not first.complete
    last = match_forecast(s, at(4))
    assert last.complete and last.precip_interval == (at(3), at(4))


@pytest.mark.parametrize("hours", [-0.5, 4.5, 100])
def test_out_of_coverage_is_unknown_never_extrapolated(hours):
    m = match_forecast(series(), at(hours))
    assert m.wind_mph is None and m.rain_in_per_hour is None and m.snow_in_per_hour is None
    assert m.missing == ("wind", "rain", "snow")


def test_missing_interpolation_endpoint_makes_wind_unavailable():
    s = series(wind=[10.0, None, 30.0, 40.0, 50.0])
    assert match_forecast(s, at(0.5)).wind_mph is None
    assert match_forecast(s, at(1)).wind_mph is None  # exact but null
    assert match_forecast(s, at(2)).wind_mph == 30.0  # exact valid value still usable


def test_null_precipitation_is_unknown_for_that_field_only():
    m = match_forecast(series(rain=[0.0, None, 0.0, 0.0, 0.0]), at(0.5))
    assert m.rain_in_per_hour is None and m.snow_in_per_hour is not None and m.missing == ("rain",)


def test_accumulation_is_divided_by_actual_interval_length():
    s = HourlySeries(
        times=(at(0), at(3)), wind_mph=(10.0, 10.0), rain_in=(0.0, 0.6), snow_in=(0.0, 0.0)
    )
    assert match_forecast(s, at(1)).rain_in_per_hour == pytest.approx(0.2)


def test_no_series_is_entirely_unknown():
    assert match_forecast(None, at(1)).missing == ("wind", "rain", "snow")


def test_naive_eta_rejected():
    with pytest.raises(ValueError):
        match_forecast(series(), datetime(2026, 12, 16, 22))
