"""Build data/sea_routes.json: display sea-lane polylines for every ballast and laden pair.

The maps draw these lines instead of straight arcs, so a route bends around land the way a
ship would. The engine never reads this file; its distances stay the data pack's
route_distance_nm. Only the drawing changes.

For each pair the script asks the searoute package (Apache-2.0, with Eurostat's MARNET
shipping-lane network) for the shortest sea path under several passage restrictions (with and
without Suez, Panama, Malacca and so on) and keeps the one whose length is closest to the
data's route_distance_nm. A Brazil to China voyage priced at a Cape of Good Hope distance is
therefore drawn round the Cape, never through a canal the calculation did not assume.

Regenerate after adding ports or pairs (needs `pip install searoute`; the app does not):

    python scripts/build_sea_routes.py            # writes data/sea_routes.json, prints the comparison
    python scripts/build_sea_routes.py --csv out.csv   # also writes the per-pair comparison
"""
import argparse
import csv
import itertools
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

OUTPUT = ROOT / "data" / "sea_routes.json"
# Passages the network can avoid. Every combination is tried; the default restriction on the
# Northwest Passage (not a commercial route for these ships) is always applied.
OPTIONAL = ("suez", "panama", "malacca", "sunda", "babalmandab", "chili")
# Every ship in the data is a Capesize. Loaded to 18 m or more, it cannot use the Panama Canal
# (Neopanamax locks take 15.2 m draft), so laden legs never take it; in ballast it can.
LADEN_CLOSED = ("panama",)
KM_PER_NM = 1.852
TOLERANCE_DEG = 0.04  # Douglas-Peucker tolerance; the maps never zoom in further than this shows
CORNER_DEG = 0.6  # largest corner rounding, in degrees


def pairs(tables):
    """(origin, destination) -> {"kind", "data_nm"} for every ballast and laden leg in the data."""
    found = {}
    for row in tables["ballast_distances"]:
        found[(row["origin_port"], row["destination_port"])] = {
            "kind": "ballast", "data_nm": float(row["route_distance_nm"])}
    for row in tables["laden_routes"]:
        key = (row["origin_port"], row["destination_port"])
        entry = found.setdefault(key, {"kind": "laden", "data_nm": float(row["route_distance_nm"])})
        if entry["kind"] == "ballast":
            entry["kind"] = "ballast+laden"
    return found


def unwrap(path):
    """Make longitudes continuous, so a Pacific crossing runs past 180 instead of jumping."""
    result = [list(path[0])]
    for lon, lat in path[1:]:
        previous = result[-1][0]
        lon += 360 * round((previous - lon) / 360)
        result.append([lon, lat])
    return result


def simplify(points, tolerance):
    """Douglas-Peucker on lon/lat, keeping both ends."""
    if len(points) < 3:
        return points
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        first, last = stack.pop()
        (x1, y1), (x2, y2) = points[first], points[last]
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy)
        worst, index = 0.0, None
        for i in range(first + 1, last):
            x, y = points[i]
            distance = (abs(dy * (x - x1) - dx * (y - y1)) / length) if length else math.hypot(x - x1, y - y1)
            if distance > worst:
                worst, index = distance, i
        if index is not None and worst > tolerance:
            keep[index] = True
            stack += [(first, index), (index, last)]
    return [p for p, k in zip(points, keep) if k]


def round_corners(points, radius=CORNER_DEG, share=.3, steps=3):
    """Replace each interior vertex with a short quadratic curve, so the lane reads as a smooth
    line. The curve starts at most `radius` degrees (and `share` of either segment) from the
    vertex, which keeps it inside narrow straits where the segments are short."""
    if len(points) < 3:
        return points
    result = [points[0]]
    for before, corner, after in zip(points, points[1:], points[2:]):
        cut = min(radius, share * math.dist(before, corner), share * math.dist(corner, after))
        turn = abs((math.atan2(after[1] - corner[1], after[0] - corner[0]) -
                    math.atan2(corner[1] - before[1], corner[0] - before[0]) + math.pi) % (2 * math.pi) - math.pi)
        if cut <= 1e-6 or turn < math.radians(12):  # a gentle bend already reads as a curve
            result.append(corner)
            continue
        start = [c + (b - c) * cut / math.dist(before, corner) for b, c in zip(before, corner)]
        end = [c + (a - c) * cut / math.dist(corner, after) for a, c in zip(after, corner)]
        for i in range(steps + 1):
            t = i / steps
            result.append([(1 - t) ** 2 * s + 2 * (1 - t) * t * c + t * t * e
                           for s, c, e in zip(start, corner, end)])
    result.append(points[-1])
    return result


