import httpx
import pytest

from routing.api import views
from routing.services import budget
from routing.services.openmeteo import OpenMeteoClient


@pytest.fixture(autouse=True)
def _no_live_weather(monkeypatch):
    """Tests never reach the real Open-Meteo API."""

    def refuse(request):
        raise AssertionError("Live weather request attempted in a test")

    monkeypatch.setattr(
        views, "get_weather_client", lambda: OpenMeteoClient(transport=httpx.MockTransport(refuse))
    )


@pytest.fixture(autouse=True)
def _fresh_budgets():
    """Each test starts with empty server-wide upstream budgets."""
    budget.reset_all()
    yield
    budget.reset_all()
