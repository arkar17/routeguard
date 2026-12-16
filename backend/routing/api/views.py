"""HTTP layer. Views stay thin: validation and serialisation only."""

from datetime import UTC, datetime

from django.conf import settings
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from routing import demo
from routing.api.serializers import (
    GEOCODE_MAX_RESULTS,
    CorridorRequestSerializer,
    GeocodeQuerySerializer,
    PlanRequestSerializer,
    serialize_corridor,
    serialize_plan,
)
from routing.domain.corridor import CorridorError
from routing.services.corridor_weather import corridor_forecast
from routing.services.live import LIVE_DISABLED_CODE, LIVE_DISABLED_MESSAGE, live_enabled
from routing.services.normalize import InvalidProviderResponse, normalize_geocode
from routing.services.openmeteo import OpenMeteoClient
from routing.services.timezones import timezone_for
from routing.services.tomtom import ProviderError, TomTomClient
from routing.services.trip_planner import plan_trip
from routing.services.weather_analysis import PROVIDER_ATTRIBUTION
from routing.services.weatherapi import WeatherApiClient


def get_weather_client() -> OpenMeteoClient | WeatherApiClient:
    """Factory (patched in tests): the provider chosen by ROUTEGUARD_WEATHER_PROVIDER."""
    if settings.ROUTEGUARD_WEATHER_PROVIDER == "weatherapi":
        return WeatherApiClient()
    return OpenMeteoClient()


def get_tomtom_client() -> TomTomClient:
    """Factory seam so tests can substitute a client with a mock transport."""
    return TomTomClient()


class LiveProvidersEnabled(BasePermission):
    """Refuses live endpoints when live providers are switched off (before throttling)."""

    def has_permission(self, request, view):
        if not live_enabled():
            raise ProviderError(LIVE_DISABLED_CODE, LIVE_DISABLED_MESSAGE)
        return True


class CapabilitiesView(APIView):
    """What this deployment offers. Makes no external calls."""

    def get(self, request):
        return Response({"live_planning": live_enabled()})


class HealthView(APIView):
    """Liveness probe. Makes no external calls and reveals no configuration."""

    def get(self, request):
        return Response({"status": "ok", "service": "routeguard-api"})


class GeocodeView(APIView):
    permission_classes = [LiveProvidersEnabled]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "geocode"

    def get(self, request):
        query = GeocodeQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        payload = get_tomtom_client().geocode(query.validated_data["q"], limit=GEOCODE_MAX_RESULTS)
        try:
            results = normalize_geocode(payload)
        except InvalidProviderResponse as exc:
            raise ProviderError(
                "provider_invalid_response", "The geocoding provider returned invalid data."
            ) from exc
        return Response(
            {
                "query": query.validated_data["q"],
                # Never auto-selected: the client must pick one explicitly.
                "results": [
                    {
                        "id": r.id,
                        "label": r.label,
                        "latitude": r.latitude,
                        "longitude": r.longitude,
                        "country_code": r.country_code,
                        "country": r.country,
                        "region": r.region,
                        "municipality": r.municipality,
                        "result_type": r.result_type,
                        "confidence": r.confidence,
                        "timezone": timezone_for(r.latitude, r.longitude),
                    }
                    for r in results[:GEOCODE_MAX_RESULTS]
                ],
            }
        )


class TripPlanView(APIView):
    permission_classes = [LiveProvidersEnabled]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "plan"

    def post(self, request):
        serializer = PlanRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)  # nothing upstream happens before this
        plan = plan_trip(serializer.to_plan_request(), get_tomtom_client(), get_weather_client())
        return Response(serialize_plan(plan))


