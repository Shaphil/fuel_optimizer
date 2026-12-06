"""urls module."""

from django.urls import path
from django.views.generic import TemplateView

from .views import FuelRouteOptimizeView

urlpatterns = [
    path(
        "",
        TemplateView.as_view(template_name="index.html"),
        name="fuel-route-map",
    ),
    path(
        "api/fuel-stops/",
        FuelRouteOptimizeView.as_view(),
        name="fuel-stops-optimize"
    ),
]
