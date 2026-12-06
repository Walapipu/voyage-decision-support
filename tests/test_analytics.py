import json
import re
import unittest
from pathlib import Path
from xml.etree import ElementTree

import plotly.graph_objects as go
from streamlit.testing.v1 import AppTest

from voyage import analytics_data as data
from voyage.analytics_charts import _add_sensitivity_fills, _luma, cost_share
from voyage.decision import OBJECTIVES, compare_vessels
from voyage.plan import best_voyage, build_plan

APP = str(Path(__file__).resolve().parents[1] / "app.py")


def html(app):
    return "".join(h.proto.body for h in app.get("html"))



def _names(axis):
    """Tick labels without the focus highlight markup."""
    return [re.sub(r"<[^>]+>", "", t) for t in axis["ticktext"]]

class AnalyticsDataTests(unittest.TestCase):
    def test_sensitivity_fills_switch_at_crossings_and_respect_gaps(self):
        fig = go.Figure()
        _add_sensitivity_fills(fig, [
            ([0, 2, 4], [-3, 1, 3], "#ff0000"),
            ([0, 2, 4], [1, -3, None], "hsl(220, 68%, 37%)"),
        ], baseline=-4)
        red, blue = fig.data
        self.assertEqual(red.x, (0, 1, 1, 0, None, 1, 2, 2, 1, None, 2, 4, 4, 2, None))
        self.assertEqual(red.y, (-3, -1, -4, -4, None, -1, 1, -3, -1, None, 1, 3, -4, -4, None))
        self.assertEqual(blue.x, (0, 1, 1, 0, None, 1, 2, 2, 1, None))
        self.assertEqual(blue.y, (1, -1, -1, -3, None, -1, -3, -4, -4, None))

    def test_freight_track_matches_the_full_stack_when_costs_exceed_revenue(self):
        fixed = dict(cargo_id="CC-01", freight_revenue_usd=100, bunker_cost_usd=30, port_cost_usd=20,
                     commission_usd=5)
        profitable = dict(fixed, vessel_id="MF-01", hire_cost_usd=20, voyage_contribution_usd=25)
        loss = dict(fixed, vessel_id="MF-02", hire_cost_usd=60, voyage_contribution_usd=-15)
        fig = cost_share([profitable, loss], dark=False)
        track = fig.data[-1]
        self.assertEqual(track.x, (115, 100))
        self.assertEqual(track.base, 0)
        self.assertEqual(fig.data[-2].text, ("-15.0%", "25.0%"))
        self.assertGreaterEqual(fig.layout.xaxis.range[1], max(track.x))

    def test_grid_covers_every_vessel_and_cargo(self):
        rows = data.grid("2026-03")
        self.assertEqual(len(rows), len(data.vessel_ids()) * len(data.cargo_ids()))

    def test_best_lift_matches_the_overview_plan(self):
        build_plan("2026-03")
        for row in data.grid("2026-03", "best"):
            planned = best_voyage(row["vessel_id"], row["cargo_id"], "2026-03")
            if planned is not None:
                self.assertTrue(row["feasible"])
                self.assertEqual(row["selected_lift_tonnes"], planned["selected_lift_tonnes"])

    def test_contract_basis_uses_the_contract_quantity(self):
        for r in data.grid("2026-03", "nominal", cargoes=["CC-02"]):
            self.assertEqual(r["selected_lift_tonnes"], 164000)

    def test_selected_lift_applies_to_the_selected_cargo_only(self):
        cargoes = ["CC-01", "CC-02", "MC-03"]
        best = {(r["vessel_id"], r["cargo_id"]): r["selected_lift_tonnes"] for r in data.grid("2026-03", "best", cargoes=cargoes)}
        rows = data.grid("2026-03", "selected", cargoes=cargoes, selected_lift=150000, selected_cargo="CC-02")
        for r in rows:
            if r["cargo_id"] == "CC-02":
                self.assertEqual(r["selected_lift_tonnes"], 150000)
            else:
                self.assertEqual(r["selected_lift_tonnes"], best[r["vessel_id"], r["cargo_id"]])

    def test_filters_and_feasible_only(self):
        rows = data.grid("2026-03", "nominal", vessels=["MF-01", "MF-02"], cargoes=["CC-02"], feasible_only=True)
        self.assertEqual({r["vessel_id"] for r in rows}, {"MF-01", "MF-02"})
        self.assertTrue(all(r["feasible"] for r in rows))

    def test_lift_curve_spans_contract_range(self):
        curve = data.lift_curve("MF-02", "CC-02", "2026-03")
        self.assertEqual((curve[0]["selected_lift_tonnes"], curve[-1]["selected_lift_tonnes"]), (147600, 180400))
        self.assertIn(164000, [r["selected_lift_tonnes"] for r in curve])


