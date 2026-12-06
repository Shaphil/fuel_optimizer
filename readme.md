# Fuel Route & Stop Optimizer API

Django REST Framework service that resolves US start and end locations, computes a driving route via OSRM (with fallback
and caching), snaps fuel stations onto the route using a spatial `KDTree`, and selects cost-effective fuel stops within
a vehicle's maximum range (default `500` miles at `10` MPG). Also includes a Django-served HTML/Canvas map viewer
(`/?start=...&end=...`).

## Architecture & Optimization Approach

1. **Location Validation & Geocoding (`routing_api/services/routing.py`):**
    - Validates and resolves start/end inputs via `geopy` (`ArcGIS`) with process-level caching and US bounds checking.
    - Raises clear `400` / `502` responses for invalid inputs, non-US locations, ambiguous matches, or upstream errors.
2. **Route Retrieval & Caching:**
    - Queries OSRM for driving geometry and distance/duration with explicit request timeouts, caching, and fallback
      handling if OSRM is unavailable or times out.
3. **Spatial Station Snapping & Fuel Stop Selection (`routing_api/services/optimizer.py`):**
    - Loads deduplicated fuel stations (`stations_deduped.csv`), computes cumulative route distance in miles, and
      queries a `scipy.spatial.KDTree` to snap stations within the configured degree threshold.
    - Runs `FuelOptimizer.find_optimal_stops()` to enforce the `vehicle_range` constraint (default `500.0` miles), avoid
      dead ends, calculate fuel consumption at `10.0` MPG (`gallons_estimated` and `cost_estimated`), and raise a
      descriptive error if a leg is unreachable ("Fuel Desert").
4. **API & Map Viewer (`routing_api/views.py`, `routing_api/templates/index.html`):**
    - `POST /api/fuel-stops/` returns route metadata, coordinates, selected stops, and fuel/cost summary totals.
    - `GET /` renders `index.html` via `TemplateView`, supporting query parameters
      (`?start=...&end=...&vehicle_range=...`) to plot the route and highlight fuel stop pins on an interactive canvas
      map.

## Setup & Installation

```bash
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### Environment Variables

Configure via `.env` or your shell environment:

- `DJANGO_SECRET_KEY`: Django secret key (use a strong value in non-local environments)
- `DEBUG`: `True` or `False` (default `True` for local dev)
- `GEOCODE_TIMEOUT_SECONDS`: Geocoding request timeout in seconds (e.g., `5`)
- `ROUTING_TIMEOUT_SECONDS`: OSRM routing request timeout in seconds (e.g., `8`)
- `ALLOW_NON_CONUS_US`: Optional flag if non-contiguous US bounds are enabled

## Running Tests & Server

```bash
python manage.py migrate
python manage.py test
python manage.py runserver
```

Open `http://127.0.0.1:8000/?start=Houston,%20TX&end=Chicago,%20IL` to view the map and stop breakdown in the browser.

## API Usage

### Request

```http
POST /api/fuel-stops/
Content-Type: application/json

{
  "start": "Houston, TX",
  "end": "Chicago, IL",
  "vehicle_range": 500
}
```

### Sample Response (`200 OK`)

```json
{
  "origin": {
    "input": "Houston, TX",
    "lat": 29.7604,
    "lon": -95.3698
  },
  "destination": {
    "input": "Chicago, IL",
    "lat": 41.8781,
    "lon": -87.6298
  },
  "route": {
    "distance_miles": 1082.31,
    "duration_seconds": 56420.0,
    "source": "osrm",
    "coordinates": [
      [
        29.7604,
        -95.3698
      ]
    ]
  },
  "stops": [
    {
      "OPIS Truckstop ID": "1234",
      "Truckstop Name": "Example Travel Plaza",
      "lat": 34.7465,
      "lon": -92.2896,
      "miles_along": 438.2,
      "segment_miles": 438.2,
      "gallons_estimated": 43.82,
      "Retail Price": 3.55,
      "cost_estimated": 155.56
    }
  ],
  "summary": {
    "stops_count": 2,
    "total_gallons_estimated": 108.231,
    "total_fuel_cost_estimated": 389.40
  }
}
```

### Error Responses

- `400 Bad Request`: Missing/invalid fields, non-US or ambiguous locations, or unreachable fuel stops along the route.
- `502 Bad Gateway`: Upstream geocoding or routing failure when no fallback route is available.
