"""Analytics page: a fleet-by-cargo dashboard built entirely from voyage-engine rows.

Filters sit in one row above the charts. The bunker month comes from the workspace strip;
clicking a bubble in the TCE chart or a cell in the heat map (or choosing a vessel and cargo in the strip) focuses one
pairing, which the heat map, line charts and the detail panel then follow.
"""
from datetime import datetime

import pandas as pd
import streamlit as st

from voyage import analytics_charts as charts
from voyage import analytics_data as data
from voyage import laycan_display
from voyage.charts import cost_chart
from voyage.dashboard import e, heading, help_icon, page_heading
from voyage.decision import OBJECTIVES
from voyage.market import inputs_csv
from voyage.ui import open_in_voyages

CONFIG = {"displaylogo": False, "displayModeBar": "hover", "scrollZoom": False,
          "modeBarButtonsToRemove": ["zoom2d", "pan2d", "select2d", "lasso2d", "zoomIn2d", "zoomOut2d", "autoScale2d", "resetScale2d"],
          "toImageButtonOptions": {"format": "png", "scale": 2}}


def money(value):
    return f"${value / 1e6:,.2f}M" if abs(value) >= 1e6 else f"${value:,.0f}"


def _month(period):
    return datetime.strptime(period, "%Y-%m").strftime("%b %Y") if period else "Laycan month"


def _focus(rows, best):
    """Clicked pairing, else the strip's vessel and cargo, else the best feasible pairing."""
    state = st.session_state
    keys = {(r["vessel_id"], r["cargo_id"]): r for r in rows}
    for candidate in (state.get("analytics_focus"), (state.get("selected_vessel"), state.get("selected_cargo"))):
        if candidate and tuple(candidate) in keys:
            return keys[tuple(candidate)]
    return best or (rows[0] if rows else None)


def _on_pick(key="an_scatter"):
    event = st.session_state.get(key)
    points = (event or {}).get("selection", {}).get("points", [])
    if points and points[0].get("customdata"):
        st.session_state.analytics_focus = tuple(points[0]["customdata"].split("|"))


FEASIBLE_ONLY = "Feasible only"

CHART_HELP = {
    "an_heat": "Read across a vessel’s row to compare cargoes, or down a cargo’s column to compare vessels. "
               "Colour shows the ranking objective for feasible pairings. Hover a cross to see which checks failed.",
    "an_tce": "Higher bubbles earn more per day before hire. Farther right means more time before the loading "
              "window closes. Negative slack means a late arrival. Bubble size shows the absolute contribution. "
              "Hover for its signed value or click to focus the pairing.",
    "an_costs": "Each bar shows how much freight revenue goes to hire, bunkers, ports and commission. "
                "The remainder is contribution. Costs above 100% mean the voyage loses money. "
                "Bars are ordered with the highest margin at the bottom.",
    "an_time": "Each segment shows days spent sailing empty, waiting, loading, sailing laden or discharging. "
               "Compare the longest segments to see what ties up each vessel. "
               "Time runs from the open position to discharge complete.",
    "an_months": "Follow a vessel’s line across bunker-price months. Its cargo and lift stay fixed. "
                 "A steeper change means fuel prices have a larger effect on the selected objective. "
                 "Each shaded band matches the vessel on its upper edge. Where lines cross, the order changes. "
                 "Open markers fail a check.",
    "an_lift": "Read left to right across the contract range as tonnes increase for the focused cargo. Look for the highest eligible "
               "value of the selected objective. Each shaded band matches the line above it. "
               "Dotted sections flag failed checks. The dot marks the focused lift.",
    "an_waterfall": "Start at freight revenue and follow each cost deduction to the final contribution after hire. "
                    "The largest downward step is the focused pairing’s largest cost.",
}


def _multi_filter(label, options, default, key, tip):
    with st.container(width="content", gap=None):
        st.html(f'<div class="an-filter-label">{e(label)} {help_icon(tip)}</div>')
        st.segmented_control(label, options, selection_mode="multi", key=key, default=default,
                             label_visibility="collapsed")


