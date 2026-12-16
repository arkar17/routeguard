from django.urls import path, re_path

from routing.api.diag import OpenMeteoDiagView  # TEMPORARY (G7.2)
from routing.api.views import (
    CapabilitiesView,
    CorridorWeatherView,
    DemoCorridorView,
    DemoScenarioView,
    GeocodeView,
    HealthView,
    TripPlanView,
    api_not_found,
)

urlpatterns = [
    path("health", HealthView.as_view(), name="health"),
    path("capabilities", CapabilitiesView.as_view(), name="capabilities"),
    path("geocode", GeocodeView.as_view(), name="geocode"),
    path("trips/plan", TripPlanView.as_view(), name="trip-plan"),
    path("demo/scenario", DemoScenarioView.as_view(), name="demo-scenario"),
    path("demo/corridor", DemoCorridorView.as_view(), name="demo-corridor"),
    path("weather/corridor", CorridorWeatherView.as_view(), name="weather-corridor"),
    # Unknown API paths get a JSON 404, never the SPA or an HTML page.
    path("_diag/openmeteo", OpenMeteoDiagView.as_view()),  # TEMPORARY (G7.2)
    re_path(r"^.*$", api_not_found, name="api-not-found"),
]
