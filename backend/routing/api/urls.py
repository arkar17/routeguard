from django.urls import path

from routing.api.views import (
    CorridorWeatherView,
    DemoCorridorView,
    DemoScenarioView,
    GeocodeView,
    HealthView,
    TripPlanView,
)

urlpatterns = [
    path("health", HealthView.as_view(), name="health"),
    path("geocode", GeocodeView.as_view(), name="geocode"),
    path("trips/plan", TripPlanView.as_view(), name="trip-plan"),
    path("demo/scenario", DemoScenarioView.as_view(), name="demo-scenario"),
    path("demo/corridor", DemoCorridorView.as_view(), name="demo-corridor"),
    path("weather/corridor", CorridorWeatherView.as_view(), name="weather-corridor"),
]
