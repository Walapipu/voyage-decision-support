import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from voyage.chat_view import selection_from_prompt
from voyage.data import index, load_tables
from voyage.plan import TIGHT_SLACK_DAYS, build_plan
from voyage.search import fuzzy_score

APP = str(Path(__file__).resolve().parents[1] / "app.py")
EMPTY = {"selected_vessel": None, "selected_cargo": None, "selected_lift": None, "price_period": "2026-03"}


def html(app):
    return "".join(h.proto.body for h in app.get("html"))


class FuzzySearchTests(unittest.TestCase):
    def test_typos_and_skipped_letters_match(self):
        self.assertGreater(fuzzy_score("rizao", "MF-01 CNRIZ Rizhao"), 0)
        self.assertGreater(fuzzy_score("laem chabng", "MF-02 THLCH Laem Chabang"), 0)
        self.assertGreater(fuzzy_score("mf2", "MF-02 THLCH Laem Chabang"), 0)

    def test_unrelated_words_do_not_match(self):
        self.assertEqual(fuzzy_score("kandla", "MF-01 CNRIZ Rizhao"), 0)
        self.assertEqual(fuzzy_score("mf2", "MF-01 CNRIZ Rizhao"), 0)


class PromptSelectionTests(unittest.TestCase):
    def test_reads_cargo_lift_and_month(self):
        found = selection_from_prompt("Compare CC-02 at 164,000 t in Mar 2026", EMPTY)
        self.assertEqual((found["selected_cargo"], found["selected_lift"], found["price_period"]), ("CC-02", 164000.0, "2026-03"))
        self.assertEqual(found["selected_vessel"], "MF-02")  # the engine's top feasible candidate

    def test_reads_vessel_and_shorthand_lift(self):
        found = selection_from_prompt("how does MF-03 do on cc 3 with 170k tonnes in April", EMPTY)
        self.assertEqual((found["selected_vessel"], found["selected_cargo"], found["selected_lift"], found["price_period"]),
                         ("MF-03", "CC-03", 170000.0, "2026-04"))

    def test_ignores_conceptual_questions_and_false_months(self):
        self.assertIsNone(selection_from_prompt("What is TCE?", EMPTY))
        self.assertNotIn("price_period", selection_from_prompt("may I see CC-01 margin", EMPTY))


class PlanTests(unittest.TestCase):
    def test_plan_covers_committed_cargoes_with_feasible_engine_voyages(self):
        plan = build_plan("2026-03")
        tables = load_tables()
        cargoes = index(tables["committed_cargoes"] + tables["market_cargoes"], "cargo_id")
        self.assertEqual(plan["uncovered"], [])
        self.assertTrue({"CC-01", "CC-02", "CC-03"} <= {v["cargo_id"] for v in plan["voyages"]})
        self.assertEqual(len({v["vessel_id"] for v in plan["voyages"]}), len(plan["voyages"]))
        self.assertEqual(len({v["cargo_id"] for v in plan["voyages"]}), len(plan["voyages"]))
        self.assertTrue(any(not v["owned"] and v["market_cargo"] for v in plan["voyages"]))
        for v in plan["voyages"]:
            self.assertTrue(v["row"]["feasible"], v["vessel_id"])
            cargo = cargoes[v["cargo_id"]]
            self.assertLessEqual(float(cargo["minimum_quantity_tonnes"]), v["lift"])
            self.assertLessEqual(v["lift"], float(cargo["maximum_quantity_tonnes"]))
            self.assertEqual(v["tight"], v["slack"] < TIGHT_SLACK_DAYS)
        self.assertAlmostEqual(plan["contribution"], sum(v["row"]["voyage_contribution_usd"] for v in plan["voyages"]))

    def test_availability_is_ordered_and_lists_every_owned_vessel(self):
        plan = build_plan("2026-03")
        frees = [a["free"] for a in plan["availability"]]
        self.assertEqual(frees, sorted(frees))
        self.assertEqual({a["vessel_id"] for a in plan["availability"]}, {"MF-01", "MF-02", "MF-03", "MF-04"})


