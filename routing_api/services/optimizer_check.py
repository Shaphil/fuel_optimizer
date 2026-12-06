"""test_optimizer module."""

from .routing import get_route
from .optimizer import snap_stations_to_route, FuelOptimizer

if __name__ == "__main__":
    route = get_route("Houston, TX", "Chicago, IL")
    candidates = snap_stations_to_route(route.coords, threshold=0.15)
    optimizer = FuelOptimizer(
        route_coords=route.coords,
        candidate_stations=candidates,
        vehicle_range=500,
        total_miles=route.distance_miles,
    )
    stops = optimizer.find_optimal_stops()
    print(stops)
    print(route.distance_miles)
