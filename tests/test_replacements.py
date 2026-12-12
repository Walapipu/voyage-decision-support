"""Replacing a cargo's vessel when a straight swap fails: the rest of the plan is re-planned."""
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from voyage.plan import DEFAULT_CONTROLS, PlanControls, _vessels, build_plan, pin_assignment, reassignment, why_not
from voyage.plan_requests import parse_plan_request, parse_replacement_request
from voyage.plan_session import apply_plan_actions
from voyage.tools import plan_replacements


class State(dict):
    __setattr__ = dict.__setitem__
    __getattr__ = dict.__getitem__


class ReplacementTests(unittest.TestCase):
    def test_busy_vessel_takes_a_cargo_when_the_swap_back_fails(self):
        current = {v["vessel_id"]: v["cargo_id"] for v in build_plan(None)["voyages"]}
        self.assertEqual((current["MF-03"], current["MF-01"]), ("MC-05", "MC-02"))
        self.assertTrue(why_not("MF-03", "MC-02", None))  # the straight swap cannot be made
        result = reassignment(None, "MF-01", "MC-05")
        self.assertTrue(result["feasible"])
        self.assertEqual(result["covered"], 3)
        moved = {c["vessel_id"]: c["to"] for c in result["changes"]}
        self.assertEqual(moved["MF-01"], "MC-05")
        self.assertIn("MC-02", moved.values())  # MF-01's old cargo is carried by another vessel
        self.assertLess(result["delta"], 0)

    def test_a_move_that_uncovers_a_commitment_is_refused(self):
        # With chartered vessels limited to market cargo, taking MF-01 off its commitment leaves CC-02 without a vessel.
        controls = PlanControls(rules=tuple(sorted((v, "market") for v in _vessels() if v.startswith("MV"))))
        result = reassignment(None, "MF-01", "MC-05", controls=controls)
        self.assertFalse(result["feasible"])
        self.assertEqual(result["reasons"], ["CC-02 would be left uncovered"])

    def test_tool_lists_replacements_with_the_slack_floor(self):
        state = State(fleet_controls=DEFAULT_CONTROLS, price_period=None)
        with patch("voyage.plan_session.st", SimpleNamespace(session_state=state)):
            result = plan_replacements("MC-05", 3)
        self.assertEqual(result["current_vessel"], "MF-03")
        self.assertEqual(result["replacements"][0]["vessel_id"], "MF-01")
        self.assertTrue(all(o["laycan_slack_days"] >= 3 for o in result["replacements"]))
        self.assertNotIn("MF-04", [o["vessel_id"] for o in result["replacements"]])  # 2.9 days of slack

    def test_pin_moves_a_pinned_cargo(self):
        state = State(fleet_controls=pin_assignment(None, DEFAULT_CONTROLS, "MF-03", "MC-05"), price_period=None)
        with patch("voyage.plan_session.st", SimpleNamespace(session_state=state)):
            result = apply_plan_actions([dict(action="pin", vessel_id="MF-01", cargo_id="MC-05")])
        self.assertEqual(dict(state["fleet_controls"].pins), {"MF-01": "MC-05"})
        self.assertEqual(result["covered"], 3)

    def test_requests(self):
        self.assertEqual(parse_plan_request("replace the vessel on mc05 with mf01"),
                         dict(action="pin", vessel_id="MF-01", cargo_id="MC-05"))
        self.assertEqual(parse_plan_request("put MF-01 on MC-05"), dict(action="pin", vessel_id="MF-01", cargo_id="MC-05"))
        self.assertEqual(parse_replacement_request("help replace mc05 to another vessel with laycan more than 3 days"),
                         ("MC-05", 3.0))
        self.assertIsNone(parse_replacement_request("replace MC-05 with MF-01"))
        self.assertIsNone(parse_replacement_request("what does MC-05 earn"))

    def test_shippy_answers_and_applies_a_replacement(self):
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=30).run()
        app.chat_input[0].set_value("help replace mc05 to another vessel with laycan more than 3 days").run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state.messages[-1]["evidence"][0]["tool"], "plan_replacements")
        use = next(b for b in app.button if b.label == "Use MF-01")
        use.click().run()
        self.assertFalse(app.exception)
        self.assertEqual(dict(app.session_state.fleet_controls.pins), {"MF-01": "MC-05"})
        self.assertIn("MF-01 now carries MC-05", app.session_state.messages[-1]["content"])


if __name__ == "__main__":
    unittest.main()
