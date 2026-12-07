"""Analyst dashboards rendered inside assistant replies from engine evidence."""
from html import escape
import streamlit as st
from voyage import laycan_display
from voyage.analysis import analyst_facts, profit_tone, result_frame
from voyage.charts import earnings_chart, cost_chart, duration_chart
from voyage.fuel import shortage_message
from voyage.dashboard import help_icon
from voyage.decision import OBJECTIVES, TCE_GAP_NOTE


def open_in_voyages(row):
    """Answer action: show this comparison on the Voyages page."""
    st.session_state.update(page="Voyages", selected_vessel=row["vessel_id"], selected_cargo=row["cargo_id"],
                            selected_lift=float(row["selected_lift_tonnes"]), price_period=row.get("bunker_price_override", row["bunker_price_period"]),
                            voyage_port=None, voyage_query=None)


def ranking_caption(text, ranking):
    """Caption for a ranking; the TCE gap definition is a hover note, not visible text."""
    if ranking.get("objective") == "tce":
        st.html(f'<div class="ranking-caption">{escape(text)} {help_icon(TCE_GAP_NOTE)}</div>')
    else:
        st.caption(text)


def compact_evidence(output, key):
    """Show the selected objective and feasibility in the drawer or a ranking panel."""
    rows = output["rows"]
    lead = rows[0]
    ranking = output.get("ranking")
    objective = ranking["objective"] if ranking else "contribution"
    metric, label, _ = OBJECTIVES[objective]
    lead_eligible = lead.get("ranking_eligible", lead["feasible"])
    if ranking:
        if lead_eligible:
            st.html(f'<div class="report-head"><b>{escape(label)}: {escape(lead["vessel_id"])} / {escape(lead["cargo_id"])}</b>'
                    f'<span>{lead["selected_lift_tonnes"]:,.0f} t at {escape(lead["bunker_price_period"])} bunkers</span></div>')
            ranking_caption(ranking["status_display"], ranking)
        else:
            st.caption("No voyage passes the checks for this objective.")
        if objective == "stress_contribution":
            scenario = output["stress_scenario"]
            st.caption(f'Stress case: bunkers +{scenario["bunker_increase"]:.0%}, '
                       f'port charges +{scenario["port_cost_increase"]:.0%} and '
                       f'{scenario["idle_delay_days"]:g} extra idle days at loading')
    body = []
    for row in rows:
        eligible = row.get("ranking_eligible", row["feasible"])
        reasons = row["failed_checks"] or row.get("stress_failed_checks", [])
        note = "best" if row is lead and eligible else "feasible" if eligible else ", ".join(reasons)
        body.append(
            f'<tr class="{"lead" if row is lead and eligible else ""}"><td><b>{escape(row["vessel_id"])}</b>'
            f'<small>{row["selected_lift_tonnes"]:,.0f} t</small></td>'
            f'<td class="num {"neg" if row[metric] < 0 else ""}">&#36;{row[metric]:,.0f}</td>'
            f'<td class="num">{laycan_display.format_slack(row["laycan_slack_days"])}</td><td>{escape(note)}</td></tr>'
        )
    st.html(f'<table class="answer-table"><thead><tr><th>Vessel</th><th class="num">{escape(label)}</th>'
            f'<th class="num">Slack</th><th>Note</th></tr></thead><tbody>{"".join(body)}</tbody></table>')
    with st.container(key=f"answer_{key}"):
        st.button("Open in Voyages", icon=":material/arrow_forward:", key=key, on_click=open_in_voyages, args=(lead,))
        st.caption(f'Voyage engine: {lead["cargo_id"]} at {lead["selected_lift_tonnes"]:,.0f} t with {lead["bunker_price_period"]} bunkers')


