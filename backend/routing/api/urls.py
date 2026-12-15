from django.urls import path

from routing.api.views import DemoScenarioView, GeocodeView, HealthView, TripPlanView

urlpatterns = [
    path("health", HealthView.as_view(), name="health"),
    path("geocode", GeocodeView.as_view(), name="geocode"),
    path("trips/plan", TripPlanView.as_view(), name="trip-plan"),
    path("demo/scenario", DemoScenarioView.as_view(), name="demo-scenario"),
]