def filters(basis, on_objective_change):
    with st.container(key="an_filters", horizontal=True, vertical_alignment="bottom", gap="small"):
        st.selectbox("Ranking objective", list(OBJECTIVES), format_func=lambda key: OBJECTIVES[key][1],
                     key="ranking_objective", on_change=on_objective_change, width=200)
        options = [key for key in data.BASES if key != "selected" or (st.session_state.selected_lift or 0) > 0]
        if st.session_state.get("an_basis") not in options:
            st.session_state.an_basis = basis
        st.selectbox("Lift basis", options, format_func=data.BASES.get, key="an_basis", width=200)
        _multi_filter("Vessels", data.vessel_ids(), data.managed_ids(), "an_vessels",
                      "Select one or more vessels to compare. MF vessels are Cargill's managed fleet; MV vessels "
                      "are market vessels chartered in at the assumed hire. Click a selected vessel again to remove it.")
    with st.container(key="an_filters_2", horizontal=True, vertical_alignment="bottom", gap="small"):
        cargo = st.session_state.get("selected_cargo")
        defaults = data.committed_ids()
        if cargo and cargo not in defaults:
            defaults = [*defaults, cargo]
        _multi_filter("Cargoes", data.cargo_ids(), defaults, "an_cargoes",
                      "Select one or more cargoes to compare across your chosen vessels. Click a selected cargo again to remove it.")
        # A one-option pill rather than a toggle, so it matches the other buttons in size and theme.
        st.pills("Show", [FEASIBLE_ONLY], selection_mode="single", key="an_show")


def kpis(s, period, objective):
    metric, label, unit = OBJECTIVES[objective]
    best, tight = s["best"], s["tightest"]
    slack_value, slack_tone = laycan_display.kpi(tight["laycan_slack_days"]) if tight else ("—", "")
    tiles = [
        ("Feasible pairings", f'{s["feasible"]} of {s["count"]}', "" if s["feasible"] else "warn"),
        (f"Best {label if objective == 'tce' else label.lower()}",
         money(best[metric]) + ("/day" if unit == "USD/day" else "") if best else "—", ""),
        ("Avg TCE, feasible", f'{money(s["avg_tce"])}/day' if s["avg_tce"] is not None else "—", ""),
        ("Avg bunker cost", money(s["bunker_cost"]) if s["bunker_cost"] is not None else "—", ""),
        ("Tightest laycan slack", slack_value, slack_tone),
    ]
    none = "No feasible pairing"
    details = [
        ("Feasibility", "Every check passes"),
        ("Best pairing", f'{best["vessel_id"]} → {best["cargo_id"]}, {best["selected_lift_tonnes"]:,.0f} t' if best else none),
        ("TCE", "Before hire"),
        ("Bunker cost", "Per feasible voyage at " + (f"{_month(period)} prices" if period else "laycan-month prices")),
        ("Tightest slack", f'{tight["vessel_id"]} → {tight["cargo_id"]}' if tight else none),
    ]
    st.html('<div class="an-kpis"><div class="kpi-grid">' + "".join(
        f'<div class="kpi {tone}"><h4>{e(label)}</h4><strong>{e(value)}</strong></div>' for label, value, tone in tiles)
        + '</div><dl class="an-kpi-details">' + "".join(f"<dt>{e(a)}</dt><dd>{e(b)}</dd>" for a, b in details) + "</dl></div>")


def panel(key, title, note="", tip_extra=""):
    """A bordered chart panel. A heading with a help icon carries no caption: the tooltip holds the guidance."""
    box = st.container(border=True, key=key)
    help_text = CHART_HELP.get(key)
    if help_text:
        help_text, note = f"{help_text} {tip_extra}".strip(), ""
    with box:
        heading(title, note, help_text=help_text)
    return box


