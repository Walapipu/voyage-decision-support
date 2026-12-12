"""Checks against Cargill's Clarifications - Round 2 (2 December 2026)."""
import unittest
from decimal import Decimal

from voyage.decision import compare_vessels, present, ranking_evidence, switch_point
from voyage.engine import VoyageScenario, calculate
from voyage.market import market_rates
from voyage.plan import (DEFAULT_CONTROLS, assignment_gap, build_plan, pin_assignment, plan_gap_breakdown,
                         plan_switch_point, round2_scenarios, runner_up_plan, scenario_table, set_charter_policy)
from voyage.policy import load_policy

VESSELS = [f"MF-{i:02d}" for i in range(1, 5)] + [f"MV-{i:02d}" for i in range(1, 12)]


class CargillFiguresTests(unittest.TestCase):
    def test_second_validation_case(self):
        """Answer 7: MF-02 on CC-02 at 164,000 t, economical speed, base prices, no delay."""
        r = present(calculate("MF-02", "CC-02", 164000))
        self.assertTrue(r["feasible"])
        self.assertEqual((r["ballast_distance_nm"], r["laden_distance_nm"]), (2525, 3525))
        self.assertAlmostEqual(r["voyage_days"], 29.1246, places=4)
        self.assertAlmostEqual(r["bunker_cost_usd"], 453201.46, places=2)
        self.assertAlmostEqual(r["tce_usd_per_day"], 21612.05, places=2)
        self.assertAlmostEqual(r["voyage_contribution_usd"], 186748.50, places=2)

    def test_mc06_rejected_by_mangalore_draft(self):
        """Answer 7: zero feasible vessels at MC-06's minimum lift, limited by the discharge port."""
        for vessel in VESSELS:
            r = present(calculate(vessel, "MC-06", 154800))
            self.assertFalse(r["feasible"], vessel)
            self.assertIn("port_draft", r["failed_checks"])
            discharge = next(c for c in r["port_draft_checks"] if c["port_role"] == "discharge")
            self.assertFalse(discharge["passes"])
            self.assertAlmostEqual(discharge["limit_m"] - discharge["required_margin_m"], 16.20, places=2)

    def test_market_hire_is_a_common_march_5tc(self):
        """Answer 9: common March hire; fuel efficiency is counted once, in bunker cost."""
        offers = market_rates()["offers"]
        self.assertEqual({o["hire_usd_per_day"] for o in offers.values()}, {18900})

    def test_fuel_price_switches_mf01_to_mv06_on_mc02(self):
        """Answer 6: MF-01 leads on MC-02 at the base price; MV-06 overtakes when fuel rises a few
        percent (Cargill: about 3.9%) and is ahead by about $20k at +10%. Both stay feasible."""
        switch = switch_point("MC-02", "MF-01", "MV-06", "bunker_increase")
        self.assertIsNotNone(switch)
        self.assertGreater(switch["switch_at"], 0.02)
        self.assertLess(switch["switch_at"], 0.05)
        policy, plus10 = load_policy(), VoyageScenario(bunker_increase="0.10")
        rows = {v: present(calculate(v, "MC-02", switch["lifts"][v], None, policy, scenario=plus10)) for v in ("MF-01", "MV-06")}
        self.assertTrue(all(r["feasible"] for r in rows.values()))
        lead = rows["MV-06"]["voyage_contribution_usd"] - rows["MF-01"]["voyage_contribution_usd"]
        self.assertGreater(lead, 15000)
        self.assertLess(lead, 30000)

    def test_market_vessels_can_be_ranked_for_a_market_cargo(self):
        rows = compare_vessels("MC-02", include_market=True)["rows"]
        self.assertIn("MV-06", {r["vessel_id"] for r in rows})
        managed_only = compare_vessels("MC-02")["rows"]
        self.assertFalse(any(r["vessel_id"].startswith("MV") for r in managed_only))


