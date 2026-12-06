"""
routing module.
Route resolution and driving geometry service.
"""

import httpx
import math
import os

from dataclasses import dataclass
from geopy.geocoders import ArcGIS
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union
from urllib.parse import quote

Coord = Tuple[float, float]  # (lat, lon)
LocationInput = Union[str, Sequence[float], Tuple[float, float]]

DEFAULT_OSRM_BASE_URL = "https://router.project-osrm.org"
METERS_PER_MILE = 1609.344
EARTH_RADIUS_MILES = 3958.7613

ROUTING_TIMEOUT_SECONDS = float(os.getenv("ROUTING_TIMEOUT_SECONDS", "15.0"))
GEOCODE_TIMEOUT_SECONDS = float(os.getenv("GEOCODE_TIMEOUT_SECONDS", "10.0"))
ALLOW_NON_CONUS_US = os.getenv("ALLOW_NON_CONUS_US", "true").lower() == "true"

_GEOCODER = ArcGIS(timeout=GEOCODE_TIMEOUT_SECONDS)
_GEOCODE_CACHE: Dict[str, Optional[Coord]] = {}
_ROUTE_CACHE: Dict[Tuple[float, float, float, float], "RouteResult"] = {}


def is_within_usa(coord: Coord, allow_ak_hi: bool = ALLOW_NON_CONUS_US) -> bool:
    """Return True if (lat, lon) falls within US bounding boxes."""
    lat, lon = coord
    in_conus = 24.396308 <= lat <= 49.384358 and -125.0 <= lon <= -66.93457
    if in_conus:
        return True
    if not allow_ak_hi:
        return False
    in_alaska = 51.2 <= lat <= 71.5388 and -179.9 <= lon <= -129.9795
    in_hawaii = 18.910361 <= lat <= 28.402123 and -178.334698 <= lon <= -154.806773
    return in_alaska or in_hawaii


def validate_us_location(coord: Coord, label: str) -> Coord:
    """Ensure coordinate falls within allowed US bounds or raise ValueError."""
    if not is_within_usa(coord):
        raise ValueError(
            f"{label.capitalize()} location ({coord[0]:.4f}, {coord[1]:.4f}) is outside the United States."
        )
    return coord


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


def _pick_geocode_match(candidates: Any, query: str) -> Any:
    """Select a single unambiguous location candidate or raise ValueError if ambiguous."""
    if not candidates:
        return None
    if not isinstance(candidates, list):
        return candidates

    us_matches = [
        loc
        for loc in candidates
        if is_within_usa((float(loc.latitude), float(loc.longitude)))
    ]
    if not us_matches:
        return candidates[0]

    if len(us_matches) > 1:
        top_score = us_matches[0].raw.get("score")
        second_score = us_matches[1].raw.get("score")
        top_addr = (us_matches[0].address or "").strip().lower()
        second_addr = (us_matches[1].address or "").strip().lower()
        if top_addr != second_addr and (
                top_score is None
                or second_score is None
                or abs(float(top_score) - float(second_score)) < 10.0
        ):
            raise ValueError(
                f"Ambiguous location {query!r}; please include state or more specific details."
            )

    return us_matches[0]


def resolve_location(location: LocationInput) -> Coord:
    """Resolve a 'City, State' string or [lat, lon] / (lat, lon) pair to a US (lat, lon)."""
    if isinstance(location, (list, tuple)) and len(location) == 2:
        try:
            lat = float(location[0])
            lon = float(location[1])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid coordinate pair: {location!r}") from exc
        coord = (lat, lon)
        validate_us_location(coord, "Coordinate")
        return coord

    if not isinstance(location, str) or not location.strip():
        raise ValueError(f"Invalid location input: {location!r}")

    query = location.strip()
    cache_key = query.lower()
    if cache_key in _GEOCODE_CACHE:
        cached = _GEOCODE_CACHE[cache_key]
        if cached is None:
            raise ValueError(f"Could not geocode location: {query!r}")
        validate_us_location(cached, query)
        return cached

    # Append USA if state/country isn't already specified
    search_query = (
        query if "usa" in cache_key or "united states" in cache_key else f"{query}, USA"
    )
    try:
        raw_res = _GEOCODER.geocode(search_query, exactly_one=False, limit=3)
        match = _pick_geocode_match(raw_res, query)
        if match is None and search_query != query:
            raw_res = _GEOCODER.geocode(query, exactly_one=False, limit=3)
            match = _pick_geocode_match(raw_res, query)
    except ValueError:
        raise
    except Exception as exc:
        raise RuntimeError(f"Geocoding error for {query!r}: {exc}") from exc

    if match is None:
        _GEOCODE_CACHE[cache_key] = None
        raise ValueError(f"Could not geocode location: {query!r}")

    coord = (float(match.latitude), float(match.longitude))
    validate_us_location(coord, query)
    _GEOCODE_CACHE[cache_key] = coord
    return coord


def _fetch_osrm_route(
        origin: Coord,
        destination: Coord,
        osrm_base_url: str = DEFAULT_OSRM_BASE_URL,
        timeout_seconds: float = ROUTING_TIMEOUT_SECONDS,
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
    request_timeout = httpx.Timeout(
        connect=min(3.0, timeout_seconds),
        read=timeout_seconds,
        write=min(5.0, timeout_seconds),
        pool=min(5.0, timeout_seconds),
    )

    try:
        with httpx.Client(timeout=request_timeout) as client:
            resp = client.get(url)
            resp.raise_for_status()
            payload: Dict[str, Any] = resp.json()
    except Exception:
        return None

    if payload.get("code") and payload.get("code") != "Ok":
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

    osrm_result = _fetch_osrm_route(
        orig_coord,
        dest_coord,
        osrm_base_url=osrm_base_url,
        timeout_seconds=ROUTING_TIMEOUT_SECONDS,
    )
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
