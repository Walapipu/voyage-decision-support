import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from voyage.plan import DEFAULT_CONTROLS, build_plan, swap_assignments
from voyage.plan_insight import (assignment, changed_from_recommendation, describe, note_status,
                                 recommended_assignment, save_note, shippy_suggestions, switch_candidates)

APP = str(Path(__file__).resolve().parents[1] / "app.py")


class State(dict):
    __getattr__ = dict.get
    __setattr__ = dict.__setitem__


class ChangedFromRecommendationTests(unittest.TestCase):
    def test_moved_swapped_and_idle_vessels_count_as_changed(self):
        original = {"MF-01": "MC-02", "MF-04": "CC-01", "MV-06": "MC-08"}
        swapped = {"MF-01": "CC-01", "MF-04": "MC-02", "MV-06": "MC-08"}
        self.assertTrue(changed_from_recommendation("MF-01", swapped, original))
        self.assertTrue(changed_from_recommendation("MF-04", swapped, original))
        self.assertFalse(changed_from_recommendation("MV-06", swapped, original))
        self.assertTrue(changed_from_recommendation("MV-06", {"MF-01": "MC-02"}, original))  # left idle
        self.assertTrue(changed_from_recommendation("MV-01", {"MV-01": "MC-08"}, original))  # newly used
        self.assertFalse(changed_from_recommendation("MV-02", {}, original))  # idle in both

    def test_a_real_swap_changes_both_vessels_and_nothing_else(self):
        original = recommended_assignment(None)
        controls = swap_assignments(None, DEFAULT_CONTROLS, "MF-01", "MF-04")
        current = assignment(build_plan(None, controls=controls))
        self.assertEqual((current["MF-01"], current["MF-04"]), (original["MF-04"], original["MF-01"]))
        changed = {v for v in set(current) | set(original) if changed_from_recommendation(v, current, original)}
        self.assertLessEqual({"MF-01", "MF-04"}, changed)
        self.assertTrue(all(current.get(v) == original.get(v) for v in set(original) - changed))


class NoteTests(unittest.TestCase):
    original = {"MF-01": "MC-02", "MF-04": "CC-01"}
    swapped = {"MF-01": "CC-01", "MF-04": "MC-02"}

    def test_save_replace_clear_and_refuse_unchanged(self):
        notes = {}
        moment = datetime(2026, 12, 4, 9, 30, tzinfo=timezone.utc)
        save_note(notes, "MF-01", "  Better position after discharge  ", self.swapped, self.original, now=moment)
        self.assertEqual(notes["MF-01"], {"cargo": "CC-01", "original_cargo": "MC-02",
                                          "text": "Better position after discharge",
                                          "saved_at": "2026-12-04T09:30:00+00:00"})
        save_note(notes, "MF-01", "Customer commitment", self.swapped, self.original)
        self.assertEqual(notes["MF-01"]["text"], "Customer commitment")
        with self.assertRaises(ValueError):
            save_note(notes, "MF-01", "No change", self.original, self.original)
        self.assertEqual(save_note(notes, "MF-01", "   ", self.swapped, self.original), "Cleared the reason for MF-01.")
        self.assertNotIn("MF-01", notes)

    def test_note_lapses_when_the_assignment_returns_to_the_recommendation(self):
        notes = {}
        save_note(notes, "MF-01", "Customer commitment", self.swapped, self.original)
        self.assertEqual(note_status(notes["MF-01"], "MF-01", self.swapped, self.original), "applies")
        self.assertEqual(note_status(notes["MF-01"], "MF-01", self.original, self.original), "stale")
        self.assertIsNone(note_status(None, "MF-01", self.swapped, self.original))

    def test_action_handler_stores_notes_under_plan_notes(self):
        from voyage import overview
        controls = swap_assignments(None, DEFAULT_CONTROLS, "MF-01", "MF-04")
        state = State(fleet_controls=controls, price_period=None)
        fake = SimpleNamespace(session_state=state)
        with patch("voyage.overview.st", fake), patch("voyage.plan_session.st", fake):
            state["overview_plan_editor"] = SimpleNamespace(action={"action": "note", "vessel_id": "MF-01",
                                                                     "text": "Customer commitment"})
            overview._plan_action()
            note = state["plan_notes"]["MF-01"]
            self.assertEqual((note["cargo"], note["original_cargo"], note["text"]),
                             ("CC-01", "MC-02", "Customer commitment"))
            self.assertEqual(datetime.fromisoformat(note["saved_at"]).utcoffset().total_seconds(), 0)
            self.assertTrue(state["overview_plan_feedback"][0])
            self.assertEqual(controls, state["fleet_controls"])  # the plan itself is not edited

            state["overview_plan_editor"] = SimpleNamespace(action={"action": "note", "vessel_id": "MV-06",
                                                                     "text": "Unchanged vessel"})
            overview._plan_action()
            self.assertFalse(state["overview_plan_feedback"][0])
            self.assertNotIn("MV-06", state["plan_notes"])

            state["overview_plan_editor"] = SimpleNamespace(action={"action": "note", "vessel_id": "MF-01", "text": ""})
            overview._plan_action()
            self.assertEqual(state["plan_notes"], {})

    def test_switch_orb_action_pins_the_challenger_and_marks_an_alternative(self):
        from voyage import overview
        state = State(fleet_controls=DEFAULT_CONTROLS, price_period=None)
        fake = SimpleNamespace(session_state=state)
        with patch("voyage.overview.st", fake), patch("voyage.plan_session.st", fake):
            state["overview_plan_editor"] = SimpleNamespace(action={"action": "switch", "vessel_id": "MF-01",
                                                                     "other_vessel": "MV-06", "cargo_id": "MC-02"})
            overview._plan_action()
            self.assertTrue(state["overview_plan_feedback"][0])
            self.assertIn(("MV-06", "MC-02"), state["fleet_controls"].pins)
            plan = build_plan(None, controls=state["fleet_controls"])
            self.assertEqual(assignment(plan)["MV-06"], "MC-02")
            self.assertTrue(overview.is_alternative(plan))
            self.assertTrue(changed_from_recommendation("MV-06", assignment(plan), recommended_assignment(None)))
            self.assertFalse(overview.is_alternative(build_plan(None)))


