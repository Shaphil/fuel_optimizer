from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient
from unittest.mock import patch

from .services.optimizer import FuelOptimizer, snap_stations_to_route


class FuelOptimizerTests(TestCase):
    def test_range_limit_and_10mpg_cost_math(self):
        coords = [(29.76 + i * 0.12, -95.37 + i * 0.08) for i in range(120)]
        stations = [
            {"OPIS Truckstop ID": "1", "Truckstop Name": "Cheap Stop", "Retail Price": 3.50, "miles_along": 420.0},
            {"OPIS Truckstop ID": "2", "Truckstop Name": "Mid Stop", "Retail Price": 4.10, "miles_along": 490.0},
            {"OPIS Truckstop ID": "3", "Truckstop Name": "Late Stop", "Retail Price": 3.80, "miles_along": 910.0},
        ]
        stops = FuelOptimizer(
            route_coords=coords,
            candidate_stations=stations,
            vehicle_range=500.0,
            total_miles=1080.0,
            mpg=10.0,
        ).find_optimal_stops()

        self.assertGreaterEqual(len(stops), 2)
        prev_miles = 0.0
        for stop in stops:
            self.assertLessEqual(stop["miles_along"] - prev_miles, 500.0)
            expected_gallons = round(stop["segment_miles"] / 10.0, 3)
            expected_cost = round(expected_gallons * stop["Retail Price"], 2)
            self.assertEqual(stop["gallons_estimated"], expected_gallons)
            self.assertEqual(stop["cost_estimated"], expected_cost)
            prev_miles = stop["miles_along"]
        self.assertLessEqual(1080.0 - prev_miles, 500.0)

    def test_fuel_desert_raises_value_error(self):
        coords = [(30.0, -95.0), (38.0, -95.0)]
        stations = [
            {"OPIS Truckstop ID": "1", "Truckstop Name": "Too Far", "Retail Price": 3.75, "miles_along": 650.0}
        ]
        opt = FuelOptimizer(
            route_coords=coords,
            candidate_stations=stations,
            vehicle_range=500.0,
            total_miles=900.0,
        )
        with self.assertRaises(ValueError):
            opt.find_optimal_stops()

    def test_snap_stations_filters_by_threshold(self):
        route_coords = [(30.0, -95.0), (31.0, -95.0), (32.0, -95.0)]
        stations = [
            {"OPIS Truckstop ID": "S1", "Truckstop Name": "Near", "lat": 31.01, "lon": -95.01, "Retail Price": 3.60},
            {"OPIS Truckstop ID": "S2", "Truckstop Name": "Far", "lat": 40.0, "lon": -80.0, "Retail Price": 3.90},
        ]
        snapped = snap_stations_to_route(route_coords, stations=stations, threshold=0.15)
        ids = [s["OPIS Truckstop ID"] for s in snapped]
        self.assertIn("S1", ids)
        self.assertNotIn("S2", ids)

    @patch("routing_api.views.get_route", side_effect=ValueError("Outside US"))
    def test_non_us_location_returns_400(self, _mock_route):
        client = APIClient()
        resp = client.post(
            "/api/fuel-stops/",
            {"start": "Houston, TX", "end": "Toronto, ON"},
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