def pairing_evidence(output, key):
    """/compare for vessels across cargoes: one row per vessel and cargo pairing, best feasible first."""
    rows = output["rows"]
    lead = next((r for r in rows if r["feasible"]), None)
    body = "".join(
        f'<tr class="{"lead" if r is lead else ""}"><td><b>{escape(r["vessel_id"])}</b></td><td>{escape(r["cargo_id"])}<small>{r["selected_lift_tonnes"]:,.0f} t</small></td>'
        f'<td class="num {"neg" if r["tce_usd_per_day"] < 0 else ""}">${r["tce_usd_per_day"]:,.0f}</td>'
        f'<td class="num {"neg" if r["voyage_contribution_usd"] < 0 else ""}">${r["voyage_contribution_usd"]:,.0f}</td>'
        f'<td class="num">{laycan_display.format_slack(r["laycan_slack_days"])}</td>'
        f'<td>{"best" if r is lead else "feasible" if r["feasible"] else escape(", ".join(r["failed_checks"]))}</td></tr>'
        for r in rows)
    st.html(f'<table class="answer-table"><thead><tr><th>Vessel</th><th>Cargo</th><th class="num">TCE/day</th>'
            f'<th class="num">Contribution</th><th class="num">Slack</th><th>Note</th></tr></thead><tbody>{body}</tbody></table>')
    with st.container(key=f"answer_{key}"):
        if lead:
            st.button("Open in Voyages", icon=":material/arrow_forward:", key=key, on_click=open_in_voyages, args=(lead,))
        months = ", ".join(sorted({row["bunker_price_period"] for row in rows}))
        st.caption(f'Voyage engine: contract quantities unless a lift was given, with {months} bunkers')


def apply_replacement(vessel_id, cargo_id):
    """Answer action: put the vessel on the cargo in the session plan; the rest is re-planned."""
    from voyage.plan_session import apply_plan_actions
    try:
        result = apply_plan_actions([dict(action="pin", vessel_id=vessel_id, cargo_id=cargo_id)])
    except ValueError as exc:
        reply = f"Plan unchanged. {exc}"
    else:
        reply = (f'{vessel_id} now carries {cargo_id}; the rest of the fleet was re-planned around it. '
                 f'Overview covers {result["covered"]} of {result["commitments"]} committed cargoes. '
                 f'Portfolio contribution after hire is \\${result["contribution"]:,.0f}.')
    st.session_state.messages.append({"role": "assistant", "content": reply, "evidence": []})


def replacement_evidence(output, key):
    """plan_replacements: vessels that can take a cargo over in the current plan, each with an apply button."""
    from voyage.plan import _active_assignment
    from voyage.plan_session import active_controls, active_period
    options, cargo = output.get("replacements", []), output["cargo_id"]
    if not options:
        return
    def moves(option):
        text = ", ".join(f'{m["vessel_id"]} → {m["to"]}' if m["to"] else f'{m["vessel_id"]} idle'
                         for m in option["moves"])
        dropped = ", ".join(option.get("left_unassigned", []))
        text = "; ".join(filter(None, [text, dropped and f"{dropped} unassigned"]))
        return text or "no other change"
    body = "".join(
        f'<tr class="{"lead" if i == 0 else ""}"><td><b>{escape(o["vessel_id"])}</b></td>'
        f'<td class="num">{laycan_display.format_slack(o["laycan_slack_days"])}</td>'
        f'<td class="num">'
        f'{"−" if o["contribution_change_usd"] < 0 else "+"}&#36;{abs(o["contribution_change_usd"]):,.0f}</td>'
        f'<td>{escape(moves(o))}</td></tr>' for i, o in enumerate(options))
    st.html(f'<table class="answer-table"><thead><tr><th>Vessel</th><th class="num">Slack</th>'
            f'<th class="num">Plan change</th><th>Re-planned</th></tr></thead><tbody>{body}</tbody></table>')
    current = _active_assignment(active_period(), active_controls())[1]
    with st.container(key=f"answer_{key}", horizontal=True, gap="small"):
        for option in options[:3]:
            vessel = option["vessel_id"]
            if current.get(vessel) == cargo:
                st.html(f'<span class="answer-applied">{escape(vessel)} is on {escape(cargo)}</span>')
            else:
                st.button(f"Use {vessel}", icon=":material/swap_horiz:", key=f"{key}_{vessel}",
                          on_click=apply_replacement, args=(vessel, cargo))
    st.caption(f'Voyage engine: {output["period"]} prices, plan change against the plan when asked')