class SwitchCandidateTests(unittest.TestCase):
    def test_mf01_could_switch_to_mv06_on_mc02_with_a_small_fuel_rise(self):
        found = switch_candidates(None)
        candidate = found["MF-01"]
        self.assertEqual((candidate["cargo_id"], candidate["challenger"], candidate["factor"]),
                         ("MC-02", "MV-06", "bunker_increase"))
        self.assertAlmostEqual(candidate["switch_at"], 0.029, delta=0.002)
        self.assertGreater(candidate["gap_usd"], 0)
        self.assertFalse(candidate["fleet_level"])
        label, tip, aria = describe(candidate)
        self.assertEqual(label, "MV-06 if fuel +2.9%")
        self.assertIn("$9,497", tip)
        self.assertIn("both stay feasible", tip)
        self.assertEqual(aria, "MF-01 could switch to MV-06 on MC-02")

    def test_every_candidate_is_within_plausible_bounds_or_a_near_tie(self):
        plan = build_plan(None)
        planned = assignment(plan)
        for vessel, c in switch_candidates(None).items():
            self.assertEqual(planned[vessel], c["cargo_id"])
            self.assertNotEqual(vessel, c["challenger"])
            if c["factor"] == "bunker_increase":
                self.assertLessEqual(abs(c["switch_at"]), 0.20)
            elif c["factor"]:
                self.assertLessEqual(c["switch_at"], 5)
            else:
                self.assertTrue(c["near_tie"])
            self.assertEqual(c["fleet_level"], c["gap_usd"] <= 0)

    def test_delay_phrases_use_hours_below_a_day(self):
        from voyage.plan_insight import change_phrase
        short = {"factor": "ballast_delay_days", "switch_at": 0.042}
        self.assertEqual(change_phrase(short, short=True), "1 h ballast delay")
        self.assertEqual(change_phrase(short), "adding 1 hour of delay before arrival at the load port")
        self.assertEqual(change_phrase({"factor": "idle_delay_days", "switch_at": 2.94}, short=True), "2.9 d load-port wait")
        self.assertEqual(change_phrase({"factor": "bunker_increase", "switch_at": -0.031}), "fuel −3.1%")

    def test_fleet_level_near_tie_reports_the_challenger_ahead(self):
        candidate = {"vessel_id": "MF-03", "cargo_id": "MC-05", "challenger": "MF-01", "challenger_cargo": "MC-02",
                     "gap_usd": -1200.0, "gap_pct": -0.5, "near_tie_pct": 1.0, "fleet_level": True,
                     "factor": None, "switch_at": None}
        label, tip, _ = describe(candidate)
        self.assertEqual(label, "MF-01 ahead alone")
        self.assertIn("MF-01 earns $1,200 (0.5%) more than MF-03", tip)


