"""Corridor weather forecast for the heatmap (G5).

Hour 0 is the current UTC hour at request time (``forecast_reference_at``); frames are
hours 0..48 inclusive (49 frames). This is a spatial view of the forecast at one chosen
time; it never feeds route ETA risk, eligibility or the recommendation.

Each cell/frame reuses the route pipeline unchanged: ``match_forecast`` at the exact
frame hour (instantaneous wind; rain + showers and snowfall from the accumulation
interval ending at that hour) and ``assess_checkpoint`` (thresholds, cargo escalation,
Unknown handling). The request window includes one leading hour so hour 0 has its
precipitation interval.
"""

import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from routing.domain.corridor import Corridor, build_corridor
from routing.domain.models import LatLon
from routing.domain.risk import assess_checkpoint
from routing.domain.weather import match_forecast
from routing.services.openmeteo import HOURLY_VARIABLES, floor_hour

FRAME_COUNT = 49  # hours 0..48 inclusive


@dataclass(frozen=True)
class CellSeries:
    wind_mph: list[float | None]
    rain_in: list[float | None]
    snow_in: list[float | None]
    risk: list[int | None]  # RiskLevel value; None = Unknown


@dataclass
class CorridorForecast:
    corridor: Corridor
    reference_at: datetime
    frame_times: list[datetime]
    retrieved_at: datetime | None
    series: list[CellSeries]
    status: str  # complete | partial | unavailable
    http_requests: int
    errors: list[str]
    warnings: list[str] = field(default_factory=list)
    timings_ms: dict[str, float] = field(default_factory=dict)
    variable_count: int = len(HOURLY_VARIABLES)


def corridor_forecast(
    routes: Sequence[Sequence[LatLon]], cargo_lb: float, client, now: datetime
) -> CorridorForecast:
    t0 = time.perf_counter()
    corridor = build_corridor(routes)
    t1 = time.perf_counter()

    reference = floor_hour(now)
    frames = [reference + timedelta(hours=h) for h in range(FRAME_COUNT)]
    locations = [(c.center.lat, c.center.lon) for c in corridor.cells]
    fetched = client.fetch(locations, [frames[0], frames[-1]])
    t2 = time.perf_counter()

    series: list[CellSeries] = []
    missing = total = 0
    for cell_series in fetched.series:
        wind, rain, snow, risk = [], [], [], []
        for t in frames:
            m = match_forecast(cell_series, t)
            r = assess_checkpoint(m, cargo_lb)
            wind.append(m.wind_mph)
            rain.append(m.rain_in_per_hour)
            snow.append(m.snow_in_per_hour)
            risk.append(int(r.combined) if r.combined is not None else None)
            total += 1
            missing += not m.complete
        series.append(CellSeries(wind, rain, snow, risk))
    t3 = time.perf_counter()

    status = "complete" if missing == 0 else ("unavailable" if missing == total else "partial")
    warnings = []
    if status == "partial":
        warnings.append(
            f"{missing} of {total} cell-hours have incomplete forecasts and are shown as Unknown."
        )
    return CorridorForecast(
        variable_count=getattr(client, "variable_count", len(HOURLY_VARIABLES)),
        corridor=corridor,
        reference_at=reference,
        frame_times=frames,
        retrieved_at=fetched.retrieved_at,
        series=series,
        status=status,
        http_requests=fetched.http_requests,
        errors=list(fetched.errors),
        warnings=warnings,
        timings_ms={
            "sampling": (t1 - t0) * 1000,
            "weather_fetch": (t2 - t1) * 1000,
            "risk": (t3 - t2) * 1000,
            "total": (t3 - t0) * 1000,
        },
    )
