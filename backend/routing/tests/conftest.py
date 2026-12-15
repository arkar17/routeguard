import httpx
import pytest

from routing.api import views
from routing.services.openmeteo import OpenMeteoClient


@pytest.fixture(autouse=True)
def _no_live_weather(monkeypatch):
    """Tests never reach the real Open-Meteo API."""

    def refuse(request):
        raise AssertionError("Live weather request attempted in a test")

    monkeypatch.setattr(
        views, "get_weather_client", lambda: OpenMeteoClient(transport=httpx.MockTransport(refuse))
    )
