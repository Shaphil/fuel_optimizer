"""
routing module.
Route resolution and driving geometry service.
"""

from dataclasses import dataclass
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union
from urllib.parse import quote

import httpx
from geopy.geocoders import ArcGIS

Coord = Tuple[float, float]  # (lat, lon)
LocationInput = Union[str, Sequence[float], Tuple[float, float]]

DEFAULT_OSRM_BASE_URL = "https://router.project-osrm.org"
METERS_PER_MILE = 1609.344
EARTH_RADIUS_MILES = 3958.7613

_GEOCODER = ArcGIS(timeout=10)
_GEOCODE_CACHE: Dict[str, Optional[Coord]] = {}
_ROUTE_CACHE: Dict[Tuple[float, float, float, float], "RouteResult"] = {}


@dataclass(frozen=True)
class RouteResult:
    """Resolved driving route between origin and destination."""

    origin_coord: Coord
    destination_coord: Coord
    distance_miles: float
    duration_seconds: float
    coords: List[Coord]  # List of (lat, lon) points
    source: str


def _straight_line_miles(p1: Coord, p2: Coord) -> float:
    lat1, lon1 = p1
    lat2, lon2 = p2
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    )
    return 2.0 * EARTH_RADIUS_MILES * math.asin(min(1.0, math.sqrt(a)))


def resolve_location(location: LocationInput) -> Coord:
    """Resolve a 'City, State' string or [lat, lon] / (lat, lon) pair to (lat, lon)."""
    if isinstance(location, (list, tuple)) and len(location) == 2:
        lat = float(location[0])
        lon = float(location[1])
        return (lat, lon)

    if not isinstance(location, str) or not location.strip():
        raise ValueError(f"Invalid location input: {location!r}")

    query = location.strip()
    cache_key = query.lower()
    if cache_key in _GEOCODE_CACHE:
        cached = _GEOCODE_CACHE[cache_key]
        if cached is None:
            raise ValueError(f"Could not geocode location: {query!r}")
        return cached

    # Append USA if state/country isn't already specified
    search_query = (
        query if "usa" in cache_key or "united states" in cache_key else f"{query}, USA"
    )
    try:
        geo_res = _GEOCODER.geocode(search_query)
        if geo_res is None and search_query != query:
            geo_res = _GEOCODER.geocode(query)
    except Exception as exc:
        raise RuntimeError(f"Geocoding error for {query!r}: {exc}") from exc

    if geo_res is None:
        _GEOCODE_CACHE[cache_key] = None
        raise ValueError(f"Could not geocode location: {query!r}")

    coord = (float(geo_res.latitude), float(geo_res.longitude))
    _GEOCODE_CACHE[cache_key] = coord
    return coord


def _fetch_osrm_route(
    origin: Coord,
    destination: Coord,
    osrm_base_url: str = DEFAULT_OSRM_BASE_URL,
    timeout_seconds: float = 15.0,
) -> Optional[RouteResult]:
    """Fetch driving route from OSRM; returns None if unavailable or failed."""
    orig_lat, orig_lon = origin
    dest_lat, dest_lon = destination

    # OSRM expects lon,lat;lon,lat
    coords_param = f"{orig_lon},{orig_lat};{dest_lon},{dest_lat}"
    url = (
        f"{osrm_base_url.rstrip('/')}/route/v1/driving/{quote(coords_param)}"
        "?overview=full&geometries=geojson"
    )

    try:
        with httpx.Client(timeout=timeout_seconds) as client:
            resp = client.get(url)
            resp.raise_for_status()
            payload: Dict[str, Any] = resp.json()
    except Exception:
        return None

    routes = payload.get("routes") or []
    if not routes:
        return None

    route_data = routes[0]
    distance_meters = float(route_data.get("distance", 0.0))
    duration_seconds = float(route_data.get("duration", 0.0))
    geometry = route_data.get("geometry") or {}
    raw_coords = geometry.get("coordinates") or []

    # Flip GeoJSON [lon, lat] -> (lat, lon)
    coords: List[Coord] = [
        (float(pt[1]), float(pt[0]))
        for pt in raw_coords
        if isinstance(pt, (list, tuple)) and len(pt) >= 2
    ]
    if len(coords) < 2:
        return None

    return RouteResult(
        origin_coord=origin,
        destination_coord=destination,
        distance_miles=distance_meters / METERS_PER_MILE,
        duration_seconds=duration_seconds,
        coords=coords,
        source="osrm",
    )


def get_route(
    origin: LocationInput,
    destination: LocationInput,
    osrm_base_url: str = DEFAULT_OSRM_BASE_URL,
) -> RouteResult:
    """Get a driving route between origin and destination with fallback."""
    orig_coord = resolve_location(origin)
    dest_coord = resolve_location(destination)

    cache_key = (
        round(orig_coord[0], 5),
        round(orig_coord[1], 5),
        round(dest_coord[0], 5),
        round(dest_coord[1], 5),
    )
    if cache_key in _ROUTE_CACHE:
        return _ROUTE_CACHE[cache_key]

    osrm_result = _fetch_osrm_route(orig_coord, dest_coord, osrm_base_url=osrm_base_url)
    if osrm_result is not None:
        _ROUTE_CACHE[cache_key] = osrm_result
        return osrm_result

    # Fallback straight-line segment if OSRM is down/rate-limited
    straight_miles = _straight_line_miles(orig_coord, dest_coord)
    fallback = RouteResult(
        origin_coord=orig_coord,
        destination_coord=dest_coord,
        distance_miles=straight_miles,
        duration_seconds=(straight_miles / 55.0) * 3600.0,
        coords=[orig_coord, dest_coord],
        source="fallback_haversine",
    )
    _ROUTE_CACHE[cache_key] = fallback
    return fallback
