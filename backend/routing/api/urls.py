from django.urls import path

from routing.api.views import HealthView

urlpatterns = [
    path("health", HealthView.as_view(), name="health"),
]
