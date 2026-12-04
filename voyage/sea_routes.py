"""Display-only sea-lane polylines, so the maps draw routes around land instead of across it.

data/sea_routes.json is built by scripts/build_sea_routes.py from the searoute package and
Eurostat's MARNET shipping-lane network. For each pair it keeps the passage choice (Suez,
Panama, Cape and so on) whose length is closest to the data's route_distance_nm. The engine
never reads it: every calculation keeps the data pack's distances.
"""
import json
from functools import lru_cache
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "data" / "sea_routes.json"


@lru_cache(maxsize=1)
def _routes():
    try:
        return json.loads(PATH.read_text(encoding="utf-8"))["routes"]
    except (OSError, ValueError, KeyError):
        return {}


def sea_path(origin, destination):
    """[[lon, lat], ...] from origin to destination, or None when the pair was not built (the
    maps then fall back to their schematic arc). Longitudes are continuous, so a Pacific
    crossing runs past +/-180 instead of jumping; the first point is the origin's own longitude."""
    route = _routes().get(f"{origin}>{destination}")
    if route:
        return [list(point) for point in route["path"]]
    route = _routes().get(f"{destination}>{origin}")
    if route:
        path = [list(point) for point in reversed(route["path"])]
        # Start the reversed line at the origin's own longitude, not 360 degrees away from it.
        shift = 360 * round(path[0][0] / 360) if abs(path[0][0]) > 180 else 0
        return [[lon - shift, lat] for lon, lat in path]
    return None


__all__ = ["sea_path"]