class AnalyticsPageTests(unittest.TestCase):
    def test_reset_restores_analytics_filters_and_keeps_preferences(self):
        app = self.open()
        app.session_state.dark_mode = False
        app.session_state.laycan_unit = "Hours"
        app.session_state.analytics_focus = ("MF-02", "CC-02")
        app.selectbox(key="ranking_objective").set_value("tce")
        app.selectbox(key="an_basis").set_value("nominal")
        app.segmented_control(key="an_vessels").set_value(["MF-02"])
        app.segmented_control(key="an_cargoes").set_value(["CC-02"])
        app.run()

        app.button(key="reset_page").click().run()

        self.assertFalse(app.exception)
        self.assertEqual(app.selectbox(key="ranking_objective").value, "contribution")
        self.assertEqual(app.selectbox(key="an_basis").value, "best")
        self.assertEqual(app.segmented_control(key="an_vessels").value, data.managed_ids())
        self.assertEqual(app.segmented_control(key="an_cargoes").value, data.committed_ids())
        self.assertIsNone(app.session_state.get("analytics_focus"))
        self.assertEqual(app.session_state.laycan_unit, "Hours")
        self.assertFalse(app.session_state.dark_mode)

    def test_first_analytics_visit_clears_overview_before_reusing_its_content(self):
        app = AppTest.from_file(APP, default_timeout=30).run()
        def region_positions():
            return {node.proto.id.rsplit("-", 1)[-1]: pos for pos, node in app.main.children.items()
                    if node.type == "flex_container"}

        overview = region_positions()
        app.radio(key="page").set_value("Analytics").run()
        self.assertFalse(app.exception)
        for region in ("home", "shippy"):
            self.assertEqual(app.main.children[overview[region]].type, "empty")
        self.assertEqual(len(app.get("plotly_chart")), 7)
        analytics = region_positions()
        app.radio(key="page").set_value("Overview").run()
        for region in ("workspace", "page_content"):
            self.assertEqual(app.main.children[analytics[region]].type, "empty")
        self.assertEqual(region_positions(), overview)

    def test_laycan_unit_survives_navigation_and_scales_the_chart(self):
        app = self.open()
        def scatter():
            return next(fig for fig in (json.loads(p.proto.spec) for p in app.get("plotly_chart"))
                        if fig["layout"].get("xaxis", {}).get("title", {}).get("text", "").startswith("Laycan slack,"))
        before = scatter()
        day_values = before["data"][0]["x"]
        daily_table = app.dataframe[-1].value["Slack d"].tolist()
        nav = lambda page: next(r for r in app.radio if r.label == "Navigation").set_value(page).run()
        nav("Settings")
        app.segmented_control(key="laycan_unit").set_value("Hours").run()
        nav("Overview")
        self.assertIn("72 hours", html(app))
        nav("Analytics")
        self.assertFalse(app.exception)
        after = scatter()
        self.assertIn("hours", after["layout"]["xaxis"]["title"]["text"])
        self.assertEqual(after["data"][0]["x"], [d * 24 for d in day_values])
        self.assertEqual(app.dataframe[-1].value["Slack h"].tolist(), [d * 24 for d in daily_table])
        app.segmented_control(key="an_vessels").set_value(["MF-01", "MF-02"]).run()
        app.segmented_control(key="an_cargoes").set_value(["CC-02"]).run()
        self.assertEqual(set(app.dataframe[-1].value["Vessel"]), {"MF-01", "MF-02"})
        self.assertEqual(set(app.dataframe[-1].value["Cargo"]), {"CC-02"})
        nav("Settings")
        self.assertEqual(app.segmented_control(key="laycan_unit").value, "Hours")

    def open(self):
        app = AppTest.from_file(APP, default_timeout=15).run()
        next(r for r in app.radio if r.label == "Navigation").set_value("Analytics").run()
        self.assertFalse(app.exception)
        return app

    def test_dashboard_renders_without_a_selection(self):
        app = self.open()
        self.assertIn("Feasible pairings", html(app))
        self.assertEqual(len(app.get("plotly_chart")), 7)
        guides = {}
        for block in app.get("html"):
            if 'class="chart-help"' in block.proto.body:
                heading = ElementTree.fromstring(block.proto.body.replace("&nbsp;", " ")).find("h3")
                icon = heading.find("span")
                self.assertEqual((icon.text, icon.get("tabindex")), ("?", "0"))
                self.assertIn(icon.attrib["data-tip"], icon.attrib["aria-label"])
                guides[heading.text.strip()] = icon.attrib["data-tip"]
        self.assertEqual(set(guides), {
            "Contribution after hire by vessel and cargo", "TCE against laycan slack",
            "Where the freight revenue goes", "Voyage time by stage", "Bunker-month sensitivity",
            "Lift sensitivity for CC-01", "Revenue to contribution",
        })
        self.assertEqual(len(set(guides.values())), 7)
        self.assertNotIn("How to read the charts", [e.label for e in app.expander])
        self.assertIn("Focus: MF-04 → CC-01", html(app))  # best feasible pairing by contribution

    def test_filter_help_is_readable_in_both_themes(self):
        app = self.open()
        for dark in (True, False):
            if app.session_state.dark_mode != dark:
                app.button(key="theme_button").click().run()
            blocks = [item.proto.body for item in app.get("html")]
            labels = [ElementTree.fromstring(block) for block in blocks if block.startswith('<div class="an-filter-label">')]
            self.assertEqual([label.text.strip() for label in labels], ["Vessels", "Cargoes"])
            for label in labels:
                icon = label.find("span")
                self.assertEqual((icon.text, icon.get("tabindex")), ("?", "0"))
                self.assertIn("Select one or more", icon.attrib["data-tip"])
                self.assertEqual(icon.attrib["aria-label"], icon.attrib["data-tip"])

            stylesheet = next(block for block in blocks if block.startswith("<style>:root{--rail:"))
            palette = dict(re.findall(r"--([a-z0-9]+):(#[a-fA-F0-9]{6})", stylesheet.split("}", 1)[0]))
            def contrast(foreground, background):
                rgb = [bytes.fromhex(palette[token][1:]) for token in (foreground, background)]
                low, high = sorted(_luma(colour) for colour in rgb)
                return (high + .05) / (low + .05)

            icon_rule = stylesheet.split(":is(.chart-help,.filter-help){", 1)[1].split("}", 1)[0]
            tip_rule = stylesheet.split(".kf-tip{", 1)[1].split("}", 1)[0]
            self.assertIn("color:var(--text2)", icon_rule)
            self.assertIn("background:var(--raised)", tip_rule)
            self.assertIn("color:var(--text)", tip_rule)
            self.assertGreaterEqual(contrast("text2", "bg"), 4.5)
            self.assertGreaterEqual(contrast("text", "raised"), 4.5)

    def test_sensitivity_colours_survive_filtering_in_both_themes(self):
        app = self.open()
        app.pills(key="an_show").set_value(None).run()
        for dark in (True, False):
            if app.session_state.dark_mode != dark:
                app.button(key="theme_button").click().run()
            def series_colours():
                figures = [json.loads(p.proto.spec)["data"] for p in app.get("plotly_chart")]
                months = next(traces for traces in figures if traces[0].get("mode") == "lines+markers")
                lifts = next(traces for traces in figures if traces[0].get("mode") == "lines")
                colours = {t["name"]: t["line"]["color"] for t in months if t["mode"] == "lines+markers"}
                self.assertEqual(len(set(colours.values())), len(colours))
                for t in months:
                    if t.get("fill") == "toself":
                        self.assertIn(t["fillcolor"], colours.values())
                        continue
                    self.assertEqual(t["marker"]["line"]["color"], colours[t["name"]])
                    self.assertLess(t["marker"]["size"], 8)
                for t in lifts:
                    if t.get("fill") == "toself":
                        self.assertIn(t["fillcolor"], colours.values())
                        continue
                    colour = t["marker"]["color"] if t["mode"] == "markers" else t["line"]["color"]
                    self.assertEqual(colour, colours[t["name"]])
                return colours

            app.segmented_control(key="an_vessels").set_value(data.vessel_ids()).run()
            full = series_colours()
            self.assertEqual(set(full), set(data.vessel_ids()))
            subset = data.vessel_ids()[1::2]
            app.segmented_control(key="an_vessels").set_value(subset).run()
            self.assertEqual(series_colours(), {v: full[v] for v in subset})

    def test_feasible_only_and_basis_filters(self):
        app = self.open()
        self.assertEqual(app.pills(key="an_show").value, "Feasible only")
        self.assertEqual(set(app.dataframe[-1].value["Status"]), {"Feasible"})
        app.selectbox(key="an_basis").set_value("nominal").run()
        self.assertFalse(app.exception)
        self.assertIn(f">{len(app.dataframe[-1].value)} of 12<", html(app))
        self.assertEqual(set(app.dataframe[-1].value["Status"]), {"Feasible"})

    def test_contract_max_keeps_all_failed_pairings_in_the_grid(self):
        app = self.open()
        app.selectbox(key="an_basis").set_value("max").run()
        self.assertFalse(app.exception)
        self.assertIn(">0 of 12<", html(app))
        self.assertFalse(app.get("plotly_chart"))
        app.pills(key="an_show").set_value(None).run()
        heat = json.loads(app.get("plotly_chart")[0].proto.spec)
        values, failures, picker = heat["data"]
        self.assertFalse(values["showscale"])
        self.assertEqual(_names(heat["layout"]["xaxis"]), data.committed_ids())
        self.assertEqual(_names(heat["layout"]["yaxis"]), data.managed_ids())
        self.assertEqual(heat["layout"]["xaxis"]["range"], [-.5, 2.5])
        self.assertEqual(heat["layout"]["yaxis"]["range"], [3.5, -.5])
        self.assertEqual(failures["text"], [["✕"] * 3] * 4)
        self.assertEqual(failures["z"], [[1] * 3] * 4)
        self.assertEqual(len(set(picker["customdata"])), 12)
        for tip in picker["hovertext"]:
            self.assertIn("Fails:", tip)
            self.assertIn("deadweight, draft", tip)
        app.pills(key="an_show").set_value("Feasible only").run()
        self.assertIn(">0 of 12<", html(app))
        self.assertIn("No pairing passes every check", app.info[-1].value)
        self.assertFalse(app.get("plotly_chart"))

    def test_show_all_survives_navigation_and_only_coloured_bars_animate(self):
        app = self.open()
        app.pills(key="an_show").set_value(None).run()
        app.radio(key="page").set_value("Overview").run()
        app.radio(key="page").set_value("Analytics").run()
        self.assertIsNone(app.pills(key="an_show").value)
        self.assertEqual(len(app.dataframe[-1].value), 12)
        bars = [trace for p in app.get("plotly_chart") for trace in json.loads(p.proto.spec)["data"]
                if trace["type"] == "bar"]
        animated = {t["name"] for t in bars if t.get("meta", {}).get("grow_on_view")}
        self.assertEqual(animated, {"Hire", "Bunkers", "Ports", "Commission", "Ballast", "Waiting",
                                    "Loading", "Laden", "Discharge"})
        self.assertTrue(any(t["name"] == "Contribution" for t in bars))
        tracks = [t for t in bars if t.get("zorder") == -1]
        self.assertEqual(len(tracks), 2)
        self.assertTrue(all(t["base"] == 0 and not t["showlegend"] and t["hoverinfo"] == "skip" for t in tracks))

    def test_empty_fleet_selection_does_not_restore_all_cargoes(self):
        app = self.open()
        app.segmented_control(key="an_cargoes").set_value([]).run()
        self.assertFalse(app.get("plotly_chart"))
        self.assertIn("Select at least one vessel and one cargo", app.info[-1].value)

    def test_heatmap_tracks_typed_lift_and_all_objectives(self):
        app = self.open()
        app.pills(key="an_show").set_value(None).run()
        app.selectbox(key="selected_cargo").set_value("CC-02").run()
        app.selectbox(key="an_basis").set_value("min").run()
        app.number_input(key="selected_lift").set_value(164125.5).run()
        self.assertEqual(app.selectbox(key="an_basis").value, "selected")
        for objective, (metric, label, unit) in OBJECTIVES.items():
            with self.subTest(objective=objective):
                app.selectbox(key="ranking_objective").set_value(objective).run()
                self.assertFalse(app.exception)
                self.assertEqual(app.number_input(key="selected_lift").value, 164125.5)
                self.assertIn(label + " by vessel and cargo", html(app))
                spec = next(json.loads(item.proto.spec) for item in app.get("plotly_chart")
                            if json.loads(item.proto.spec)["data"][0]["type"] == "heatmap")
                heat, layout = spec["data"][0], spec["layout"]
                self.assertEqual(heat["colorbar"]["title"]["text"], unit)
                rows = compare_vessels("CC-02", 164125.5, objective=objective)["rows"]
                for row in rows:
                    names = (_names(layout["yaxis"]), _names(layout["xaxis"]))
                    value = heat["z"][names[0].index(row["vessel_id"])][names[1].index("CC-02")]
                    expected = row[metric] if row["ranking_eligible"] else None
                    self.assertEqual(value, expected)
                table = app.dataframe[-1].value
                # The typed lift belongs to the selected cargo; the others keep their best feasible lift.
                self.assertEqual(set(table[table["Cargo"] == "CC-02"]["Lift t"]), {164125.5})
                self.assertNotIn(164125.5, set(table[table["Cargo"] != "CC-02"]["Lift t"]))

    def test_strip_selection_sets_the_focus(self):
        app = self.open()
        app.selectbox(key="selected_vessel").set_value("MF-01").run()
        app.selectbox(key="selected_cargo").set_value("CC-02").run()
        self.assertIn("Focus: MF-01 → CC-02", html(app))


if __name__ == "__main__":
    unittest.main()
