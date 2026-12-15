"""Origin-local departure time → UTC, with explicit DST handling (remediation R-01).

The departure is interpreted in an explicit IANA zone (the origin's), never in the
browser's zone. Local times that do not exist (spring-forward gap) or occur twice
(fall-back overlap) are rejected instead of being silently shifted.
"""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class DepartureTimeError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def get_zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise DepartureTimeError("invalid_timezone", f"Unknown time zone '{name}'.") from exc


def local_departure_to_utc(local: datetime, timezone_name: str) -> datetime:
    """Convert a naive origin-local wall time to an aware UTC datetime."""
    if local.tzinfo is not None:
        raise DepartureTimeError(
            "invalid_departure", "Departure must be a local time without an offset."
        )
    zone = get_zone(timezone_name)
    early = local.replace(tzinfo=zone, fold=0)
    late = local.replace(tzinfo=zone, fold=1)

    if early.utcoffset() != late.utcoffset():
        # Either the wall time is repeated (overlap) or skipped (gap). Round-tripping
        # through UTC tells them apart: a skipped time does not come back unchanged.
        roundtrip = early.astimezone(UTC).astimezone(zone).replace(tzinfo=None)
        if roundtrip != local:
            raise DepartureTimeError(
                "nonexistent_local_time",
                f"{local:%Y-%m-%d %H:%M} does not exist in {timezone_name} "
                "(daylight saving time starts). Choose another time.",
            )
        raise DepartureTimeError(
            "ambiguous_local_time",
            f"{local:%Y-%m-%d %H:%M} occurs twice in {timezone_name} "
            "(daylight saving time ends). Choose another time.",
        )
    return early.astimezone(UTC)
