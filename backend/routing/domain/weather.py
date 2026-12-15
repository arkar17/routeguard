"""Hourly forecast series, unit normalization and checkpoint forecast matching (pure).

Open-Meteo semantics (https://open-meteo.com/en/docs, verified live 2026-12-15):
- ``wind_speed_10m`` is instantaneous at the timestamp (native km/h).
- ``rain`` (large-scale) and ``showers`` (convective) are liquid sums over the
  *preceding hour* (native mm). They do not overlap; ``precipitation`` is their sum
  plus snow water equivalent, so it is never used here.
- ``snowfall`` is snow depth accumulated over the *preceding hour* (native cm).

Boundary convention: a record stamped T covers the right-closed interval (T-1h, T].
An ETA t therefore uses the first record with T >= t: 10:30 -> record 11:00
(10:00-11:00), exactly 10:00 -> record 10:00 (09:00-10:00).
"""

import bisect
import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

MM_PER_INCH = 25.4
CM_PER_INCH = 2.54
KMH_PER_MPH = 1.609344

# Explicit unit tables. Anything else is rejected, never assumed.
WIND_TO_MPH = {"km/h": 1 / KMH_PER_MPH, "mp/h": 1.0}
LIQUID_TO_INCH = {"mm": 1 / MM_PER_INCH, "inch": 1.0}
SNOW_TO_INCH = {"cm": 1 / CM_PER_INCH, "inch": 1.0}


class WeatherDataError(ValueError):
    """Provider weather data is structurally invalid or uses an unsupported unit."""


def convert(values: Sequence, unit: str, table: dict[str, float], name: str) -> list[float | None]:
    """Convert a value array; nulls stay None (unknown), never zero."""
    if unit not in table:
        raise WeatherDataError(f"Unsupported unit '{unit}' for {name}.")
    factor = table[unit]
    out: list[float | None] = []
    for v in values:
        if v is None:
            out.append(None)
            continue
        if isinstance(v, bool) or not isinstance(v, int | float) or not math.isfinite(v) or v < 0:
            raise WeatherDataError(f"{name} contains a negative or non-finite value.")
        out.append(v * factor)
    return out


@dataclass(frozen=True)
class HourlySeries:
    """Normalized hourly forecast for one requested location (UTC)."""

    times: tuple[datetime, ...]
    wind_mph: tuple[float | None, ...]
    rain_in: tuple[float | None, ...]  # rain + showers over the preceding interval
    snow_in: tuple[float | None, ...]  # snowfall depth over the preceding interval
    gust_mph: tuple[float | None, ...] = ()
    grid_lat: float | None = None
    grid_lon: float | None = None

    def __post_init__(self):
        n = len(self.times)
        lengths = [len(self.wind_mph), len(self.rain_in), len(self.snow_in)]
        if self.gust_mph:
            lengths.append(len(self.gust_mph))
        if any(length != n for length in lengths):
            raise WeatherDataError("Forecast arrays do not align with timestamps.")
        for a, b in zip(self.times, self.times[1:], strict=False):
            if b <= a:
                raise WeatherDataError("Forecast timestamps are not strictly increasing.")


@dataclass(frozen=True)
class ForecastMatch:
    eta: datetime
    wind_mph: float | None
    rain_in_per_hour: float | None
    snow_in_per_hour: float | None
    gust_mph: float | None
    wind_method: str  # exact | interpolated | unavailable
    wind_times: tuple[datetime, ...]
    precip_interval: tuple[datetime, datetime] | None  # (start, end], UTC
    missing: tuple[str, ...] = field(default_factory=tuple)

    @property
    def complete(self) -> bool:
        return not self.missing


def _interp(series: HourlySeries, values: Sequence[float | None], eta: datetime):
    """Exact value, or linear interpolation between bracketing hours; never extrapolates."""
    times = series.times
    i = bisect.bisect_left(times, eta)
    if i < len(times) and times[i] == eta:
        v = values[i]
        return (v, "exact", (times[i],)) if v is not None else (None, "unavailable", ())
    if i == 0 or i == len(times):
        return None, "unavailable", ()
    t0, t1 = times[i - 1], times[i]
    v0, v1 = values[i - 1], values[i]
    if v0 is None or v1 is None:
        return None, "unavailable", ()
    f = (eta - t0) / (t1 - t0)
    return v0 + f * (v1 - v0), "interpolated", (t0, t1)


def match_forecast(series: HourlySeries | None, eta: datetime) -> ForecastMatch:
    if eta.tzinfo is None:
        raise ValueError("ETA must be timezone-aware.")
    if series is None or not series.times:
        return ForecastMatch(
            eta, None, None, None, None, "unavailable", (), None, ("wind", "rain", "snow")
        )

    wind, method, wind_times = _interp(series, series.wind_mph, eta)
    gust = _interp(series, series.gust_mph, eta)[0] if series.gust_mph else None

    rain = snow = None
    interval = None
    j = bisect.bisect_left(series.times, eta)  # first record with T >= eta
    # j == 0 means the interval start is not in the series; the request window includes one
    # extra leading hour so every in-window ETA has its interval start.
    if 0 < j < len(series.times):
        end = series.times[j]
        start = series.times[j - 1]
        hours = (end - start) / timedelta(hours=1)
        if hours > 0:
            interval = (start, end)
            r = series.rain_in[j]
            s = series.snow_in[j]
            rain = r / hours if r is not None else None
            snow = s / hours if s is not None else None

    missing = tuple(
        name for name, v in (("wind", wind), ("rain", rain), ("snow", snow)) if v is None
    )
    return ForecastMatch(eta, wind, rain, snow, gust, method, wind_times, interval, missing)