def great_circle_nm(a, b):
    lon1, lat1, lon2, lat2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371.0088 * math.asin(min(1, math.sqrt(h))) / KM_PER_NM


def best_route(searoute, origin, destination, data_nm, closed=()):
    """The candidate whose length is closest to data_nm; ties go to fewer restrictions."""
    candidates, seen = [], set()
    for size in range(len(OPTIONAL) + 1):
        for extra in itertools.combinations(OPTIONAL, size):
            if set(extra) & set(closed):
                continue
            restrictions = ["northwest", *closed, *extra]
            try:
                feature = searoute.searoute(origin, destination, units="naut", append_orig_dest=True,
                                            restrictions=restrictions, return_passages=True)
            except Exception:  # no path once too much is closed off
                continue
            coordinates = feature["geometry"]["coordinates"]
            if not coordinates or not math.isfinite(feature["properties"]["length"]):
                continue
            signature = (round(feature["properties"]["length"], 1), len(coordinates))
            if signature in seen:
                continue
            seen.add(signature)
            candidates.append({"nm": feature["properties"]["length"], "restrictions": [*closed, *extra],
                               "passages": sorted(feature["properties"].get("traversed_passages") or []),
                               "path": coordinates})
    return min(candidates, key=lambda c: (abs(c["nm"] - data_nm), len(c["restrictions"]))), candidates


def build(tables, where):
    import searoute
    routes, report = {}, []
    for (origin, destination), info in sorted(pairs(tables).items()):
        if origin not in where or destination not in where:
            report.append({"pair": f"{origin}>{destination}", "kind": info["kind"], "data_nm": info["data_nm"],
                           "note": "no map position"})
            continue
        start = (where[origin]["lon"], where[origin]["lat"])
        end = (where[destination]["lon"], where[destination]["lat"])
        chosen, candidates = best_route(searoute, start, end, info["data_nm"],
                                        LADEN_CLOSED if "laden" in info["kind"] else ())
        shortest = min(c["nm"] for c in candidates)
        path = round_corners(simplify(unwrap(chosen["path"]), TOLERANCE_DEG))
        path = [[round(lon, 2), round(lat, 2)] for lon, lat in path]
        path = [p for i, p in enumerate(path) if i == 0 or p != path[i - 1]]
        routes[f"{origin}>{destination}"] = {"nm": round(chosen["nm"]), "passages": chosen["passages"], "path": path}
        report.append({"pair": f"{origin}>{destination}", "kind": info["kind"], "data_nm": info["data_nm"],
                       "route_nm": round(chosen["nm"]), "shortest_nm": round(shortest),
                       "great_circle_nm": round(great_circle_nm(start, end)),
                       "difference_pct": round(100 * (chosen["nm"] - info["data_nm"]) / info["data_nm"], 1),
                       "avoided": " ".join(chosen["restrictions"]), "passages": " ".join(chosen["passages"]),
                       "points": len(path)})
    return routes, report


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--csv", help="also write the per-pair distance comparison to this CSV file")
    args = parser.parse_args()
    from voyage.data import load_tables
    from voyage.map_view import locations
    routes, report = build(load_tables(), locations())
    OUTPUT.write_text(json.dumps({
        "about": ("Display-only sea-lane polylines [lon, lat] per origin>destination port pair, "
                  "chosen to match the data's route_distance_nm. Built by scripts/build_sea_routes.py "
                  "from searoute (Apache-2.0) and Eurostat MARNET (EUPL-1.2). Not for navigation."),
        "routes": routes}, separators=(",", ":")) + "\n", encoding="utf-8")
    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(report[0]))
            writer.writeheader()
            writer.writerows(report)
    for row in report:
        print(f'{row["pair"]:<12} {row["kind"]:<8} data {row["data_nm"]:>7.0f}  drawn {row.get("route_nm", 0):>6}  '
              f'{row.get("difference_pct", 0):>6}%  avoided [{row.get("avoided", "")}] via [{row.get("passages", "")}]')
    print(f"{len(routes)} routes, {OUTPUT.stat().st_size / 1024:.0f} KB -> {OUTPUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
