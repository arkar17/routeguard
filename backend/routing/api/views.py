"""HTTP layer. Views stay thin: validation and serialisation only."""

from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from routing.api.serializers import (
    GEOCODE_MAX_RESULTS,
    GeocodeQuerySerializer,
    PlanRequestSerializer,
    serialize_plan,
)
from routing.services.normalize import InvalidProviderResponse, normalize_geocode
from routing.services.openmeteo import OpenMeteoClient
from routing.services.timezones import timezone_for
from routing.services.tomtom import ProviderError, TomTomClient
from routing.services.trip_planner import plan_trip


def get_weather_client() -> OpenMeteoClient:
    """Factory (patched in tests). Open-Meteo needs no API key."""
    return OpenMeteoClient()


def get_tomtom_client() -> TomTomClient:
    """Factory seam so tests can substitute a client with a mock transport."""
    return TomTomClient()


class HealthView(APIView):
    """Liveness probe. Makes no external calls and reveals no configuration."""

    def get(self, request):
        return Response({"status": "ok", "service": "routeguard-api"})


class GeocodeView(APIView):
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
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "plan"

    def post(self, request):
        serializer = PlanRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)  # nothing upstream happens before this
        plan = plan_trip(serializer.to_plan_request(), get_tomtom_client(), get_weather_client())
        return Response(serialize_plan(plan))
