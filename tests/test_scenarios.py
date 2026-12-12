"""Scenario conditions on the plan card: per-vessel stress cases in the fleet planner."""
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from voyage.engine import VoyageScenario
from voyage.market import all_vessels
from voyage.plan import FleetScenario, _options, build_plan, round2_scenarios
from voyage.plan_insight import assistant_context
from voyage.scenarios import (Condition, compare, context_line, fleet_scenario, make_condition, remove, summary,
                              to_whole_fleet, upsert)

APP = str(Path(__file__).resolve().parents[1] / "app.py")


def assignment(plan):
    return {v["vessel_id"]: v["cargo_id"] for v in plan["voyages"]}


class FleetScenarioTests(unittest.TestCase):
    def test_vessel_delay_changes_only_that_vessels_voyages(self):
        base = _options(None)[0]
        stressed = _options(None, FleetScenario(by_vessel=(("MF-04", VoyageScenario(idle_delay_days=2)),)))[0]
        for (vessel, cargo), row in base.items():
            if vessel == "MF-04":
                self.assertLess(stressed[vessel, cargo]["voyage_contribution_usd"], row["voyage_contribution_usd"])
            elif (vessel, cargo) in stressed:
                self.assertEqual(stressed[vessel, cargo]["voyage_contribution_usd"], row["voyage_contribution_usd"])
        result = compare(None, (make_condition("MF-04", idle_delay_days=2),))
        self.assertEqual([r["vessel_id"] for r in result["rows"]], ["MF-04"])
        self.assertLess(result["change"], 0)

    def test_late_arrival_moves_the_cargo_and_names_the_failed_check(self):
        """Round 2, answer 5: a delay before arrival needs a fresh laycan check."""
        result = compare(None, (make_condition("MF-04", ballast_delay_days=7),))
        rows = {r["vessel_id"]: r for r in result["rows"]}
        self.assertEqual(rows["MF-04"]["failed_checks"], ["laycan"])
        self.assertIsNone(rows["MF-04"]["after"])
        self.assertIn("CC-01", [m["to"] for m in result["moves"]])
        self.assertTrue({m["vessel_id"] for m in result["moves"]} <= set(rows))
        self.assertEqual(result["covered"], 3)

    def test_whole_fleet_condition_equals_plain_scenario(self):
        condition = make_condition(None, fuel_pct=10, idle_delay_days=1)
        plain = VoyageScenario(bunker_increase="0.1", idle_delay_days=1)
        self.assertEqual(fleet_scenario((condition,)), plain)
        expected = build_plan(None, plain)
        wrapped = build_plan(None, FleetScenario(default=plain))
        self.assertEqual(assignment(wrapped), assignment(expected))
        self.assertAlmostEqual(wrapped["contribution"], expected["contribution"], places=6)

    def test_reproduces_round2_combined_row(self):
        """Round 2, answer 5: fuel +10% and one extra day at the load port."""
        label, _, scenario = round2_scenarios()[-1]
        self.assertEqual(label, "Fuel +10% and loading delay +1 day")
        base, stressed = build_plan(None), build_plan(None, scenario)
        result = compare(None, (make_condition(None, fuel_pct=10, idle_delay_days=1),))
        self.assertAlmostEqual(result["contribution"], stressed["contribution"], places=6)
        self.assertAlmostEqual(result["change"], stressed["contribution"] - base["contribution"], places=6)
        self.assertEqual(result["covered"], 3)

    def test_delay_before_arrival_is_ballast_miles_at_ballast_speed(self):
        scenario = fleet_scenario((make_condition("MF-04", ballast_delay_days=2),))
        knots = Decimal(all_vessels()["MF-04"]["economical_ballast_speed_knots"])
        self.assertEqual(scenario.for_vessel("MF-04").additional_ballast_nm, 2 * knots * 24)
        self.assertIsNone(scenario.for_vessel("MF-01"))
        fleet = fleet_scenario((make_condition(None, ballast_delay_days=1),))
        self.assertEqual({v for v, _ in fleet.by_vessel}, set(all_vessels()))

    def test_vessel_condition_overrides_fleet_fields_it_sets(self):
        scenario = fleet_scenario((make_condition(None, fuel_pct=10, port_pct=5),
                                   make_condition("MF-02", fuel_pct=-5, discharge_delay_days=2)))
        own = scenario.for_vessel("MF-02")
        self.assertEqual((own.bunker_increase, own.port_cost_increase, own.discharge_delay_days),
                         (Decimal("-0.05"), Decimal("0.05"), Decimal(2)))
        self.assertEqual(scenario.for_vessel("MF-01"), VoyageScenario(bunker_increase="0.1", port_cost_increase="0.05"))


