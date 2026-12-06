from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import (
    FuelRouteRequestSerializer,
    FuelRouteResponseSerializer,
)
from .services.optimizer import FuelOptimizer, snap_stations_to_route
from .services.routing import get_route


class FuelRouteOptimizeView(APIView):
    """Compute optimal fuel stops along a driving route."""

    def post(self, request):
        serializer = FuelRouteRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        params = serializer.validated_data
        start = params["start"]
        end = params["end"]
        vehicle_range = params["vehicle_range"]
        threshold = params["threshold"]

        try:
            route = get_route(start, end)
            candidates = snap_stations_to_route(route.coords, threshold=threshold)
            optimizer = FuelOptimizer(
                route_coords=route.coords,
                candidate_stations=candidates,
                vehicle_range=vehicle_range,
                total_miles=route.distance_miles,
            )
            stops = optimizer.find_optimal_stops()
        except ValueError as exc:
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except RuntimeError as exc:
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        total_fuel_cost = round(
            sum(float(stop.get("cost_estimated", 0.0)) for stop in stops), 2
        )
        total_gallons_estimated = round(
            sum(float(stop.get("gallons_estimated", 0.0)) for stop in stops), 3
        )

        route_geojson = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [
                            [float(lon), float(lat)] for lat, lon in route.coords
                        ],
                    },
                    "properties": {
                        "source": route.source,
                        "distance_miles": round(route.distance_miles, 2),
                        "duration_seconds": round(route.duration_seconds, 1),
                    },
                }
            ],
        }

        payload = {
            "origin": {
                "input": start,
                "lat": route.origin_coord[0],
                "lon": route.origin_coord[1],
            },
            "destination": {
                "input": end,
                "lat": route.destination_coord[0],
                "lon": route.destination_coord[1],
            },
            "route": {
                "distance_miles": round(route.distance_miles, 2),
                "duration_seconds": round(route.duration_seconds, 1),
                "source": route.source,
                "coordinates": route.coords,
                "geojson": route_geojson,
            },
            "summary": {
                "vehicle_range_miles": vehicle_range,
                "candidate_stations_count": len(candidates),
                "stops_count": len(stops),
                "total_gallons_estimated": total_gallons_estimated,
                "total_fuel_cost_estimated": total_fuel_cost,
            },
            "stops": stops,
        }

        response_serializer = FuelRouteResponseSerializer(payload)
        return Response(response_serializer.data, status=status.HTTP_200_OK)
