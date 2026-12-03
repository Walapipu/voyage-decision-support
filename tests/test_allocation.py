import unittest

from voyage.plan import (PlanControls, _best_assignment, _options, alternatives, build_plan, optimise, pin_assignment,
                         set_charter_policy, set_vessel_rule, swap_assignments, unassigned_cargo, what_if)


class AllocationTests(unittest.TestCase):
    def test_solver_covers_loss_making_commitment_before_maximising_contribution(self):
        values = {("MF-01", "CC-01"): -50, ("MF-01", "MC-01"): 100, ("MF-01", "MC-02"): 80,
                  ("MV-01", "CC-01"): -100, ("MV-01", "MC-01"): 90, ("MV-02", "MC-02"): -10}
        options = {pair: {"voyage_contribution_usd": value} for pair, value in values.items()}
        result = _best_assignment(options, ("MF-01",), ("MV-01", "MV-02"), ("CC-01",), None)
        self.assertEqual(result, ((1, 40.0), {"MF-01": "CC-01", "MV-01": "MC-01"}))

    def test_every_committed_cargo_is_covered_and_owned_ships_take_at_most_one_voyage(self):
        (covered, total), assignment = optimise(None)
        self.assertEqual(covered, 3)
        self.assertEqual(len(set(assignment.values())), len(assignment))
        plan = build_plan(None)
        self.assertAlmostEqual(plan["contribution"], total, places=2)
        self.assertEqual({c["vessel_id"] for c in plan["chartered"]}, {v for v in assignment if v.startswith("MV")})

    def test_plan_beats_or_equals_owned_fleet_only(self):
        options, owned, hired, committed = _options(None)
        no_market = frozenset(p for p in options if p[0] in hired or p[1].startswith("MC"))
        owned_only = optimise(None, exclude=no_market)
        self.assertGreaterEqual(optimise(None)[0][1], owned_only[0][1])

    def test_exhaustive_search_has_no_better_single_change(self):
        base = optimise(None)[0][1]
        options, owned, hired, committed = _options(None)
        for vessel, cargo in options:
            result = what_if(None, vessel, cargo)
            if result["feasible"] and result["covers_all"]:
                self.assertLessEqual(result["delta"], 1e-6, (vessel, cargo))

    def test_dropping_a_pairing_costs_what_the_replan_says(self):
        base = optimise(None)
        for w in alternatives(None)["worth"]:
            other = optimise(None, exclude=frozenset({(w["vessel_id"], w["cargo_id"])}))
            if w["given_up"] is not None:
                self.assertAlmostEqual(w["given_up"], base[0][1] - other[0][1], places=4)
                self.assertGreaterEqual(w["given_up"], -1e-6)

    def test_infeasible_what_if_names_the_failed_check(self):
        result = what_if(None, "MF-03", "MC-02")
        self.assertFalse(result["feasible"])
        self.assertIn("laycan", result["reasons"])

    def test_swaps_cover_every_pair_of_active_voyages(self):
        alts = alternatives(None)
        active = optimise(None)[1]
        self.assertEqual(len(alts["swaps"]), len(active) * (len(active) - 1) // 2)
        for swap in alts["swaps"]:
            self.assertIn("delta" if swap["feasible"] else "reasons", swap)

    def test_chartered_market_cargoes_are_enabled_by_default_and_can_be_restricted(self):
        score, baseline = optimise(None)
        self.assertTrue(any(v.startswith("MV") and c.startswith("MC") for v, c in baseline.items()))
        controls = set_charter_policy(None, PlanControls(), "committed")
        limited_score, limited = optimise(None, controls=controls)
        self.assertTrue(all(c.startswith("CC") for v, c in limited.items() if v.startswith("MV")))
        self.assertEqual(limited_score[0], score[0])
        self.assertGreater(score[1], limited_score[1])

    def test_rules_constrain_edits_and_pairing_explanations(self):
        vessel, cargo = next((v, c) for v, c in optimise(None)[1].items()
                             if v.startswith("MV") and c.startswith("MC"))
        pinned = pin_assignment(None, PlanControls(), vessel, cargo)
        with self.assertRaisesRegex(ValueError, "Charter policy"):
            set_charter_policy(None, pinned, "committed")
        with self.assertRaisesRegex(ValueError, "rule is committed only"):
            set_vessel_rule(None, pinned, vessel, "committed")
        with self.assertRaisesRegex(ValueError, "more than one vessel"):
            pin_assignment(None, pinned, "MF-01", cargo)
        committed = set_vessel_rule(None, pinned.without_pin(vessel), vessel, "committed")
        result = what_if(None, vessel, cargo, controls=committed)
        self.assertFalse(result["feasible"])
        self.assertIn("committed only", result["reasons"][0])
        evidence = unassigned_cargo(None, cargo, controls=committed)
        rejected = next(row for row in evidence["rejected"] if row["vessel_id"] == vessel)
        self.assertTrue(any("committed only" in reason for reason in rejected["failed_checks"]))
        self.assertTrue(next(row for row in alternatives(None, controls=pinned)["worth"]
                             if row["vessel_id"] == vessel)["locked"])

    def test_swap_keeps_both_edits_and_reoptimises_remaining_vessels(self):
        swap = next(s for s in alternatives(None)["swaps"] if s["feasible"])
        a, b = swap["pair"]
        ca, cb = swap["cargoes"]
        controls = pin_assignment(None, PlanControls(), a, ca)
        controls = swap_assignments(None, controls, a, b)
        self.assertEqual(dict(controls.pins), {a: cb, b: ca})
        plan = build_plan(controls=controls)
        self.assertEqual({v["vessel_id"]: v["cargo_id"] for v in plan["voyages"] if v["vessel_id"] in (a, b)},
                         {a: cb, b: ca})
        self.assertEqual(plan["uncovered"], [])
        self.assertAlmostEqual(plan["contribution"] - build_plan()["contribution"], swap["delta"])

    def test_swap_with_idle_vessel_fixes_previous_vessel_as_idle(self):
        options, _, _, _ = _options(None)
        _, active = optimise(None)
        old, new, cargo = next((vessel, candidate, cargo) for vessel, cargo in active.items()
                               for candidate, option in options if option == cargo and candidate not in active)
        controls = swap_assignments(None, PlanControls(), old, new)
        self.assertEqual(dict(controls.pins), {old: None, new: cargo})
        _, updated = optimise(None, controls=controls)
        self.assertNotIn(old, updated)
        self.assertEqual(updated[new], cargo)


class MarketToolTests(unittest.TestCase):
    def test_shippy_tools_accept_market_vessels_and_cargoes(self):
        from voyage.tools import execute_tool
        spot = execute_tool("compare_vessels", '{"cargo_id":"MC-05"}')
        self.assertNotIn("error", spot)
        self.assertEqual({r["vessel_id"] for r in spot["rows"]}, {"MF-01", "MF-02", "MF-03", "MF-04"})
        hired = execute_tool("compare_vessels", '{"cargo_id":"CC-02","lift_tonnes":164000,"include_market_vessels":true}')
        self.assertEqual(len(hired["rows"]), 15)
        one = execute_tool("calculate_voyage", '{"vessel_id":"MV-04","cargo_id":"CC-02","lift_tonnes":170200}')
        self.assertNotIn("error", one)

    def test_typed_market_ids_are_read(self):
        from voyage.commands import mentions
        found = mentions("compare mv-4 and MF02 on mc 5 at 160kt")
        self.assertEqual((found["vessels"], found["cargoes"], found["lift"]), (["MV-04", "MF-02"], ["MC-05"], 160000.0))


if __name__ == "__main__":
    unittest.main()