class DemoScenarioView(APIView):
    """Deterministic, clearly labelled demonstration through the real analysis pipeline.

    Makes no routing or weather provider calls. Never used as a fallback for live planning.
    """

    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "demo"

    def get(self, request):
        name = request.query_params.get("name", "mixed-risk")
        if name not in demo.SCENARIOS:
            raise ValidationError({"name": [f"Choose one of: {', '.join(demo.SCENARIOS)}."]})
        scenario = demo.SCENARIOS[name]
        now = datetime.now(UTC)
        request_ = demo.demo_request(name, now)
        plan = plan_trip(
            request_,
            demo.DemoRoutingClient(),
            demo.DemoWeatherClient(
                scenario["zones"], now=lambda: now, departure=request_.departure_at_utc
            ),
        )
        body = serialize_plan(plan)
        body["mode"] = "demo"
        body["demo"] = {
            "scenario": name,
            "label": demo.DEMO_LABEL,
            "title": scenario["title"],
            "description": scenario["description"],
            "available_scenarios": list(demo.SCENARIOS),
        }
        body["weather"].update(
            provider="Simulated weather (demonstration only, not a forecast)",
            provider_url=None,
            retrieved_at=None,
        )
        body["disclaimer"] = (
            f"{demo.DEMO_LABEL}. Route geometry is illustrative, not navigation guidance, and "
            "the weather is synthetic, not a forecast. Risk, eligibility and the recommendation "
            "are computed by the same engine as live planning."
        )
        return Response(body)


CORRIDOR_MAX_BODY_BYTES = 600_000


class PayloadTooLarge(APIException):
    status_code = 413
    default_code = "payload_too_large"
    default_detail = "The request body is too large."


class CorridorUnsupported(APIException):
    status_code = 422
    default_code = "corridor_unsupported"


class CorridorWeatherUnavailable(APIException):
    status_code = 503
    default_code = "weather_unavailable"
    default_detail = "Corridor weather is temporarily unavailable. Route results are unaffected."


def _corridor_response(routes, cargo, client, now, *, mode, attribution):
    try:
        fc = corridor_forecast(routes, cargo, client, now)
    except CorridorError as exc:
        raise CorridorUnsupported(str(exc)) from exc
    if fc.status == "unavailable" and fc.errors:
        # Every location failed upstream: a retryable error, not an empty map.
        exc = CorridorWeatherUnavailable()
        if "weather_rate_limited" in fc.errors:
            exc.detail = "The weather provider's rate limit was reached. Try again shortly."
        if "weather_budget_exhausted" in fc.errors:
            exc.detail = (
                "This server's weather allowance is used up for now. Route results are "
                "unaffected; try again later."
            )
        raise exc
    return Response(serialize_corridor(fc, mode=mode, attribution=attribution))


class CorridorWeatherView(APIView):
    permission_classes = [LiveProvidersEnabled]
    """Hourly corridor forecast (hours 0-48) for the heatmap. Bounded: <= 3 routes, <= 5,000
    points each, <= 600 KB body, <= 600 cells; validated before any upstream call."""

    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "corridor"

    def post(self, request):
        try:
            length = int(request.META.get("CONTENT_LENGTH") or 0)
        except ValueError:
            length = 0
        if length > CORRIDOR_MAX_BODY_BYTES:
            raise PayloadTooLarge()
        serializer = CorridorRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return _corridor_response(
            serializer.route_points(),
            serializer.validated_data["load_weight_lb"],
            (client := get_weather_client()),
            datetime.now(UTC),
            mode="live",
            attribution=getattr(client, "attribution", PROVIDER_ATTRIBUTION),
        )


class DemoCorridorView(APIView):
    """Synthetic corridor forecast for a demo scenario. No provider calls."""

    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "demo"

    def get(self, request):
        name = request.query_params.get("name", "mixed-risk")
        if name not in demo.SCENARIOS:
            raise ValidationError({"name": [f"Choose one of: {', '.join(demo.SCENARIOS)}."]})
        scenario = demo.SCENARIOS[name]
        now = datetime.now(UTC)
        departure = demo.demo_request(name, now).departure_at_utc
        return _corridor_response(
            demo.demo_route_points(),
            scenario["cargo_lb"],
            demo.DemoWeatherClient(scenario["zones"], now=lambda: now, departure=departure),
            now,
            mode="demo",
            attribution="Simulated weather (demonstration only, not a forecast)",
        )


def api_not_found(request, *args, **kwargs):
    from django.http import JsonResponse

    return JsonResponse({"code": "not_found", "message": "Unknown API endpoint."}, status=404)