def detail(focus, dark):
    row = focus
    m = data.margin(row)
    facts = [("Lift", f'{row["selected_lift_tonnes"]:,.0f} t'), ("Freight revenue", money(row["freight_revenue_usd"])),
             ("Stressed contribution", money(row["stress_contribution_usd"])),
             ("Contribution", money(row["voyage_contribution_usd"]) + (f" ({m:.1f}%)" if m is not None else "")),
             ("TCE before hire", f'{money(row["tce_usd_per_day"])}/day'), ("Voyage", f'{row["voyage_days"]:.1f} days'),
             ("Laycan slack", laycan_display.format_slack(row["laycan_slack_days"], signed=True)), ("Draft headroom", f'{row["limiting_draft_margin_m"]:.3f} m'),
             ("Deadweight margin", f'{row["deadweight_margin_tonnes"]:,.0f} t'),
             ("Bunkers bought", f'{row["vlsfo_purchase_tonnes"]:,.0f} t VLSFO and {row["mgo_purchase_tonnes"]:,.0f} t MGO')]
    status = ('<span class="tag good">Feasible</span>' if row["ranking_eligible"] else
              f'<span class="tag bad">Fails: {e(charts.failed(row))}</span>')
    left, right = st.columns([1, 1.5], gap="medium")
    with left:
        st.html(f'<div class="an-facts">{status}<dl>' + "".join(f'<dt>{e(a)}</dt><dd>{e(b)}</dd>' for a, b in facts) + '</dl></div>')
        st.button("Open in Voyages", icon=":material/arrow_forward:", key="an_open", on_click=open_in_voyages, args=(row,))
    with right:
        heading("Revenue to contribution", help_text=CHART_HELP["an_waterfall"])
        waterfall = charts.style(cost_chart(row, dark), dark, 260).update_layout(title=None)
        st.plotly_chart(waterfall, width="stretch",
                        theme=None, key="an_waterfall", config=CONFIG)


def table(rows, period):
    slack_col = "Slack h" if laycan_display.unit() == "hours" else "Slack d"
    frame = pd.DataFrame([{
        "Vessel": r["vessel_id"], "Cargo": r["cargo_id"], "Lift t": r["selected_lift_tonnes"],
        "Status": "Feasible" if r["ranking_eligible"] else "Fails: " + charts.failed(r),
        "TCE $/day": r["tce_usd_per_day"], "Contribution $": r["voyage_contribution_usd"], "Stressed contribution $": r["stress_contribution_usd"], "Margin %": data.margin(r),
        "Revenue $": r["freight_revenue_usd"], "Hire $": r["hire_cost_usd"], "Bunkers $": r["bunker_cost_usd"],
        "Ports $": r["port_cost_usd"], "Commission $": r["commission_usd"], "Days": r["voyage_days"],
        "Ballast d": r["ballast_days"], slack_col: laycan_display.amount(r["laycan_slack_days"]), "Draft headroom m": r["limiting_draft_margin_m"],
        "DWT margin t": r["deadweight_margin_tonnes"]} for r in rows])
    whole = ["Stressed contribution $", "TCE $/day", "Contribution $", "Revenue $", "Hire $", "Bunkers $", "Ports $", "Commission $", "DWT margin t"]
    frame[whole] = frame[whole].round(0).astype("int64")
    money_col = lambda label: st.column_config.NumberColumn(label, format="localized")
    st.dataframe(frame, hide_index=True, width="stretch", height=min(38 * (len(frame) + 1) + 4, 480), key="an_table",
                 column_config={"Lift t": st.column_config.NumberColumn(format="localized"),
                                "TCE $/day": money_col("TCE $/day"), "Contribution $": money_col("Contribution $"),
                                "Revenue $": money_col("Revenue $"), "Hire $": money_col("Hire $"), "Bunkers $": money_col("Bunkers $"),
                                "Stressed contribution $": money_col("Stressed contribution $"),
                                "Ports $": money_col("Ports $"), "Commission $": money_col("Commission $"),
                                "Margin %": st.column_config.NumberColumn(format="%.1f%%"),
                                "Days": st.column_config.NumberColumn(format="%.1f"), "Ballast d": st.column_config.NumberColumn(format="%.1f"),
                                slack_col: st.column_config.NumberColumn(format="%+.1f"),
                                "Draft headroom m": st.column_config.NumberColumn(format="%.2f"),
                                "DWT margin t": st.column_config.NumberColumn(format="localized")})
    with st.container(horizontal=True, gap="small", key="an_exports"):
        st.download_button("Export CSV", frame.to_csv(index=False).encode("utf-8"), file_name=f"kingfish_pairings_{period or 'laycan'}.csv",
                           mime="text/csv", icon=":material/download:", key="an_csv", on_click="ignore")
        st.download_button("Inputs CSV", inputs_csv(), file_name="kingfish_inputs.csv", mime="text/csv",
                           icon=":material/download:", key="an_inputs_csv", on_click="ignore",
                           help="Market hire and freight in use, marked Default or Override")