def render_evidence(evidence, key_prefix="analysis", compact=False):
    for idx, item in enumerate(evidence):
        output = item["result"]
        if item.get("tool") == "plan_replacements" and "replacements" in output:
            replacement_evidence(output, f"{key_prefix}_{idx}_use")
            continue
        if item.get("tool") == "read_kingfish_guide" and "sections" in output:
            with st.expander("Operator guide excerpts"):
                for title, body in output["sections"].items():
                    st.markdown(f"**{title}**\n\n{body}")
            continue
        if item.get("tool") == "compare_cargoes" and output.get("rows"):
            pairing_evidence(output, f"{key_prefix}_{idx}_open")
            continue
        if "error" in output:
            st.warning(output["error"])
        if output.get("rows") and compact:
            compact_evidence(output, f"{key_prefix}_{idx}_open")
            continue
        if output.get("rows"):
            rows = output["rows"]
            ranking = output.get("ranking")
            facts = output.get("analysis") or analyst_facts(rows, ranking)
            focus = next(r for r in rows if r["vessel_id"] == facts["focus_vessel"])
            dark = st.session_state.get("dark_mode", True)
            colour, _ = profit_tone(facts["focus_margin_pct"], dark)
            label = "Highest contribution" if len(rows) > 1 and focus["feasible"] else "Voyage analysis"
            if ranking and ranking["winner"]:
                label = ranking["label"]
                note = ranking["status_display"]
                if ranking["runner_up"]:
                    note += f'. {ranking["unit"]} {ranking["difference"]:,.0f} ahead of {ranking["runner_up"]}'
                ranking_caption(note, ranking)
            if not facts["feasible_count"]:
                st.warning("No option passes the feasibility checks for this ranking. Figures below are hypothetical.")
            if not focus["fuel_pass"]:
                st.info("Replenishment plan required. " + shortage_message(focus))
            for warning in focus['warnings']:
                st.info(warning)
            margin = f'{facts["focus_margin_pct"]:.1f}%' if facts["focus_margin_pct"] is not None else "—"
            st.html(f'<div class="report-head"><b>{escape(label)}: {escape(focus["vessel_id"])} / {escape(focus["cargo_id"])}</b>'
                    f'<span>{focus["selected_lift_tonnes"]:,.0f} t at {escape(focus["bunker_price_period"])} bunkers</span></div>'
                    f'<div class="report-metrics"><div><small>Contribution</small><strong style="color:{colour}">${focus["voyage_contribution_usd"]:,.0f}</strong></div>'
                    f'<div><small>Profit margin</small><strong style="color:{colour}">{margin}</strong></div>'
                    f'<div><small>Feasible options</small><strong>{facts["feasible_count"]} / {facts["evaluated_count"]}</strong></div></div>')
            if ranking and ranking["objective"] == "stress_contribution":
                scenario = output["stress_scenario"]
                st.caption(f'Stress case: bunkers +{scenario["bunker_increase"]:.0%}, '
                           f'port charges +{scenario["port_cost_increase"]:.0%} and '
                           f'{scenario["idle_delay_days"]:g} extra idle days at loading')
            tabs = st.tabs(["Earnings", "Cost drivers", "Voyage time"])
            config = {"displaylogo": False, "displayModeBar": "hover", "scrollZoom": False}
            prefix = f"{key_prefix}_{idx}"
            with tabs[0]:
                if facts["feasible_count"]:
                    st.plotly_chart(earnings_chart(rows, dark).update_layout(hovermode=False), width="stretch", theme=None, key=prefix+"_earnings", config=config)
                    st.caption("Base-case contribution after hire. Voyage durations differ.")
                else:
                    st.info("Earnings ranking unavailable: all options fail feasibility checks.")
            with tabs[1]:
                st.plotly_chart(cost_chart(focus, dark).update_layout(hovermode=False), width="stretch", theme=None, key=prefix+"_costs", config=config)
                st.caption("Revenue less commission, bunkers, port charges and hire. Canal cost assumed zero.")
            with tabs[2]:
                st.plotly_chart(duration_chart(rows, dark).update_layout(hovermode=False), width="stretch", theme=None, key=prefix+"_duration", config=config)
                st.caption("All evaluated options; check feasibility before selecting a vessel.")
            with st.expander("Comparison table"):
                frame = result_frame(rows)
                frame["Status"] = ["Feasible" if r.get("ranking_eligible", r["feasible"]) else
                                   ", ".join(r["failed_checks"] or r.get("stress_failed_checks", [])) for r in rows]
                frame = frame.rename(columns={"vessel_id":"Vessel", "voyage_days":"Days", "tce_usd_per_day":"TCE / day", "voyage_contribution_usd":"Contribution", "profit_margin_pct":"Margin %"})
                columns = ["Vessel", "Status", "Days", "TCE / day", "Contribution", "Margin %"]
                if ranking:
                    frame = frame.rename(columns={"selected_lift_tonnes": "Lift (t)", "stress_contribution_usd": "Stressed contribution"})
                    columns = ["Vessel", "Lift (t)", *columns[1:], "Stressed contribution"]
                st.html('<div class="table-wrap">' + frame[columns].to_html(index=False, escape=True, float_format=lambda x:f"{x:,.2f}", classes="ocean-table", border=0) + '</div>')
        with st.expander("Calculation details"):
            st.json(output)
