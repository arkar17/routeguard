"""TEMPORARY G7.2 diagnostic (to be removed in the next commit): one bounded Open-Meteo
request from the deployed host, to read the provider's refusal reason.

Not a proxy: no caller-supplied URL or coordinates; at most 5 fixed locations; requires
a token whose SHA-256 is below (the token itself is not in the repository); the
locations are reserved from the normal Open-Meteo budget.
"""

import hashlib
import hmac
import os
import time
from datetime import UTC, datetime, timedelta

import httpx
from rest_framework.response import Response
from rest_framework.views import APIView

from routing.services.budget import openmeteo_budget
from routing.services.openmeteo import FORECAST_URL, HOURLY_VARIABLES

_TOKEN_SHA256 = "10bfaa350a314597639d55b5cd13ff973a2d62204b5aade624f4a182261847fb"
_POINTS = [(41.85, -87.65), (40.42, -86.91), (39.77, -86.16), (38.25, -85.76), (36.17, -86.78)]


class OpenMeteoDiagView(APIView):
    authentication_classes: list = []
    permission_classes: list = []

    def get(self, request):
        token = request.headers.get("X-Diag-Token", "")
        digest = hashlib.sha256(token.encode()).hexdigest()
        if not hmac.compare_digest(digest, _TOKEN_SHA256):
            return Response({"code": "not_found", "message": "Unknown API endpoint."}, 404)
        try:
            n = min(max(int(request.query_params.get("n", "1")), 1), len(_POINTS))
        except ValueError:
            n = 1
        if not openmeteo_budget().try_reserve(n):
            return Response({"internal_budget": "exhausted"}, 429)
        start = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
        pts = _POINTS[:n]
        params = {
            "latitude": ",".join(str(a) for a, _ in pts),
            "longitude": ",".join(str(b) for _, b in pts),
            "hourly": ",".join(HOURLY_VARIABLES),
            "timezone": "GMT",
            "timeformat": "unixtime",
            "start_hour": start.strftime("%Y-%m-%dT%H:%M"),
            "end_hour": (start + timedelta(hours=48)).strftime("%Y-%m-%dT%H:%M"),
        }
        t0 = time.monotonic()
        try:
            r = httpx.get(FORECAST_URL, params=params, timeout=15)
        except httpx.HTTPError as exc:
            return Response({"transport_error": type(exc).__name__}, 502)
        ms = round((time.monotonic() - t0) * 1000)
        try:
            body = r.json()
        except ValueError:
            body = None
        reason = body.get("reason") if isinstance(body, dict) else (None if body else r.text[:300])
        series = body if isinstance(body, list) else [body] if isinstance(body, dict) else []
        hours = [
            len((s.get("hourly") or {}).get("time", [])) for s in series if isinstance(s, dict)
        ]
        return Response(
            {
                "commit": os.environ.get("RENDER_GIT_COMMIT", "")[:7],
                "locations": n,
                "status": r.status_code,
                "reason": reason,
                "retry_after": r.headers.get("Retry-After"),
                "ratelimit_headers": {k: v for k, v in r.headers.items() if "limit" in k.lower()},
                "duration_ms": ms,
                "hourly_frames": hours,
                "units": series[0].get("hourly_units")
                if series and isinstance(series[0], dict) and r.status_code == 200
                else None,
            }
        )
