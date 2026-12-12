import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from voyage import market
from voyage.data import reset
from voyage.dashboard_data import dashboard_case
from voyage.engine import calculate
from voyage.market import (FREIGHT, HIRE, clear_overrides, inputs_csv, market_rates, read_overrides,
                           save_overrides, validate_overrides)
from voyage.plan import build_plan
from voyage.report import analytics_report


class RateOverrideTests(unittest.TestCase):
    """Every test writes to a temporary file, never data/rate_overrides.json."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = Path(self.folder.name) / "rate_overrides.json"
        self.patcher = patch.object(market, "OVERRIDES_PATH", self.path)
        self.patcher.start()
        reset()
        self.hire = market_rates()["offers"]["MV-06"]["hire_usd_per_day"]
        self.freight = market_rates()["quotes"]["MC-01"]["rate_usd_per_tonne"]

    def tearDown(self):
        self.patcher.stop()
        reset()
        self.folder.cleanup()

    def test_defaults_are_marked_and_keep_their_value(self):
        offer = market_rates()["offers"]["MV-06"]
        self.assertEqual(offer["source"], "default")
        self.assertEqual(offer["default_hire_usd_per_day"], offer["hire_usd_per_day"])
        self.assertIn("5TC", offer["basis"])
        self.assertIn("C5 route target TCE", market_rates()["quotes"]["MC-01"]["basis"])

    def test_hire_override_changes_engine_and_plan(self):
        before_row = calculate("MV-06", "CC-01", 170000)
        before_plan = build_plan("2026-03")["contribution"]
        save_overrides(hire={"MV-06": {"value": self.hire + 5000, "note": "Broker, 3 Mar 2026"}})
        offer = market_rates()["offers"]["MV-06"]
        self.assertEqual((offer["source"], offer["hire_usd_per_day"]), ("override", self.hire + 5000))
        self.assertEqual(offer["default_hire_usd_per_day"], self.hire)
        self.assertEqual(offer["note"], "Broker, 3 Mar 2026")
        after_row = calculate("MV-06", "CC-01", 170000)
        self.assertAlmostEqual(float(after_row["hire_cost_usd"]) - float(before_row["hire_cost_usd"]),
                               5000 * float(after_row["voyage_days"]), places=2)
        self.assertLess(build_plan("2026-03")["contribution"], before_plan)

    def test_freight_override_changes_revenue(self):
        save_overrides(freight={"MC-01": self.freight + 1})
        row = calculate("MF-01", "MC-01", 160000)
        self.assertAlmostEqual(float(row["freight_revenue_usd"]), 160000 * (self.freight + 1), places=2)

    def test_reset_restores_defaults_and_removes_the_file(self):
        default_row = calculate("MV-06", "CC-01", 170000)
        save_overrides(hire={"MV-06": self.hire + 1000}, freight={"MC-01": self.freight + 1})
        self.assertTrue(self.path.exists())
        clear_overrides()
        self.assertFalse(self.path.exists())
        self.assertEqual(market_rates()["offers"]["MV-06"]["source"], "default")
        self.assertEqual(calculate("MV-06", "CC-01", 170000)["hire_cost_usd"], default_row["hire_cost_usd"])

    def test_invalid_values_and_unknown_ids_are_rejected(self):
        for bad in (-1, 0, float("inf"), "abc", True, 10_000_000):
            with self.assertRaises(ValueError):
                save_overrides(hire={"MV-06": bad})
        with self.assertRaises(ValueError):
            save_overrides(hire={"MF-01": 20000})      # managed vessel, not a market one
        with self.assertRaises(ValueError):
            save_overrides(freight={"MC-99": 10})
        self.assertFalse(self.path.exists())

    def test_default_and_blank_values_are_not_stored(self):
        stored = validate_overrides(hire={"MV-06": self.hire, "MV-01": None}, freight={"MC-01": ""})
        self.assertEqual(stored, {HIRE: {}, FREIGHT: {}})
        save_overrides(hire={"MV-06": self.hire})
        self.assertFalse(self.path.exists())

    def test_malformed_file_entries_are_ignored(self):
        self.path.write_text(json.dumps({HIRE: {"MV-06": {"value": -5}, "MV-01": {"value": 21000},
                                                "MV-99": {"value": 21000}}, FREIGHT: "junk"}), encoding="utf-8")
        reset()
        self.assertEqual(set(read_overrides()[HIRE]), {"MV-01", "MV-99"})
        self.assertEqual(market_rates()["offers"]["MV-01"]["hire_usd_per_day"], 21000)
        self.assertEqual(market_rates()["offers"]["MV-06"]["source"], "default")
        self.path.write_text("{not json", encoding="utf-8")
        reset()
        self.assertEqual(market_rates()["offers"]["MV-01"]["source"], "default")

    def test_inputs_csv_lists_every_rate_with_its_status(self):
        save_overrides(freight={"MC-01": {"value": self.freight + 1, "note": "Trader quote"}})
        rows = list(csv.DictReader(io.StringIO(inputs_csv().decode("utf-8"))))
        self.assertEqual(len(rows), 19)
        mc01 = next(r for r in rows if r["ID"] == "MC-01")
        self.assertEqual((mc01["Status"], mc01["Quote date / source"]), ("Override", "Trader quote"))
        self.assertEqual(next(r for r in rows if r["ID"] == "MV-06")["Status"], "Default")

    def test_report_lists_inputs_and_trader_notes(self):
        case = dashboard_case("CC-01", 170000, "2026-03", "MV-06")
        report = analytics_report(case)
        self.assertIn("<h2>Inputs</h2>", report)
        self.assertIn("All values are defaults.", report)
        self.assertNotIn(">Override<", report)
        self.assertNotIn("Trader notes", report)
        save_overrides(hire={"MV-06": {"value": self.hire + 5000, "note": "Broker, 3 Mar 2026"}})
        notes = {"MV-06": {"cargo": "CC-01", "original_cargo": "CC-01", "text": "Owner confirmed <ETA>",
                           "saved_at": "2026-03-03T10:00:00"}, "MF-01": "malformed"}
        report = analytics_report(dashboard_case("CC-01", 170000, "2026-03", "MV-06"), notes)
        self.assertIn(">Override<", report)
        self.assertIn(">Default<", report)
        self.assertIn("Broker, 3 Mar 2026", report)
        self.assertIn("1 of 19 values are overridden.", report)
        self.assertIn("Trader notes", report)
        self.assertIn("Owner confirmed &lt;ETA&gt;", report)
        self.assertIn("Modelling policy", report)


if __name__ == "__main__":
    unittest.main()
