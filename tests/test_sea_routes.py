import json
import math
import unittest
from pathlib import Path

from voyage import sea_routes
from voyage.data import load_tables
from voyage.map_view import locations, route_leg

ROOT = Path(__file__).resolve().parents[1]
CANALS = [(32, 27.5, 34.6, 31.6), (-80.6, 8.4, -78.9, 9.6)]  # lon/lat boxes: Suez with its gulf, Panama


def _land_polygons():
    shapes = json.loads((ROOT / "static/map_boundaries.geojson").read_text(encoding="utf-8"))
    for feature in shapes["features"]:
        geometry = feature["geometry"]
        polygons = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
        for polygon in polygons:
            ring = polygon[0]
            xs, ys = [p[0] for p in ring], [p[1] for p in ring]
            yield (min(xs), min(ys), max(xs), max(ys)), ring


def _inside(lon, lat, ring):
    hit = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        if (y1 > lat) != (y2 > lat) and lon < x1 + (lat - y1) * (x2 - x1) / (y2 - y1):
            hit = not hit
    return hit


def _densify(path, step=.5):
    for (x1, y1), (x2, y2) in zip(path, path[1:]):
        count = max(1, math.ceil(math.hypot(x2 - x1, y2 - y1) / step))
        for i in range(count):
            yield x1 + (x2 - x1) * i / count, y1 + (y2 - y1) * i / count


class SeaRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tables = load_tables()
        cls.where = locations()
        cls.pairs = ({(r["origin_port"], r["destination_port"]) for r in cls.tables["ballast_distances"]} |
                     {(r["origin_port"], r["destination_port"]) for r in cls.tables["laden_routes"]})

    def test_every_ballast_and_laden_pair_has_a_lane_between_its_ports(self):
        for origin, destination in sorted(self.pairs):
            with self.subTest(pair=f"{origin}>{destination}"):
                path = sea_routes.sea_path(origin, destination)
                self.assertIsNotNone(path)
                start, end = self.where[origin], self.where[destination]
                self.assertAlmostEqual(path[0][0], start["lon"], delta=.01)
                self.assertAlmostEqual(path[0][1], start["lat"], delta=.01)
                # The end may sit a whole turn of longitude away after a Pacific crossing.
                self.assertAlmostEqual((path[-1][0] - end["lon"] + 180) % 360 - 180, 0, delta=.01)
                self.assertAlmostEqual(path[-1][1], end["lat"], delta=.01)
                self.assertTrue(all(abs(b[0] - a[0]) < 180 for a, b in zip(path, path[1:])),
                                "longitudes must be continuous across the antimeridian")

    def test_lanes_stay_off_land(self):
        land = list(_land_polygons())
        for origin, destination in sorted(self.pairs):
            path = sea_routes.sea_path(origin, destination)
            samples = list(_densify(path))
            # Ports sit on the coast, so the approach at each end is ignored, and so are the Suez and
            # Panama canals, which cross land by design. The 1:110m outline also closes some narrow
            # straits (Dover, Gibraltar, Tsugaru, off Dakar), hence a few samples of slack: drawing
            # across a continent would put hundreds of half-degree samples on land.
            body = [(lon, lat) for lon, lat in samples
                    if math.dist((lon, lat), path[0]) > 2 and math.dist((lon, lat), path[-1]) > 2]
            wrapped = [((lon + 180) % 360 - 180, lat) for lon, lat in body]
            wrapped = [(lon, lat) for lon, lat in wrapped
                       if not any(x1 <= lon <= x2 and y1 <= lat <= y2 for x1, y1, x2, y2 in CANALS)]
            on_land = sum(any(box[0] <= lon <= box[2] and box[1] <= lat <= box[3] and _inside(lon, lat, ring)
                              for box, ring in land) for lon, lat in wrapped)
            with self.subTest(pair=f"{origin}>{destination}"):
                self.assertLessEqual(on_land, 6)

    def test_reverse_pair_reuses_the_lane_backwards(self):
        forward = sea_routes.sea_path("CAVAN", "CNFAN")
        self.assertIsNone(sea_routes._routes().get("CNFAN>CAVAN"))
        backward = sea_routes.sea_path("CNFAN", "CAVAN")
        self.assertEqual(len(backward), len(forward))
        self.assertAlmostEqual(backward[0][0], self.where["CNFAN"]["lon"], delta=.01)
        self.assertAlmostEqual(backward[-1][1], forward[0][1])

    def test_route_leg_falls_back_to_the_arc_without_a_lane(self):
        leg = route_leg("CNQDG", "CNLYG", "ballast", self.where)
        self.assertNotIn("path", leg)
        self.assertEqual(leg["from"], [self.where["CNQDG"]["lon"], self.where["CNQDG"]["lat"]])
        self.assertIn("path", route_leg("BRIGI", "CNQDG", "laden", self.where))

    def test_ballast_legs_stay_arcs_because_the_pack_prices_them_as_great_circles(self):
        self.assertTrue(sea_routes.sea_path("CNRIZ", "CAVAN"))
        for kind in ("ballast", "ballast-dim", "other", "late"):
            self.assertNotIn("path", route_leg("CNRIZ", "CAVAN", kind, self.where))
        self.assertIn("path", route_leg("BRIGI", "CNQDG", "laden-dim", self.where))

    def test_brazil_to_china_is_drawn_round_the_cape_not_across_africa(self):
        path = sea_routes.sea_path("BRIGI", "CNQDG")
        self.assertLess(min(lat for _, lat in path), -33)  # south of the Cape of Good Hope


if __name__ == "__main__":
    unittest.main()
