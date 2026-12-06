"""urls module."""

from django.urls import path

from .views import FuelRouteOptimizeView

urlpatterns = [
    path(
        "api/fuel-stops/", FuelRouteOptimizeView.as_view(), name="fuel-stops-optimize"
    ),
]
