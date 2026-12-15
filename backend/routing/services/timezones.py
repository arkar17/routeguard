"""Coordinate → IANA time zone, using tzfpy (MIT; boundaries from timezone-boundary-builder,
ODbL). The lookup runs offline in-process and spends no provider quota."""

from tzfpy import get_tz


def timezone_for(lat: float, lon: float) -> str | None:
    """Return the IANA zone for a coordinate, or None if not reliably resolved.

    Offshore points resolve to generic ``Etc/GMT±N`` zones, which carry no daylight
    saving rules for the nearby coast. Those are treated as unresolved so the user
    must choose a zone explicitly.
    """
    name = get_tz(lon, lat)  # tzfpy takes (longitude, latitude)
    if not name or name.startswith("Etc/"):
        return None
    return name
