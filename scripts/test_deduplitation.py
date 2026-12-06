"""test_deduplitation module."""

import pandas as pd

geo = pd.read_csv("routing_api/data/geocoded_stations.csv")
dedup = pd.read_csv("routing_api/data/stations_deduped.csv")

assert len(dedup) == geo["OPIS Truckstop ID"].nunique()
assert dedup["OPIS Truckstop ID"].is_unique
assert dedup[["lat", "lon", "Retail Price"]].notna().all().all()
assert (dedup["Retail Price"] > 0).all()
assert set(geo["OPIS Truckstop ID"]) == set(dedup["OPIS Truckstop ID"])

# Confirm every station's kept price equals the minimum price for that ID
min_prices = geo.groupby("OPIS Truckstop ID")["Retail Price"].min()
assert (
        dedup.set_index("OPIS Truckstop ID")["Retail Price"]
        == min_prices.reindex(dedup["OPIS Truckstop ID"])
).all()

print("All checks passed! Count:", len(dedup))