class ScenarioEngineTests(unittest.TestCase):
    def test_discharge_delay_adds_time_fuel_hire_and_weight(self):
        """Answer 5: waiting after arrival adds time, fuel and hire; recheck fuel and draft."""
        base = present(calculate("MF-02", "CC-02", 164000))
        late = present(calculate("MF-02", "CC-02", 164000, scenario=VoyageScenario(discharge_delay_days=2)))
        self.assertAlmostEqual(late["voyage_days"] - base["voyage_days"], 2, places=9)
        self.assertGreater(late["bunker_cost_usd"], base["bunker_cost_usd"])
        self.assertGreater(late["hire_cost_usd"], base["hire_cost_usd"])
        self.assertGreater(late["departure_deadweight_tonnes"], base["departure_deadweight_tonnes"])
        self.assertGreater(late["estimated_sailing_draft_m"], base["estimated_sailing_draft_m"])
        self.assertEqual(late["laycan_slack_days"], base["laycan_slack_days"])

    def test_fuel_price_may_fall(self):
        base = present(calculate("MF-02", "CC-02", 164000))
        down = present(calculate("MF-02", "CC-02", 164000, scenario=VoyageScenario(bunker_increase="-0.2")))
        self.assertAlmostEqual(down["bunker_cost_usd"], 0.8 * base["bunker_cost_usd"], places=4)
        for bad in ("-1", "-1.5", "nan"):
            with self.assertRaises(ValueError):
                VoyageScenario(bunker_increase=bad)
        with self.assertRaises(ValueError):
            VoyageScenario(discharge_delay_days=-1)

    def test_near_tie_flag_uses_the_configured_one_percent(self):
        def row(vessel, contribution):
            return {"vessel_id": vessel, "voyage_contribution_usd": contribution, "tce_usd_per_day": 20000,
                    "laycan_slack_days": 3, "voyage_days": 30, "required_summer_draft_margin_m": 0.3,
                    "limiting_draft_margin_m": 1.0, "stress_feasible": True, "stress_contribution_usd": contribution,
                    "selected_lift_tonnes": 170000, "speed": "economical"}
        close = ranking_evidence([row("MF-01", 100000), row("MF-04", 99500)], "contribution", {})
        clear = ranking_evidence([row("MF-01", 100000), row("MF-04", 95000)], "contribution", {})
        self.assertTrue(close["near_tie"])
        self.assertIn("near tie", close["status_display"])
        self.assertFalse(clear["near_tie"])
        self.assertAlmostEqual(clear["contribution_gap_pct"], 5.0)
        self.assertEqual(load_policy().near_tie_pct, "1.0")

    def test_runner_up_gap_splits_into_freight_hire_fuel_and_ports(self):
        """Answer 1: explain the dollar gap using freight, hire, fuel cost and ballast distance."""
        ranking = compare_vessels("CC-02", include_market=True)["ranking"]
        gap = ranking["gap_breakdown"]
        self.assertIsNotNone(gap)
        self.assertAlmostEqual(sum(gap["parts"].values()), gap["total_usd"], places=4)
        self.assertEqual(set(gap["parts"]), {"freight_net_usd", "hire_cost_usd", "bunker_cost_usd", "port_cost_usd"})
        self.assertIn("ballast_nm", gap)


