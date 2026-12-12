import csv
import io
import unittest

from voyage.plan import DEFAULT_CONTROLS, build_plan, swap_assignments
from voyage.plan_report import plan_csv, plan_report


class PlanExportTests(unittest.TestCase):
    def test_recommended_plan_export_matches_the_overview(self):
        plan = build_plan(None)
        html = plan_report(plan, avg_tce=plan["avg_tce"], avg_basis="Simple mean").decode("utf-8")
        self.assertIn("<h1>Recommended plan</h1>", html)
        self.assertIn(f'USD {plan["contribution"]:,.0f} over {len(plan["voyages"])} voyages', html)
        self.assertIn("Same assignments as the unedited recommendation", html)
        self.assertIn("Each cargo&#x27;s laycan month", html)
        rows = list(csv.DictReader(io.StringIO(plan_csv(plan).decode("utf-8-sig"))))
        self.assertEqual([(r["Vessel"], r["Cargo"]) for r in rows],
                         [(v["vessel_id"], v["cargo_id"]) for v in plan["voyages"]])
        self.assertAlmostEqual(sum(float(r["Contribution after hire (USD)"]) for r in rows), plan["contribution"], places=0)

    def test_an_edited_plan_records_the_swap_and_its_cost(self):
        base = build_plan(None)
        controls = swap_assignments(None, DEFAULT_CONTROLS, "MF-02", "MV-04")
        plan = build_plan(None, controls=controls)
        html = plan_report(plan, avg_tce=plan["fleet_tce"], avg_basis="Days-weighted").decode("utf-8")
        self.assertIn("<h1>Alternative plan</h1>", html)
        self.assertIn("<b>MF-02</b>: CC-02 → MC-07", html)
        self.assertIn("<b>MV-04</b>: MC-07 → CC-02", html)
        self.assertIn(f'−USD {base["contribution"] - plan["contribution"]:,.0f}', html)
        self.assertIn("Pinned assignments: MF-02 to MC-07, MV-04 to CC-02", html)
        self.assertIn("Avg TCE (days-weighted)", html)
        self.assertIn("Σ cashflow before hire ÷ Σ voyage days", html)
        rows = list(csv.DictReader(io.StringIO(plan_csv(plan).decode("utf-8-sig"))))
        self.assertTrue(all(r["Plan"] == "Alternative plan" for r in rows))
        self.assertIn(("MF-02", "MC-07"), {(r["Vessel"], r["Cargo"]) for r in rows})

    def test_a_pricing_month_is_recorded(self):
        plan = build_plan("2026-04")
        self.assertIn("Apr 2026 forward curve", plan_report(plan, avg_tce=plan["avg_tce"], avg_basis="Simple mean").decode("utf-8"))
        self.assertTrue(plan_csv(plan).decode("utf-8-sig").splitlines()[1].split(",")[1] == "Apr 2026 forward curve")


if __name__ == "__main__":
    unittest.main()