class OverviewRowsAppTest(unittest.TestCase):
    def test_overview_renders_orbs_and_reason_markers(self):
        app = AppTest.from_file(APP, default_timeout=60).run()
        self.assertFalse(app.exception)
        body = "".join(h.proto.body for h in app.get("html"))
        self.assertIn('aria-label="MF-01 could switch to MV-06 on MC-02"', body)
        self.assertIn("MV-06 if fuel +2.9%", body)
        app.session_state["fleet_controls"] = swap_assignments(None, DEFAULT_CONTROLS, "MF-01", "MF-04")
        app.session_state["plan_notes"] = {"MF-01": {"cargo": "CC-01", "original_cargo": "MC-02",
                                                     "text": "Customer commitment", "saved_at": "2026-12-04T00:00:00+00:00"}}
        app.run()
        self.assertFalse(app.exception)
        body = "".join(h.proto.body for h in app.get("html"))
        self.assertIn("Reason noted", body)
        self.assertIn("Reason: Customer commitment", body)
        app.session_state["fleet_controls"] = DEFAULT_CONTROLS
        app.run()
        body = "".join(h.proto.body for h in app.get("html"))
        self.assertIn("Old reason", body)
        self.assertNotIn("Reason noted", body)


if __name__ == "__main__":
    unittest.main()


class ShippySuggestionTests(unittest.TestCase):
    """The drawer's questions follow what needs attention in the current plan."""

    @staticmethod
    def _plan(**extra):
        voyages = [dict(vessel_id="MF-01", cargo_id="CC-01", lift=170000, load_port="BRTUB",
                        route="Tubarao \u2192 Qingdao", tight=True),
                   dict(vessel_id="MF-02", cargo_id="CC-02", lift=171200, load_port="AUPHE",
                        route="Port Hedland \u2192 Lianyungang", tight=False)]
        return {"voyages": voyages, "tightest": voyages[0], "uncovered": [], "unassigned": [], **extra}

    def test_empty_plan_asks_about_coverage(self):
        self.assertEqual(shippy_suggestions({"voyages": []}), ["Which committed cargoes can the owned fleet cover?"])

    def test_attention_items_lead_in_priority_order(self):
        plan = self._plan(uncovered=["CC-03"], unassigned=["CC-03", {"cargo_id": "MC-04"}])
        switch = {"MF-02": {"vessel_id": "MF-02", "cargo_id": "CC-02", "challenger": "MV-06", "near_tie": True, "move": .1}}
        got = shippy_suggestions(plan, None, switch, alternative=True, limit=6)
        self.assertEqual(got, ["Why is CC-03 not covered by the plan?",
                               "How does my plan compare with the recommended plan?",
                               "How close is MV-06 to MF-02 on CC-02?",
                               "How much delay can MF-01 absorb before the CC-01 laycan closes?",
                               "Why is MC-04 left unassigned?",
                               "Why is CC-01 on MF-01?"])

    def test_selected_voyage_comes_first_then_what_needs_attention(self):
        plan = self._plan()
        switch = {"MF-02": {"vessel_id": "MF-02", "cargo_id": "CC-02", "challenger": "MV-06", "near_tie": False, "move": .2}}
        self.assertEqual(shippy_suggestions(plan, plan["voyages"][1], switch),
                         ["Why is CC-02 on MF-02?", "What would make MV-06 take CC-02 from MF-02?",
                          "How much delay can MF-01 absorb before the CC-01 laycan closes?"])
        self.assertEqual(shippy_suggestions(plan, plan["voyages"][1], {}, alternative=True),
                         ["Why is CC-02 on MF-02?", "How does my plan compare with the recommended plan?",
                          "How much delay can MF-01 absorb before the CC-01 laycan closes?"])

    def test_live_plan_gives_three_distinct_questions(self):
        got = shippy_suggestions(build_plan(), None, switch_candidates())
        self.assertEqual(len(got), 3)
        self.assertEqual(len(set(got)), 3)
