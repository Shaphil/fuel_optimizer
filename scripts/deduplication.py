"""Deduplication module for geocoded truckstop stations."""

from pathlib import Path
from typing import Optional

import pandas as pd

DEFAULT_INPUT_CSV = Path("routing_api/data/geocoded_stations.csv")
DEFAULT_OUTPUT_CSV = Path("routing_api/data/stations_deduped.csv")


def deduplicate_stations(
    input_path: Path = DEFAULT_INPUT_CSV,
    output_path: Optional[Path] = DEFAULT_OUTPUT_CSV,
) -> pd.DataFrame:
    """Deduplicate stations by OPIS Truckstop ID, keeping the lowest Retail Price."""
    df = pd.read_csv(input_path)

    for col in ("OPIS Truckstop ID", "Truckstop Name", "Address", "City", "State"):
        if col in df.columns:
            df[col] = df[col].astype(str).str.strip()

    df["Retail Price"] = pd.to_numeric(df["Retail Price"], errors="coerce")
    df["lat"] = pd.to_numeric(df["lat"], errors="coerce")
    df["lon"] = pd.to_numeric(df["lon"], errors="coerce")

    clean = df.dropna(subset=["OPIS Truckstop ID", "lat", "lon", "Retail Price"]).copy()
    clean = clean[clean["OPIS Truckstop ID"] != ""]
    clean = clean[clean["Retail Price"] > 0]

    deduped = (
        clean.sort_values(
            by=["Retail Price", "OPIS Truckstop ID"],
            ascending=[True, True],
            kind="mergesort",
        )
        .drop_duplicates(subset=["OPIS Truckstop ID"], keep="first")
        .reset_index(drop=True)
    )

    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        deduped.to_csv(output_path, index=False)

    return deduped


if __name__ == "__main__":
    result = deduplicate_stations()
    print(
        f"Saved {len(result)} unique stations (by OPIS Truckstop ID) to {DEFAULT_OUTPUT_CSV}."
    )