class ConditionTests(unittest.TestCase):
    def test_validation(self):
        with self.assertRaises(ValueError):
            make_condition(None)
        with self.assertRaises(ValueError):
            make_condition("XX-99", fuel_pct=10)
        with self.assertRaises(ValueError):
            make_condition(None, fuel_pct=-100)
        with self.assertRaises(ValueError):
            make_condition(None, idle_delay_days=31)
        with self.assertRaises(ValueError):
            make_condition(None, idle_delay_days=-1)

    def test_summary_states_when_each_delay_happens(self):
        self.assertEqual(summary(make_condition(None, fuel_pct=10, idle_delay_days=2)),
                         "Fuel +10%, 2 days waiting at the load port")
        self.assertEqual(summary(make_condition("MF-04", ballast_delay_days=1, discharge_delay_days=0.5)),
                         "1 day before arrival at the load port, 0.5 days waiting at discharge")

    def test_add_edit_remove_and_apply_to_fleet(self):
        a = make_condition("MF-04", ballast_delay_days=2)
        conditions = upsert((), a)
        with self.assertRaises(ValueError):
            upsert(conditions, make_condition("MF-04", fuel_pct=5))
        edited = upsert(conditions, make_condition("MF-04", ballast_delay_days=3), "MF-04")
        self.assertEqual(edited[0].ballast_delay_days, 3)
        moved = upsert(edited, make_condition("MF-01", ballast_delay_days=3), "MF-04")
        self.assertEqual([c.target for c in moved], ["MF-01"])
        both = to_whole_fleet(edited, "MF-04")
        self.assertEqual([c.target for c in both], [None, "MF-04"])
        self.assertEqual(both[0].values(), both[1].values())
        self.assertEqual(remove(both, None), edited)

    def test_pins_that_fail_under_a_condition_are_reported(self):
        from voyage.plan import DEFAULT_CONTROLS, pin_assignment
        controls = pin_assignment(None, DEFAULT_CONTROLS, "MF-04", "CC-01")
        result = compare(None, (make_condition("MF-04", ballast_delay_days=30),), controls)
        self.assertTrue(result["error"])
        self.assertEqual(result["pins"][0]["vessel_id"], "MF-04")
        self.assertIn("laycan", result["pins"][0]["failed_checks"])

    def test_assistant_context_lists_conditions_and_result(self):
        conditions = (make_condition("MF-04", idle_delay_days=2),)
        text = assistant_context(build_plan(None), conditions)
        self.assertIn("MF-04: 2 days waiting at the load port", text)
        self.assertIn("Re-planned fleet contribution", text)
        self.assertEqual(context_line(None, ()), "")
        self.assertIsInstance(conditions[0], Condition)


class ScenariosViewTests(unittest.TestCase):
    ROWS = [{"scenario": "Base case", "kind": "base", "when": "No change", "contribution": 5.0e6, "change": 0.0,
             "change_pct": 0.0, "allocation_changed": False, "moves": [], "uncovered": []}]

    def test_view_lists_conditions_and_the_round2_table(self):
        with patch("voyage.scenario_view.scenario_table", return_value=self.ROWS):
            app = AppTest.from_file(APP, default_timeout=60).run()
            app.segmented_control(key="plan_view").set_value("Scenarios").run()
            self.assertFalse(app.exception)
            body = "".join(h.proto.body for h in app.get("html"))
            self.assertIn("No conditions yet", body)
            self.assertIn("Cargill Round 2 stress tests", body)
            self.assertIn("Base case", body)
            app.session_state["scenario_conditions"] = (make_condition("MF-04", idle_delay_days=2),)
            app.run()
            self.assertFalse(app.exception)
            body = "".join(h.proto.body for h in app.get("html"))
            self.assertIn("2 days waiting at the load port", body)
            self.assertIn("Affected vessels", body)
            app.button(key="scn_act_remove_0").click().run()
            self.assertEqual(tuple(app.session_state["scenario_conditions"]), ())
            app.button(key="scn_add").click().run()
            self.assertFalse(app.exception)
            self.assertIn("Applies to", [s.label for s in app.selectbox])


if __name__ == "__main__":
    unittest.main()