class ReviewFindingsTests(unittest.TestCase):
    """Findings from Ian's review of the crossover, breakdown and stressed-lift logic (4 Dec 2026)."""

    def test_switch_point_reloads_instead_of_dropping_a_ship(self):
        """A discharge delay adds fuel carried at departure, so a ship at its base-case limit no longer
        fits; it should carry a little less, not drop out. MF-03 stays ahead of MF-02 on CC-01 through
        30 days of discharge delay (it was wrongly reported as infeasible on draft at 4.54 days)."""
        self.assertIsNone(switch_point("CC-01", "MF-03", "MF-02", "discharge_delay_days"))
        policy, late = load_policy(), VoyageScenario(discharge_delay_days=5)
        too_full = present(calculate("MF-03", "CC-01", 171400, None, policy, scenario=late))
        self.assertIn("draft", too_full["failed_checks"])
        ranked = compare_vessels("CC-01", objective="stress_contribution", stress=late, vessel_ids={"MF-03"})["rows"][0]
        self.assertTrue(ranked["ranking_eligible"])
        self.assertLess(ranked["selected_lift_tonnes"], 171400)

    def test_switch_point_reports_a_lost_laycan_before_any_economic_crossover(self):
        """CC-01: MF-03 leads MF-02, but a delay before arrival makes MF-03 miss the laycan at about
        2.62 days, before any economic crossover. The switch is reported there, with its cause."""
        s = switch_point("CC-01", "MF-03", "MF-02", "ballast_delay_days")
        self.assertEqual(s["cause"], "leader infeasible")
        self.assertEqual(s["failed_checks"], {"MF-03": ["laycan"]})
        self.assertEqual(s["new_choice"], "MF-02")
        self.assertAlmostEqual(s["switch_at"], 2.62, places=2)
        economic = switch_point("MC-02", "MF-01", "MV-06", "bunker_increase")
        self.assertEqual((economic["cause"], economic["failed_checks"]), ("economics", {}))

    def test_gap_breakdown_explains_the_displayed_difference(self):
        for objective, basis in (("contribution", "base case"), ("stress_contribution", "stress case")):
            ranking = compare_vessels("MC-02", include_market=True, objective=objective)["ranking"]
            gap = ranking["gap_breakdown"]
            self.assertEqual(gap["basis"], basis)
            self.assertAlmostEqual(gap["total_usd"], ranking["difference"], places=4)
            self.assertAlmostEqual(sum(gap["parts"].values()), ranking["difference"], places=4)
        # A contribution breakdown cannot explain a TCE gap, so none is given for that objective.
        self.assertIsNone(compare_vessels("MC-02", include_market=True, objective="tce")["ranking"]["gap_breakdown"])

    def test_stressed_ranking_searches_the_stressed_lift_limit(self):
        stress = VoyageScenario(discharge_delay_days=3)
        row = compare_vessels("MC-02", vessel_ids=["MF-04"], objective="stress_contribution", stress=stress)["rows"][0]
        self.assertEqual(row["selected_lift_tonnes"], 169100)
        self.assertTrue(row["stress_feasible"])
        over = present(calculate("MF-04", "MC-02", 169200, scenario=stress))
        self.assertFalse(over["deadweight_pass"] and over["draft_pass"] and over["port_draft_pass"])


class NearTieTests(unittest.TestCase):
    def test_stressed_ranking_measures_the_gap_on_stressed_contribution(self):
        ranking = compare_vessels("CC-01", objective="stress_contribution")["ranking"]
        rows = {r["vessel_id"]: r for r in compare_vessels("CC-01", objective="stress_contribution")["rows"]}
        winner, runner = rows[ranking["winner"]], rows[ranking["runner_up"]]
        expected = 100 * (winner["stress_contribution_usd"] - runner["stress_contribution_usd"]) / abs(winner["stress_contribution_usd"])
        self.assertAlmostEqual(ranking["contribution_gap_pct"], expected, places=9)
        self.assertGreaterEqual(ranking["contribution_gap_pct"], 0)