def analytics_page(ranking_panel, basis, objective, on_objective_change):
    state = st.session_state
    period, dark = state.price_period, state.get("dark_mode", True)
    page_heading("Fleet analytics", f"Bunkers priced at {_month(period)}" if period else "Bunkers priced at each cargo's laycan month")
    filters(basis, on_objective_change)
    ranking_panel()
    selected_lift = state.selected_lift
    metric_label = OBJECTIVES[objective][1]
    vessels = [v for v in data.vessel_ids() if v in state.an_vessels]
    cargoes = [c for c in data.cargo_ids() if c in state.an_cargoes]
    if not vessels or not cargoes:
        st.info("Select at least one vessel and one cargo to compare.")
        return
    rows = data.grid(period, basis, vessels, cargoes, selected_lift=selected_lift,
                     selected_cargo=state.get("selected_cargo"), objective=objective)
    summary = data.summary(rows, objective)
    kpis(summary, period, objective)
    if state.get("an_show") == FEASIBLE_ONLY:
        rows = [row for row in rows if row["ranking_eligible"]]
        if not rows:
            st.info("No pairing passes every check at this lift basis. Turn off Feasible only to see which checks failed.")
            return
    focus_row = _focus(rows, summary["best"])
    focus = (focus_row["vessel_id"], focus_row["cargo_id"])
    shown_vessels = [v for v in vessels if any(r["vessel_id"] == v for r in rows)]
    shown_cargoes = [c for c in cargoes if any(r["cargo_id"] == c for r in rows)]
    basis_note = (f'{selected_lift:,.12g} t for {state.get("selected_cargo")}, best feasible lift for the others'
                  if basis == "selected" else data.BASES[basis].lower())

    with st.container(key="an_row1"):
        left, right = st.columns([1, 1.15], gap="small")
        with left, panel("an_heat", f"{metric_label} by vessel and cargo", tip_extra=f"Lift basis: {basis_note}."):
            st.plotly_chart(charts.heatmap(rows, shown_vessels, shown_cargoes, focus, dark, objective), width="stretch", theme=None, key="an_heatmap", config=CONFIG,
                            on_select=lambda: _on_pick("an_heatmap"), selection_mode="points")
            if not summary["feasible"]:
                st.caption(f"None of the {len(rows)} pairings passes every check at this lift basis. Hover a cross for the failed checks, or see All pairings below.")
            else:
                st.caption("Colour shows feasible results. Hover a cross for the failed checks. Click a cell to focus it. The blue outline marks the focus.")
        with right, panel("an_tce", "TCE against laycan slack"):
            st.plotly_chart(charts.scatter(rows, focus, dark), width="stretch", theme=None, key="an_scatter", config=CONFIG,
                            on_select=_on_pick, selection_mode="points")
    with st.container(key="an_row2"):
        left, right = st.columns(2, gap="small")
        with left, panel("an_costs", "Where the freight revenue goes"):
            st.plotly_chart(charts.cost_share(rows, dark), width="stretch", theme=None, key="an_cost_share", config=CONFIG)
        with right, panel("an_time", "Voyage time by stage"):
            st.plotly_chart(charts.stages(rows, dark), width="stretch", theme=None, key="an_stages", config=CONFIG)
    with st.container(key="an_row3"):
        left, right = st.columns([1.3, 1], gap="small")
        with left, panel("an_months", "Bunker-month sensitivity", tip_extra=f"Shows {metric_label.lower()} at fixed pairing lifts."):
            series = data.month_series(rows, objective)
            st.plotly_chart(charts.months(series, shown_cargoes, shown_vessels, focus, dark, objective), width="stretch", theme=None,
                            key="an_month_lines", config=CONFIG)
        cargo = data.all_cargoes()[focus[1]]
        with right, panel("an_lift", f"Lift sensitivity for {focus[1]}"):
            curves = {r["vessel_id"]: data.lift_curve(r["vessel_id"], focus[1], period,
                                                     selected_lift=r["selected_lift_tonnes"], objective=objective)
                      for r in rows if r["cargo_id"] == focus[1]}
            st.plotly_chart(charts.lift_sensitivity(curves, cargo, (*focus, focus_row["selected_lift_tonnes"]), dark, objective),
                            width="stretch", theme=None, key="an_lift_lines", config=CONFIG)
    with panel("an_focus", f"Focus: {focus[0]} → {focus[1]}", "click another bubble to change"):
        detail(focus_row, dark)
    with panel("an_data", "All pairings", f"{len(rows)} rows, sortable, same data as the charts"):
        table(rows, period)
