"""
optimizer module.
Fuel stop optimization using KDTree corridor snapping and greedy stop selection.
"""

import math
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from scipy.spatial import KDTree

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DEFAULT_STATIONS_CSV = BASE_DIR / "routing_api" / "data" / "stations_deduped.csv"
EARTH_RADIUS_MILES: float = 3958.7613
DEFAULT_VEHICLE_RANGE_MILES: float = 500.0
DEFAULT_MPG: float = 10.0

_STATIONS_CACHE: Dict[str, List[Dict[str, Any]]] = {}
_CACHE_LOCK = threading.Lock()


def haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute great-circle distance in miles between two (lat, lon) points."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    )
    return 2.0 * EARTH_RADIUS_MILES * math.asin(min(1.0, math.sqrt(a)))


def get_total_distance(route_coords: Sequence[Tuple[float, float]]) -> float:
    """Compute total route distance in miles across consecutive (lat, lon) points."""
    if not route_coords or len(route_coords) < 2:
        return 0.0

    total = 0.0
    for idx in range(1, len(route_coords)):
        lat1, lon1 = route_coords[idx - 1]
        lat2, lon2 = route_coords[idx]
        total += haversine_miles(lat1, lon1, lat2, lon2)
    return total


def load_stations(csv_path: Path = DEFAULT_STATIONS_CSV) -> List[Dict[str, Any]]:
    """Load deduplicated station records from CSV once per process and cache in memory."""
    resolved_path = Path(csv_path).resolve()
    cache_key = str(resolved_path)

    cached = _STATIONS_CACHE.get(cache_key)
    if cached is not None:
        return cached

    with _CACHE_LOCK:
        cached = _STATIONS_CACHE.get(cache_key)
        if cached is not None:
            return cached

        if not resolved_path.exists():
            raise FileNotFoundError(f"Stations CSV not found at: {resolved_path}")

        df = pd.read_csv(resolved_path)
        df["OPIS Truckstop ID"] = df["OPIS Truckstop ID"].astype(str).str.strip()
        df["Truckstop Name"] = df["Truckstop Name"].astype(str).str.strip()
        df["Address"] = df["Address"].astype(str).str.strip()
        df["City"] = df["City"].astype(str).str.strip()
        df["State"] = df["State"].astype(str).str.strip()
        df["Retail Price"] = pd.to_numeric(df["Retail Price"], errors="coerce")
        df["lat"] = pd.to_numeric(df["lat"], errors="coerce")
        df["lon"] = pd.to_numeric(df["lon"], errors="coerce")

        clean = df.dropna(
            subset=["OPIS Truckstop ID", "lat", "lon", "Retail Price"]
        ).copy()
        clean = clean[
            (clean["Retail Price"] > 0)
            & (clean["lat"].between(-90.0, 90.0))
            & (clean["lon"].between(-180.0, 180.0))
        ]

        records = clean.to_dict(orient="records")
        _STATIONS_CACHE[cache_key] = records
        return records


def snap_stations_to_route(
    route_coords: Sequence[Tuple[float, float]],
    stations: Optional[Sequence[Dict[str, Any]]] = None,
    threshold: float = 0.15,
) -> List[Dict[str, Any]]:
    """Snap stations within `threshold` coordinate degrees of `route_coords`."""
    station_list = list(stations) if stations is not None else load_stations()
    if not route_coords or not station_list:
        return []

    tree = KDTree(route_coords)
    total_dist = get_total_distance(route_coords)
    n_coords = len(route_coords)
    candidate_stations: List[Dict[str, Any]] = []

    for station in station_list:
        dist, index = tree.query([station["lat"], station["lon"]])
        if dist < threshold:
            snapped = dict(station)
            snapped["miles_along"] = (index / n_coords) * total_dist
            snapped["kd_dist"] = float(dist)
            candidate_stations.append(snapped)

    return candidate_stations


class FuelOptimizer:
    """Greedy fuel-stop selector along a route within a fixed vehicle range."""

    def __init__(
        self,
        route_coords: Sequence[Tuple[float, float]],
        candidate_stations: Sequence[Dict[str, Any]],
        vehicle_range: float = DEFAULT_VEHICLE_RANGE_MILES,
        total_miles: Optional[float] = None,
        mpg: float = DEFAULT_MPG,
    ) -> None:
        self.route = list(route_coords)
        self.stations = sorted(candidate_stations, key=lambda x: x["miles_along"])
        self.range = float(vehicle_range)
        self.mpg = float(mpg)
        self.total_miles = (
            float(total_miles)
            if total_miles is not None and total_miles > 0
            else get_total_distance(self.route)
        )

    def _to_json_safe(self, value: Any) -> Any:
        if isinstance(value, np.floating):
            return float(value)
        if isinstance(value, np.integer):
            return int(value)
        if isinstance(value, np.bool_):
            return bool(value)
        if isinstance(value, dict):
            return {k: self._to_json_safe(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self._to_json_safe(v) for v in value]
        return value

    def serialize_stops(self, stops: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return [self._to_json_safe(stop) for stop in stops]

    def find_optimal_stops(self) -> List[Dict[str, Any]]:
        """Return ordered fuel stops needed to complete the route."""
        stops: List[Dict[str, Any]] = []
        curr_dist = 0.0
        max_steps = len(self.stations) + 2
        steps = 0

        while curr_dist + self.range < self.total_miles and steps < max_steps:
            steps += 1
            reachable = [
                s
                for s in self.stations
                if curr_dist < s["miles_along"] <= curr_dist + self.range
            ]
            if not reachable:
                raise ValueError(f"Fuel Desert at {curr_dist:.2f} miles")

            best_stop = dict(min(reachable, key=lambda x: x["Retail Price"]))
            segment_miles = max(0.0, float(best_stop["miles_along"]) - curr_dist)
            gallons = segment_miles / self.mpg
            cost = gallons * float(best_stop["Retail Price"])

            best_stop["segment_miles"] = round(segment_miles, 2)
            best_stop["gallons_estimated"] = round(gallons, 3)
            best_stop["cost_estimated"] = round(cost, 2)

            stops.append(best_stop)
            curr_dist = float(best_stop["miles_along"])

        return self.serialize_stops(stops)