class FleetScenarioTests(unittest.TestCase):
    def test_base_plan_is_unchanged_by_the_scenario_argument(self):
        self.assertEqual(build_plan()["contribution"], build_plan(None, None)["contribution"])
        # Default charter policy: market vessels may take either cargo type (answers 2, 6 and 11).
        self.assertEqual(len(build_plan()["voyages"]), 9)
        self.assertEqual(build_plan()["uncovered"], [])

    def test_committed_only_charter_policy_gives_the_seven_voyage_plan(self):
        controls = set_charter_policy(None, DEFAULT_CONTROLS, "committed")
        plan = build_plan(controls=controls)
        self.assertEqual(len(plan["voyages"]), 7)
        self.assertEqual(plan["uncovered"], [])
        self.assertFalse([v for v in plan["voyages"] if not v["owned"] and v["market_cargo"]])

    def test_scenarios_keep_the_charter_policy_and_pins(self):
        scenario = VoyageScenario(bunker_increase="0.10", idle_delay_days=1)
        committed = set_charter_policy(None, DEFAULT_CONTROLS, "committed")
        dear = build_plan(None, scenario, controls=committed)
        self.assertFalse([v for v in dear["voyages"] if not v["owned"] and v["market_cargo"]])
        base = build_plan()
        vessel, cargo = next((v["vessel_id"], v["cargo_id"]) for v in base["voyages"] if v["owned"])
        pinned = pin_assignment(None, DEFAULT_CONTROLS, vessel, cargo)
        stressed = build_plan(None, scenario, controls=pinned)
        self.assertIn((vessel, cargo), {(v["vessel_id"], v["cargo_id"]) for v in stressed["voyages"]})

    def test_fleet_plan_re_optimises_under_a_scenario(self):
        base, dear = build_plan(), build_plan(None, VoyageScenario(bunker_increase="0.20"))
        self.assertLess(dear["contribution"], base["contribution"])
        self.assertEqual(dear["scenario"].bunker_increase, Decimal("0.20"))

    def test_round2_scenario_set(self):
        labels = [label for label, _, _ in round2_scenarios()]
        self.assertEqual(len(labels), 20)  # base, 8 fuel steps, 5 loading, 5 discharge, 1 combined
        self.assertIn("Fuel price -20%", labels)
        self.assertIn("Discharge delay +5 days", labels)
        self.assertIn("Fuel +10% and loading delay +1 day", labels)
        rows = scenario_table()
        self.assertEqual(rows[0]["change"], 0)
        self.assertFalse(rows[0]["allocation_changed"])
        for r in rows:
            if r["kind"] == "fuel price":
                self.assertEqual(r["committed_covered"], 3)

    def test_runner_up_plan_and_switch_point(self):
        runner = runner_up_plan()
        self.assertGreater(runner["gap_usd"], 0)
        self.assertTrue(runner["moves"])
        switch = plan_switch_point("bunker_increase")
        self.assertIsNotNone(switch)
        self.assertEqual(switch["cause"], "economics")
        # Within 0.01 points of the true threshold: the 9-voyage plan first changes at about +23.11% fuel.
        self.assertAlmostEqual(switch["switch_at"], 0.2311, delta=0.0002)

    def _check_gap(self, gap, controls):
        runner = runner_up_plan(controls=controls)
        self.assertEqual(gap["assignment"], runner["assignment"])
        self.assertAlmostEqual(gap["gap_usd"], runner["gap_usd"], places=6)
        self.assertAlmostEqual(gap["total_usd"], gap["gap_usd"], places=4)
        # Answer 1: freight after commission, hire, fuel and port costs add up to the dollar gap.
        self.assertEqual(set(gap["parts"]), {"freight_net_usd", "hire_cost_usd", "bunker_cost_usd", "port_cost_usd"})
        self.assertAlmostEqual(sum(gap["parts"].values()), gap["gap_usd"], places=4)
        self.assertAlmostEqual(gap["gap_pct"], 100 * gap["gap_usd"] / gap["base_contribution"], places=9)
        plan = build_plan(controls=controls)
        self.assertEqual(gap["base_assignment"], {v["vessel_id"]: v["cargo_id"] for v in plan["voyages"]})
        self.assertAlmostEqual(gap["base_contribution"], plan["contribution"], places=4)
        self.assertAlmostEqual(gap["winner"]["ballast_nm"] - gap["runner"]["ballast_nm"], gap["ballast_nm"])
        self.assertAlmostEqual(gap["winner"]["voyage_days"] - gap["runner"]["voyage_days"], gap["voyage_days"])
        self.assertTrue(gap["moves"])

    def test_plan_gap_breakdown_parts_sum_to_the_gap(self):
        self._check_gap(plan_gap_breakdown(), DEFAULT_CONTROLS)

    def test_plan_gap_breakdown_respects_a_committed_only_charter_policy(self):
        committed = set_charter_policy(None, DEFAULT_CONTROLS, "committed")
        gap = plan_gap_breakdown(controls=committed)
        self._check_gap(gap, committed)
        self.assertNotEqual(gap["base_assignment"], plan_gap_breakdown()["base_assignment"])
        markets = {c for c in gap["assignment"].values() if c.startswith("MC")}
        chartered = {v: c for v, c in {**gap["assignment"], **gap["base_assignment"]}.items() if v.startswith("MV")}
        self.assertFalse(set(chartered.values()) & markets)

    def test_assignment_gap_is_antisymmetric_and_zero_against_itself(self):
        gap = plan_gap_breakdown()
        base, other = gap["base_assignment"], gap["assignment"]
        self.assertTrue(all(abs(v) < 1e-9 for v in assignment_gap(None, base, base)["parts"].values()))
        back = assignment_gap(None, other, base)
        for key, value in gap["parts"].items():
            self.assertAlmostEqual(back["parts"][key], -value, places=6)

    def test_no_runner_up_when_every_vessel_is_pinned(self):
        base = {v["vessel_id"]: v["cargo_id"] for v in build_plan()["voyages"]}
        controls = DEFAULT_CONTROLS
        for vessel in VESSELS:  # every vessel pinned to its planned cargo, or idle
            controls = pin_assignment(None, controls, vessel, base.get(vessel))
        self.assertIsNone(plan_gap_breakdown(controls=controls))


if __name__ == "__main__":
    unittest.main()
