"""preprocess_stations module."""

import argparse
import json
import os
import time
from pathlib import Path
from typing import Dict, Optional, Tuple

import pandas as pd
from geopy.exc import GeopyError
from geopy.geocoders import ArcGIS


DEFAULT_INPUT = Path("routing_api/data/fuel-prices-for-be-assessment.csv")
DEFAULT_OUTPUT = Path("routing_api/data/geocoded_stations.csv")
DEFAULT_CACHE = Path("routing_api/data/geocode_cache.json")


def make_address_key(address: str, city: str, state: str) -> str:
    return f"{address.strip()}, {city.strip()}, {state.strip()}, USA"


def make_city_state_key(city: str, state: str) -> str:
    return f"{city.strip()}, {state.strip()}, USA"


def load_cache(cache_path: Path) -> Dict[str, Optional[Tuple[float, float]]]:
    if not cache_path.exists():
        return {}
    with cache_path.open("r", encoding="utf-8") as f:
        raw = json.load(f)
    return {
        k: (float(v[0]), float(v[1])) if isinstance(v, list) and len(v) == 2 else None
        for k, v in raw.items()
    }


def save_cache(cache_path: Path, cache: Dict[str, Optional[Tuple[float, float]]]) -> None:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = cache_path.with_suffix(".json.tmp")
    with tmp_path.open("w", encoding="utf-8") as f:
        json.dump(cache, f, indent=2)
    os.replace(tmp_path, cache_path)


def geocode_with_retry(
    geolocator: ArcGIS,
    query: str,
    retries: int = 3,
    backoff_sec: float = 1.5,
) -> Optional[Tuple[float, float]]:
    for attempt in range(1, retries + 1):
        try:
            loc = geolocator.geocode(query)
            if loc is not None:
                return (float(loc.latitude), float(loc.longitude))
            return None
        except (GeopyError, TimeoutError, Exception) as exc:
            if attempt == retries:
                print(f"[WARN] Failed '{query}' after {retries} attempts: {exc}")
                return None
            time.sleep(backoff_sec * attempt)
    return None


def preprocess_stations(
    input_csv: Path,
    output_csv: Path,
    cache_path: Path,
    checkpoint_every: int = 25,
    delay_sec: float = 0.25,
    timeout_sec: int = 10,
) -> None:
    df = pd.read_csv(input_csv)
    for col in ("Truckstop Name", "Address", "City", "State"):
        df[col] = df[col].astype(str).str.strip()

    df["_full_query"] = df.apply(
        lambda r: make_address_key(r["Address"], r["City"], r["State"]), axis=1
    )
    df["_fallback_query"] = df.apply(
        lambda r: make_city_state_key(r["City"], r["State"]), axis=1
    )

    unique_pairs = df[["_full_query", "_fallback_query"]].drop_duplicates().reset_index(drop=True)
    cache = load_cache(cache_path)
    geolocator = ArcGIS(timeout=timeout_sec)

    total = len(unique_pairs)
    processed_since_save = 0
    print(f"Loaded {len(df)} rows | {total} unique addresses | {len(cache)} already cached.")

    try:
        for idx, row in unique_pairs.iterrows():
            full_q = row["_full_query"]
            fallback_q = row["_fallback_query"]

            if full_q in cache:
                continue

            coords = geocode_with_retry(geolocator, full_q)
            if coords is None and fallback_q:
                if fallback_q not in cache:
                    cache[fallback_q] = geocode_with_retry(geolocator, fallback_q)
                coords = cache[fallback_q]

            cache[full_q] = coords
            processed_since_save += 1

            if processed_since_save >= checkpoint_every:
                save_cache(cache_path, cache)
                processed_since_save = 0
                print(f"[CHECKPOINT] Progress {idx + 1}/{total} saved to {cache_path}")

            if delay_sec > 0:
                time.sleep(delay_sec)
    finally:
        save_cache(cache_path, cache)
        print(f"[SAVED] Final cache checkpoint written to {cache_path}")

    df["lat"] = df["_full_query"].map(lambda q: cache.get(q)[0] if cache.get(q) else None)
    df["lon"] = df["_full_query"].map(lambda q: cache.get(q)[1] if cache.get(q) else None)

    out_df = df.drop(columns=["_full_query", "_fallback_query"])
    output_csv.parent.mkdir(parents=True, exist_ok=True)
    out_df.to_csv(output_csv, index=False)

    resolved = out_df["lat"].notna().sum()
    print(f"Done. Wrote {len(out_df)} rows ({resolved} with coordinates) to {output_csv}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Geocode fuel station CSV with checkpointing.")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--checkpoint-every", type=int, default=25)
    parser.add_argument("--delay", type=float, default=0.25)
    parser.add_argument("--timeout", type=int, default=10)
    args = parser.parse_args()

    preprocess_stations(
        input_csv=args.input,
        output_csv=args.output,
        cache_path=args.cache,
        checkpoint_every=args.checkpoint_every,
        delay_sec=args.delay,
        timeout_sec=args.timeout,
    )