class OverviewTests(unittest.TestCase):
    def test_unassigned_market_cargoes_explain_rejection_and_displacement(self):
        app = AppTest.from_file(APP, default_timeout=30).run()
        app.segmented_control(key="plan_view").set_value("Unassigned").run()
        self.assertFalse(app.exception)
        labels = [e.label for e in app.expander]
        self.assertEqual([label.split()[0] for label in labels if label.startswith("MC-")],
                         ["MC-04", "MC-06"])
        self.assertTrue(any("MC-04" in label and "$157,206" in label for label in labels))
        self.assertTrue(any("discharge at Mangalore allows 16.20 m" in c.value for c in app.caption))

    def test_partial_plan_explains_and_verifies_a_laycan_recovery(self):
        from voyage import data
        from voyage.plan import unassigned_cargo

        tables = load_tables()
        cargo = tables["committed_cargoes"][0]
        cargo["laycan_start_utc"] = cargo["laycan_end_utc"] = "2026-03-01T00:00:00Z"
        self.addCleanup(data.reset)
        with patch("voyage.data._current", return_value=tables):
            data.reset()
            app = AppTest.from_file(APP, default_timeout=30).run()
            self.assertFalse(app.exception)
            self.assertIn("Full plan infeasible", html(app))
            app.segmented_control(key="plan_view").set_value("Unassigned").run()
            self.assertIn("Best partial plan covers 2 of 3", app.warning[0].value)
            self.assertTrue(any("MV-11" in m.value and "3 of 3" in m.value for m in app.markdown))
            recovery = unassigned_cargo(None, cargo["cargo_id"])["recovery"]
            cargo["laycan_end_utc"] = recovery["row"]["arrival_at_load_utc"]
            data.reset()
            self.assertEqual(build_plan(None)["uncovered"], [])

    def test_kpi_slack_threshold_and_contextual_help(self):
        from xml.etree import ElementTree
        from voyage.overview import kpis

        plan = dict(build_plan(None))
        with patch("voyage.overview.st.html") as render:
            for days, colour, value in [(2.99, "slack-low", "<3.0 days"), (3, "slack-at", "3.0 days"),
                                        (3.01, "slack-high", ">3.0 days"), (None, "", "—")]:
                plan["tightest"] = dict(plan["tightest"], slack=days) if days is not None else None
                kpis(plan)
                cards = ElementTree.fromstring(render.call_args.args[0])
                tce, slack = cards[1], cards[-1]
                self.assertIn("Avg TCE = Σ voyage TCE ÷ number of voyages", tce.get("data-tip"))
                self.assertIn("Select a curve month to compare with 5TC", tce.get("data-tip"))
                self.assertNotIn("Select a curve month", "".join(tce.itertext()))
                self.assertEqual(slack.get("class").strip(), ("kpi " + colour).strip())
                self.assertEqual(slack.find(".//strong").text, value)
                self.assertNotIn("Under 3 days", "".join(slack.itertext()))
                self.assertEqual(bool(slack.get("data-tip")), days is not None)
            kpis(build_plan("2026-03"))
            tce = ElementTree.fromstring(render.call_args.args[0])[1]
            self.assertIn("5TC premium = (Avg TCE − 5TC) ÷ 5TC", tce.get("data-tip"))
            self.assertNotIn("Select a curve month", tce.get("data-tip"))
            self.assertIn("vs 5TC", "".join(tce.itertext()))

    def test_kpi_changes_against_the_recommendation(self):
        from xml.etree import ElementTree
        from voyage.overview import kpi_deltas, kpis
        from voyage.plan import DEFAULT_CONTROLS, swap_assignments

        base = build_plan(None)
        plan = build_plan(None, controls=swap_assignments(None, DEFAULT_CONTROLS, "MF-03", "MF-04"))
        with patch("voyage.overview.is_alternative", return_value=True):
            deltas = kpi_deltas(plan)
            with patch("voyage.overview.st.html") as render:
                kpis(plan)
        gap = plan["contribution"] - base["contribution"]
        self.assertIn(f"${abs(gap):,.0f}", deltas["contribution"][0])
        self.assertIn("bad" if gap < 0 else "good", deltas["contribution"][0])
        bunker = plan["bunker_cost"] - base["bunker_cost"]
        self.assertIn("good" if bunker < 0 else "bad", deltas["bunker"][0])
        self.assertNotIn("covered", deltas)  # both plans cover every commitment
        grid = ElementTree.fromstring(render.call_args.args[0])
        self.assertEqual(grid.get("class"), "kpi-grid edited")
        self.assertIn(f'Recommended plan: ${base["contribution"]:,.0f}', grid[0].get("data-tip"))
        # The change sits beside the value; the bunker card's note moves into its tooltip.
        bunker_card = grid[3]
        self.assertEqual(bunker_card.find(".//span[@class='kpi-value']/em").get("class").split()[0], "kpi-delta")
        self.assertIsNone(bunker_card.find(".//small"))
        self.assertIn("VLSFO and MGO", bunker_card.get("data-tip"))
        with patch("voyage.overview.is_alternative", return_value=False):
            self.assertEqual(kpi_deltas(base), {})

    def test_avg_tce_basis_setting(self):
        from voyage import tce_display
        plan = build_plan(None)
        voyages = plan["voyages"]
        simple = sum(v["tce"] for v in voyages) / len(voyages)
        weighted = (sum(float(v["row"]["voyage_cashflow_usd"]) for v in voyages)
                    / sum(float(v["row"]["voyage_days"]) for v in voyages))
        self.assertAlmostEqual(plan["avg_tce"], simple)
        self.assertAlmostEqual(plan["fleet_tce"], weighted)
        self.assertNotAlmostEqual(plan["avg_tce"], plan["fleet_tce"], places=0)
        for basis, expected, formula in [(tce_display.SIMPLE, simple, "Σ voyage TCE ÷ number of voyages"),
                                         (tce_display.WEIGHTED, weighted, "Σ cashflow before hire ÷ Σ voyage days")]:
            with patch("voyage.tce_display.st") as st:
                st.session_state = {"tce_average": basis}
                self.assertAlmostEqual(tce_display.average(plan), expected)
                self.assertIn(formula, tce_display.tip())

    def test_overview_shows_plan_kpis_and_closed_drawer(self):
        app = AppTest.from_file(APP, default_timeout=30).run()
        self.assertFalse(app.exception)
        plan = build_plan(app.session_state.price_period)
        body = html(app)
        for text in ("Portfolio contribution", "Avg TCE", "Committed cargoes covered", "Bunker cost", "Tightest laycan slack",
                     "Fleet timeline", "Next availability", "Chartered redelivery", "Alternatives",
                     "Ask Shippy", "Whole plan"):
            self.assertIn(text, body)
        self.assertIn(f'${plan["voyages"][0]["contribution"]:,.0f}', body)
        self.assertIn(f'<div class="portfolio-amount"><h4><span>Portfolio contribution after hire</span></h4>'
                      f'<span class="kpi-value"><strong>${plan["contribution"]:,.0f}</strong></span></div><small>', body)
        self.assertIn(f'<h4><span>Bunker cost</span></h4><div class="kpi-reading"><span class="kpi-value"><strong>${plan["bunker_cost"]:,.0f}</strong></span>', body)
        # The recommendation shows no change figures, and its five cards share one width.
        self.assertNotIn("<em class=\"kpi-delta", body)
        self.assertIn('<div class="kpi-grid">', body)
        for row in [*plan["availability"], *plan["chartered"]]:
            self.assertIn(f'<th scope="row">{row["vessel_id"]}</th><td>{row["port"]}</td><td>{row["after"]}', body)
        self.assertIn("data-shippy-open", body)

    def test_overview_opens_on_the_first_voyage_without_the_plan_banner(self):
        app = AppTest.from_file(APP, default_timeout=30).run()
        self.assertFalse(app.exception)
        first = build_plan("2026-03")["voyages"][0]
        body = html(app)
        self.assertIn("<h1>Recommended Plan</h1>", body)
        self.assertNotIn("market rates assumed", body)  # stated on Documents, Fleet and Freight instead
        self.assertNotIn("plan-banner", body)
        count = len(build_plan(app.session_state.price_period)["voyages"])
        self.assertIn(f'<b class="voyage-count">{count}</b> voyages</small>', body)
        self.assertEqual(app.session_state.map_view, "Selected")
        self.assertIn("plan-row picked", body)  # the first row is in focus by default
        self.assertIn(f'<b>{first["vessel_id"]}</b>', body)
        # Whole-plan alternatives stay available: the default focus is not a user pick.
        app.session_state.plan_view = "Alternatives"
        app.run()
        self.assertIn("Cost of dropping each pairing", html(app))

    def test_plan_row_focuses_voyage_and_second_click_returns_to_whole_plan(self):
        app = AppTest.from_file(APP, default_timeout=30).run()
        voyage = build_plan("2026-03")["voyages"][0]
        key = f'plan_pick_{voyage["vessel_id"]}'
        app.button(key=key).click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state.plan_focus, (voyage["vessel_id"], voyage["cargo_id"]))
        self.assertEqual(app.session_state.map_view, "Selected")
        body = html(app)
        self.assertIn("plan-row picked", body)
        self.assertIn("tl-row picked", body)
        app.button(key=key).click().run()
        self.assertIsNone(app.session_state.plan_focus)
        self.assertEqual(app.session_state.map_view, "All voyages")
        self.assertNotIn("plan-row picked", html(app))  # cleared: no default focus comes back
        self.assertIn("Whole plan", html(app))

    def test_every_plan_row_sets_the_top_bar(self):
        from voyage.overview import focus_row
        state = {}
        with patch("voyage.overview.st") as st:
            st.session_state = type("S", (dict,), {"__getattr__": dict.get, "__setattr__": dict.__setitem__})(state)
            focus_row("MF-02", "CC-02", 171200.0)
            self.assertEqual((st.session_state.selected_vessel, st.session_state.selected_lift), ("MF-02", 171200.0))
            focus_row("MV-04", "MC-01", 171700.0)
            self.assertEqual(st.session_state.plan_focus, ("MV-04", "MC-01"))
            self.assertEqual((st.session_state.selected_vessel, st.session_state.selected_cargo), ("MV-04", "MC-01"))

    def test_alternatives_toggle_and_chartered_redelivery(self):
        app = AppTest.from_file(APP, default_timeout=30).run()
        app.session_state.plan_view = "Alternatives"
        app.run()
        self.assertFalse(app.exception)
        self.assertIn("Cost of dropping each pairing", html(app))
        app.button(key="alt_pick_MF-03").click().run()
        self.assertIn("Other uses of MF-03", html(app))
        app.button(key="alt_clear").click().run()
        self.assertIsNone(app.session_state.plan_focus)
        self.assertFalse(app.exception)
        body = html(app)
        self.assertIn("Next availability", body)
        self.assertIn("Chartered redelivery", body)

    def test_whole_plan_alternatives_show_the_runner_up_and_gap(self):
        from voyage.plan import plan_gap_breakdown

        app = AppTest.from_file(APP, default_timeout=30).run()
        app.segmented_control(key="plan_view").set_value("Alternatives").run()
        self.assertEqual(app.segmented_control(key="alt_mode").value, "Individual")
        self.assertIn("Cost of dropping each pairing", html(app))
        app.segmented_control(key="alt_mode").set_value("Whole plan").run()
        self.assertFalse(app.exception)
        body = html(app)
        gap = plan_gap_breakdown(app.session_state.price_period)
        self.assertNotIn("Cost of dropping each pairing", body)
        for text in ("Runner-up plan", "Gap by cause", "Runner-up assignment", "Freight after commission",
                     "Hire", "Fuel cost", "Port costs", "Ballast distance", "Voyage days",
                     f'${gap["gap_usd"]:,.0f}', f'Runner-up earns {gap["gap_pct"]:.2f}% less',
                     f'${gap["contribution"]:,.0f}'):
            self.assertIn(text, body)
        for move in gap["moves"]:
            self.assertIn(f'<li class="moved" tabindex="0" data-tip="{move["vessel_id"]} ', body)
        self.assertEqual(body.count('class="moved"'), len(gap["moves"]))
        # Back to the individual view: the focus buttons still work.
        app.segmented_control(key="alt_mode").set_value("Individual").run()
        app.button(key="alt_pick_MF-03").click().run()
        self.assertFalse(app.exception)
        self.assertIn("Other uses of MF-03", html(app))

    def test_alternative_rows_carry_reason_tooltips(self):
        from xml.etree import ElementTree
        from voyage.overview import _focused_options, _swap_row
        from voyage.plan import alternatives

        plan = build_plan("2026-03")
        alts = alternatives("2026-03")
        failed = next(s for s in alts["swaps"] if not s["feasible"])
        row = ElementTree.fromstring(_swap_row(failed, plan))
        self.assertEqual(row.get("tabindex"), "0")
        self.assertIn("contract minimum", row.get("data-tip"))
        self.assertTrue(any(word in row.get("data-tip") for word in ("Laycan missed", "headroom", "deadweight")))
        good = next(s for s in alts["swaps"] if s["feasible"])
        self.assertIn("Fleet contribution", ElementTree.fromstring(_swap_row(good, plan)).get("data-tip"))
        with patch("voyage.overview.active_controls", return_value=plan["controls"]):
            options = ElementTree.fromstring(f'<div>{_focused_options(plan, plan["voyages"][0])}</div>')
        rows = options.findall(".//li")
        self.assertTrue(rows)
        self.assertTrue(all(r.get("data-tip") for r in rows))
        self.assertTrue(any("Drivers:" in r.get("data-tip") for r in rows if r.get("class") != "off"))

    def test_charter_policies_lead_alternatives_and_respect_market_pins(self):
        from voyage.plan import DEFAULT_CONTROLS, pin_assignment, set_charter_policy

        app = AppTest.from_file(APP).run()
        period = app.session_state.price_period
        baseline = build_plan(period)
        restricted = build_plan(period, controls=set_charter_policy(period, DEFAULT_CONTROLS, "committed"))
        app.segmented_control(key="plan_view").set_value("Alternatives").run()
        body = html(app)
        self.assertLess(body.index("Charter policy</h4>"), body.index("Cost of dropping each pairing"))
        self.assertIn("Any cargo <small>(active)</small>", body)
        self.assertIn(f'${restricted["contribution"]:,.0f} after hire.', body)
        covered = restricted["committed"] - len(restricted["uncovered"])
        self.assertIn(f'{covered} of {restricted["committed"]} commitments covered', body)

        market = next(row for row in baseline["voyages"] if not row["owned"] and row["market_cargo"])
        vessel, cargo = market["vessel_id"], market["cargo_id"]
        app.session_state.fleet_controls = pin_assignment(period, DEFAULT_CONTROLS, vessel, cargo)
        app.run()
        app.button(key=f"alt_pick_{vessel}").click().run()
        body = html(app)
        self.assertFalse(app.exception)
        self.assertLess(body.index("Charter policy</h4>"), body.index(f"Other uses of {vessel}"))
        self.assertLess(body.index("Any cargo <small>(active)</small>"), body.index("Committed only"))
        self.assertIn(f"{vessel} cannot carry {cargo}. Charter policy allows committed cargoes only.", body)
        self.assertEqual(app.session_state.fleet_controls.pins, ((vessel, cargo),))

    def test_selection_survives_pages_without_selectors(self):
        app = AppTest.from_file(APP, default_timeout=30).run()
        nav = lambda page: next(r for r in app.radio if r.label == "Navigation").set_value(page).run()
        nav("Voyages")
        app.selectbox(key="selected_vessel").set_value("MF-01").run()
        nav("Overview")
        nav("Voyages")
        self.assertEqual(app.selectbox(key="selected_vessel").value, "MF-01")

    def test_typed_question_focuses_the_plan_even_when_the_model_fails(self):
        app = AppTest.from_file(APP, default_timeout=30).run()
        with patch("voyage.chat.chat_reply", side_effect=ValueError("No model reply was returned.")):
            app.chat_input[0].set_value("Compare CC-02 at 164,000 t in Mar 2026").run()
        self.assertFalse(app.exception)
        self.assertEqual((app.session_state.selected_vessel, app.session_state.selected_cargo), ("MF-02", "CC-02"))

    def test_suggestion_asks_and_compact_answer_opens_voyages(self):
        from voyage.tools import execute_tool
        result = execute_tool("compare_vessels", '{"cargo_id":"CC-02","lift_tonnes":164000,"period":"2026-03"}')
        app = AppTest.from_file(APP, default_timeout=30).run()
        question = app.button(key="suggest_1").label
        with patch("voyage.chat.chat_reply", return_value={"content": "Here are the options.",
                                                            "evidence": [{"tool": "compare_vessels", "result": result}]}) as chat:
            app.button(key="suggest_1").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(chat.call_args.args[0][-1]["content"], question)
        self.assertIn("Active session fleet plan from the voyage engine", chat.call_args.args[0][-2]["content"])
        self.assertIn("answer-table", html(app))
        self.assertFalse(app.get("plotly_chart"))  # drawer answers stay compact
        app.button(key="reply_1_0_open").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state.page, "Voyages")
        self.assertEqual(app.selectbox(key="selected_cargo").value, "CC-02")


if __name__ == "__main__":
    unittest.main()
