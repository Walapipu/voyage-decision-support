"""Overview page: plan, route map, fleet timeline, next availability and the Shippy drawer.

Every figure comes from voyage.plan, which is built from the voyage engine."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path

import streamlit as st
from voyage import laycan_display

from voyage.map_view import _coordinates, _draw, locations
from voyage.analytics_charts import CHECKS
from voyage.data import load_tables
from voyage.plan import (TIGHT_SLACK_DAYS, alternatives, build_plan, plan_voyage,
                         set_charter_policy, unassigned_cargo, what_if, why_not)
from voyage.market import all_vessels
from voyage.plan_insight import (NOTES_KEY, assignment, changed_from_recommendation, describe, note_status,
                                 recommended_assignment, save_note, switch_candidates)
from voyage.plan_session import active_controls, apply_plan_action

STAGE_NAMES = {"ballast": "Ballast", "wait": "Wait", "load": "Load", "laden": "Laden", "discharge": "Discharge"}
RULE_LABELS = {
    "any": "Any cargo",
    "committed": "Committed cargo only",
    "market": "Market cargo only",
    "idle": "Keep idle",
}
_EDITOR = st.components.v2.component(
    "overview_plan_editor",
    js=Path(__file__).with_name("plan_editor.js").read_text(encoding="utf8"),
    isolate_styles=False,
)
_EDITOR_CSS = Path(__file__).with_name("plan_editor.css")


def e(value):
    return escape(str(value))


def money(value):
    return f"${value / 1e6:,.2f}M" if abs(value) >= 1e6 else f"${value:,.0f}"


def day(moment):
    return f"{moment:%d %b}"


def signed(value):
    return ("−" if value < 0 else "+") + money(abs(value))


def check_names(reasons):
    return ", ".join(CHECKS.get(r, r) for r in reasons)


def focus_voyage(plan, default=True):
    """The plan row in focus: one picked on this page, else the top-bar selection if it is planned,
    else (with default) the first voyage, so the map opens on one route. After the user clears a
    focus the whole plan is shown instead."""
    state = st.session_state
    picked = state.get("plan_focus")
    if picked:
        voyage = plan_voyage(plan, picked[0])
        if voyage and voyage["cargo_id"] == picked[1]:
            return voyage
    voyage = plan_voyage(plan, state.get("selected_vessel"))
    if voyage and voyage["cargo_id"] == state.get("selected_cargo"):
        return voyage
    if default and not state.get("plan_whole") and plan["voyages"]:
        return plan["voyages"][0]
    return None


def focus_row(vessel_id, cargo_id, lift):
    """Clicking a plan row focuses that voyage and makes it the top-bar selection, so the other
    pages open on it; clicking it again returns to the whole plan."""
    state = st.session_state
    current = state.get("plan_focus") or (state.get("selected_vessel"), state.get("selected_cargo"))
    if tuple(current) == (vessel_id, cargo_id):
        state.plan_focus = None
        state.plan_whole = True  # the user chose the whole plan: no default focus
        if (state.get("selected_vessel"), state.get("selected_cargo")) == (vessel_id, cargo_id):
            state.selected_vessel = state.selected_cargo = state.selected_lift = None
        state.map_view = "All voyages"
        return
    state.plan_focus = (vessel_id, cargo_id)
    state.plan_whole = False
    state.selected_vessel, state.selected_cargo, state.selected_lift = vessel_id, cargo_id, lift
    if state.get("an_cargoes") is not None and cargo_id not in state.an_cargoes:
        state.an_cargoes = [*state.an_cargoes, cargo_id]  # Analytics opens with this cargo shown
    state.voyage_port = state.voyage_query = None
    state.map_view = "Selected"


def header(plan, pricing_control):
    with st.container(key="overview_head"):
        title, label, pricing, ask = st.columns([1, .08, .16, .14], vertical_alignment="center", gap="small")
        if plan is None:
            title.html('<div class="overview-title"><h1>Overview</h1></div>')
        else:
            stamp = plan["computed"].astimezone(timezone.utc).strftime("%d %b, %H:%M UTC")
            prices = (datetime.strptime(plan["period"], "%Y-%m").strftime("%b %Y") if plan["period"] else "laycan-month") + " prices"
            name = "Full plan infeasible" if plan["uncovered"] else "Recommended Plan"
            title.html(f'<div class="overview-title"><h1>{name}</h1><span class="computed">'
                       f'Computed {e(stamp)}<br>{e(prices)}</span></div>')
        label.html('<span class="pricing-label">Pricing</span>')
        with pricing:
            pricing_control()
        if plan is None:
            return
        ask.html('<button type="button" class="ask-shippy" data-shippy-open aria-haspopup="dialog">'
                 '<span class="lucide icon-message-circle" aria-hidden="true"></span>Ask Shippy</button>')


def kpis(plan):
    tightest = plan["tightest"]
    avg, fivetc = plan["avg_tce"], plan["fivetc"]
    premium = 100 * (avg - fivetc) / fivetc if avg is not None and fivetc else None
    vs = f'vs 5TC {money(fivetc)}\n{premium:+.0f}%' if premium is not None else "5TC not supplied" if plan["period"] else ""
    tce_tip = "Select a curve month for 5TC" if not vs else ""
    covered = plan["committed"] - len(plan["uncovered"])
    month = datetime.strptime(plan["period"], "%Y-%m").strftime("%b %Y") if plan["period"] else "Laycan month"
    count = len(plan["voyages"])
    chartered_committed = sum(not v["owned"] and not v["market_cargo"] for v in plan["voyages"])
    coverage = (f'{covered - chartered_committed} owned\n{chartered_committed} chartered in' if not plan["uncovered"]
                else "Best partial plan\nUncovered: " + ", ".join(plan["uncovered"]))
    slack_value, pairing, slack_tone, slack_tip = "—", "No voyages", "", ""
    if tightest:
        days = tightest["slack"]
        slack_value, slack_tone = laycan_display.kpi(days)
        threshold = f"{laycan_display.amount(TIGHT_SLACK_DAYS):g} {laycan_display.unit()}"
        pairing = f'{tightest["vessel_id"]} → {tightest["cargo_id"]}'
        slack_tip = (f"Time from arrival at the loading port to laycan close. Under {threshold} leaves a tight "
                     f"arrival buffer. Exactly {threshold} is the warning threshold. Negative slack misses laycan.")

    def card(label, value, note_html, tone="", tip=""):
        attrs = (f' tabindex="0" role="group" aria-label="{e(label)}" aria-description="{e(tip)}" data-tip="{e(tip)}"'
                 if tip else "")
        note = f"<small>{note_html}</small>" if note_html else ""
        return (f'<div class="kpi {tone}"{attrs}><h4>{e(label)}</h4><div class="kpi-reading">'
                f'<strong>{e(value)}</strong>{note}</div></div>')

    tiles = [
        (f'<div class="kpi lead"><div class="portfolio-amount"><h4>Portfolio contribution after hire</h4>'
         f'<strong>${plan["contribution"]:,.0f}</strong></div><small><b class="voyage-count">{count}</b> '
         f'{"voyage" if count == 1 else "voyages"}</small></div>'),
        card("Avg TCE", money(avg) if avg is not None else "—", e(vs),
             "" if premium is None else "good-note" if premium > 0 else "bad-note", tce_tip),
        card("Committed cargoes covered", f"{covered} of {plan['committed']}", e(coverage),
             "good-note" if not plan["uncovered"] else "warn"),
        card("Bunker cost", f'${plan["bunker_cost"]:,.0f}', e(f"VLSFO and MGO\n{month} curve")),
        card("Tightest laycan slack", slack_value, e(pairing), slack_tone, slack_tip),
    ]
    st.html('<div class="kpi-grid">' + "".join(tiles) + "</div>")


def _status(voyage):
    tags = []
    if voyage["draft_limited"]:
        tags.append('<span class="tag warn">Draft at limit</span>')
    tags.append(f'<span class="tag {"warn" if voyage["tight"] else "good"}">{laycan_display.format_slack(voyage["slack"])} slack</span>')
    return "".join(tags)


def _plan_action():
    state = st.session_state
    payload = state.overview_plan_editor.action
    if not isinstance(payload, dict):
        return
    action = payload.get("action")
    if action == "note":
        _note_action(payload.get("vessel_id"), payload.get("text"))
        return
    if action not in {"pin", "swap", "rule", "unpin", "charter_rule", "reset"}:
        return
    try:
        result = apply_plan_action(action, payload.get("vessel_id"), cargo_id=payload.get("cargo_id"),
                                   other_vessel=payload.get("other_vessel"), rule=payload.get("rule"))
    except ValueError as exc:
        state.overview_plan_feedback = (False, str(exc))
    else:
        state.overview_plan_feedback = (True, result["message"])


def _note_action(vessel_id, text):
    """Record, replace or clear the trader's reason for a changed assignment (Round 2, answer 2).
    Notes live in session state under plan_notes; the plan itself is not edited."""
    state = st.session_state
    if vessel_id not in all_vessels():
        state.overview_plan_feedback = (False, "Choose a vessel from the plan.")
        return
    period = state.get("price_period")
    notes = dict(state.get(NOTES_KEY) or {})
    try:
        current = assignment(build_plan(period, controls=active_controls()))
        message = save_note(notes, vessel_id, text, current, recommended_assignment(period))
    except ValueError as exc:
        state.overview_plan_feedback = (False, str(exc))
        return
    state[NOTES_KEY] = notes
    state.overview_plan_feedback = (True, message)


def _reason_marker(vessel, notes, current, original):
    note = notes.get(vessel)
    status = note_status(note, vessel, current, original)
    if not status:
        return ""
    if status == "applies":
        tip, label = f"Reason: {note['text']}", "Reason noted"
    else:
        saved = note["cargo"] or "idle"
        tip = (f"Recorded when {vessel} carried {saved}. Its assignment has changed since, so this reason "
               f"no longer applies. Reason: {note['text']}")
        label = "Old reason"
    return (f'<small class="plan-reason{" stale" if status == "stale" else ""}" tabindex="0" '
            f'data-tip="{e(tip)}" aria-description="{e(tip)}">{label}</small>')


def _switch_orb(candidate):
    """Pulsing dot at the row's top-left corner; it reveals the vessel the voyage could switch to."""
    if not candidate:
        return ""
    label, tip, aria = describe(candidate)
    chip = f'plan-switch-{candidate["vessel_id"]}'
    return (f'<button type="button" class="plan-switch-orb" aria-expanded="false" aria-controls="{e(chip)}" '
            f'aria-label="{e(aria)}"></button>'
            f'<span class="plan-switch-chip" id="{e(chip)}" tabindex="0" hidden data-tip="{e(tip)}" '
            f'aria-description="{e(tip)}"><i class="lucide icon-swap" aria-hidden="true"></i>{e(label)}</span>')


def _row_actions(vessel):
    return (f'<button type="button" class="plan-row-actions" data-plan-actions="{e(vessel)}" '
            f'aria-label="Actions for {e(vessel)}" aria-expanded="false" disabled>'
            '<span aria-hidden="true">⋯</span></button>')


def _plan_editor(plan, controls, tables, original, notes):
    assigned = {row["vessel_id"]: row["cargo_id"] for row in plan["voyages"]}
    rules = dict(controls.rules)
    pins = dict(controls.pins)
    owned = {row["vessel_id"] for row in tables["managed_vessels"]}
    vessels = list(assigned)
    vessels.extend(row["vessel_id"] for row in tables["managed_vessels"] + tables["market_vessels"]
                   if row["vessel_id"] not in assigned)
    cargoes = list(assigned.values()) + plan["unassigned"]
    # Replacement supersedes the affected pins, and the current diagram guarantees no
    # remaining pin conflicts with either leg of a move or swap.
    rules_only = replace(controls, pins=())
    blocked = {v: {c: check_names(reasons) for c in cargoes
                   if (reasons := why_not(v, c, plan["period"], controls=rules_only))}
               for v in vessels}
    st.html(_EDITOR_CSS)
    _EDITOR(
        key="overview_plan_editor",
        data={
            "vessels": [{"id": v, "cargo": assigned.get(v), "owned": v in owned,
                         "rule": rules.get(v, "any"), "pinned": v in pins,
                         "changed": changed_from_recommendation(v, assigned, original),
                         "original": original.get(v), "note": (notes.get(v) or {}).get("text", "")}
                        for v in vessels],
            "unassigned": plan["unassigned"],
            "rules": RULE_LABELS,
            "charterRule": controls.charter_rule,
            "blocked": blocked,
        },
        on_action_change=_plan_action,
    )


def plan_table(plan, focus, chosen=None):
    """chosen is the focus the user picked; focus may also be the default first voyage."""
    with st.container(key="plan_panel"):
        title, switch, note = st.columns([.3, .5, 1], vertical_alignment="center", gap="small")
        title.html('<div class="panel-head"><h3>The plan</h3></div>')
        with switch:
            view = st.segmented_control("Plan view", ["Plan", "Alternatives", "Unassigned"], key="plan_view",
                                        format_func=lambda v: f"Unassigned ({len(plan['unassigned'])})" if v == "Unassigned" else v,
                                        default="Plan", label_visibility="collapsed", required=True)
        if view == "Unassigned":
            unassigned_view(plan)
            return
        if view == "Alternatives":
            alternatives_view(plan, chosen, note)
            return
        controls = active_controls()
        tables = load_tables()
        rules, pins = dict(controls.rules), dict(controls.pins)
        current, original = assignment(plan), recommended_assignment(plan["period"])
        notes = st.session_state.get(NOTES_KEY) or {}
        candidates = switch_candidates(plan["period"], controls)
        feedback = st.session_state.pop("overview_plan_feedback", None)
        if feedback:
            ok, message = feedback
            note.html(f'<div class="panel-head plan-note" role="{"status" if ok else "alert"}">'
                      f'<small>{e(message)}</small></div>')
        else:
            note.html('<div class="panel-head plan-note"><small>Select a row to focus. Right-click or use ⋯ to edit.</small></div>')
        with st.container(key="plan_scroll"):
            st.html('<div class="plan-grid plan-head plan-edit-row"><span>Vessel</span><span>Cargo</span><span>Route</span>'
                    '<span class="num">TCE /day</span><span class="num">Contribution</span><span class="num">Status</span>'
                    '<span aria-hidden="true"></span></div>')
            for v in plan["voyages"]:
                vessel = v["vessel_id"]
                picked = focus is not None and focus["vessel_id"] == v["vessel_id"]
                applied = "Assignment pinned" if vessel in pins else RULE_LABELS.get(rules.get(vessel))
                control = f'<small class="plan-edit-control">{e(applied)}</small>' if applied else ""
                with st.container(key=f"plan_row_{vessel}"):
                    st.html(f'<div class="plan-grid plan-row{" picked" if picked else ""} plan-edit-row" data-plan-vessel="{e(vessel)}">'
                            f'{_switch_orb(candidates.get(vessel))}<span class="cell"><b>{e(v["vessel_id"])}</b>{"" if v["owned"] else "<small>Hired</small>"}</span>'
                            f'<span class="cell"><span class="code">{e(v["cargo_id"])}</span>{"<small>Spot</small>" if v["market_cargo"] else ""}</span>'
                            f'<span class="route">{e(v["route"])}<small>{v["lift"]:,.0f} t</small></span>'
                            f'<span class="num">${v["tce"]:,.0f}</span><span class="num">${v["contribution"]:,.0f}</span>'
                            f'<span class="status">{_status(v)}{control}{_reason_marker(vessel, notes, current, original)}</span>'
                            f'{_row_actions(vessel)}</div>')
                    st.button(f'{"Clear" if chosen and chosen is v else "Focus"} {v["vessel_id"]} → {v["cargo_id"]}', key=f"plan_pick_{v['vessel_id']}",
                              on_click=focus_row, args=(v["vessel_id"], v["cargo_id"], v["lift"]))
            if not plan["voyages"]:
                st.caption("No feasible voyage at this pricing month")
            assigned = {v["vessel_id"] for v in plan["voyages"]}
            idle = ((row["vessel_id"], label) for label, rows in
                    (("Owned", tables["managed_vessels"]), ("Market", tables["market_vessels"]))
                    for row in rows if row["vessel_id"] not in assigned
                    and (label == "Owned" or row["vessel_id"] in rules or row["vessel_id"] in pins))
            for vessel, label in idle:
                status = "Pinned idle" if vessel in pins else RULE_LABELS.get(rules.get(vessel), "Unassigned")
                st.html(f'<div class="plan-grid plan-row plan-edit-row" data-plan-vessel="{e(vessel)}">'
                        f'<span class="cell"><b>{e(vessel)}</b><small>{label}</small></span><span>—</span>'
                        f'<span class="route">{e(status)}</span><span></span><span></span>'
                        f'<span class="status">{_reason_marker(vessel, notes, current, original)}</span>'
                        f'{_row_actions(vessel)}</div>')
            _plan_editor(plan, controls, tables, original, notes)


def route_map(plan, focus, ports):
    where = locations()
    with st.container(key="map_panel"):
        # The view switch floats over the map's top-right corner; the map fills the panel.
        st.segmented_control("Map view", ["Selected", "All voyages"], key="map_view",
                             label_visibility="collapsed", required=True)
        shown = plan["voyages"]
        if st.session_state.get("map_view") == "Selected" and focus:
            shown = [focus]
        points, legs = [], []
        for v in sorted(shown, key=lambda v: v is focus):
            dim = focus is not None and v is not focus
            origin, load, discharge = (_coordinates(code, where) for code in (v["origin_port"], v["load_port"], v["discharge_port"]))
            legs.append({"from": origin, "to": load, "kind": "ballast-dim" if dim else "ballast"})
            legs.append({"from": load, "to": discharge, "kind": "laden-dim" if dim else "laden"})
            label = not dim
            points += [
                {"name": v["vessel_id"], "coordinates": origin, "kind": "other" if dim else "vessel", "permanent": label, "direction": "left"},
                {"name": ports[v["load_port"]]["port_name"], "coordinates": load, "kind": "load", "permanent": label and focus is not None, "direction": "top"},
                {"name": ports[v["discharge_port"]]["port_name"], "coordinates": discharge, "kind": "discharge", "permanent": label and focus is not None, "direction": "right"}]
        legend = [{"label": "Ballast", "kind": "ballast"}, {"label": "Laden", "kind": "laden"}]
        _draw(points, legs, legend if legs else (), height=320,
              alt="Map of " + (f'{focus["vessel_id"]} ballast and laden legs' if len(shown) == 1 and focus else f"{len(shown)} planned voyages"))


def _axis(plan):
    starts = [v["start"] for v in plan["voyages"]]
    ends = [max(v["end"], v["laycan"][1]) for v in plan["voyages"]]
    first = min(starts).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    last = max(ends) + timedelta(days=2)
    return first, last


def fleet_timeline(plan, focus):
    with st.container(key="timeline_panel_home"):
        st.html(f'<div class="panel-head"><h3>Fleet timeline</h3><div class="stage-key">'
                + "".join(f'<small><i class="seg-{k}"></i>{n}</small>' for k, n in STAGE_NAMES.items())
                + '<small><i class="laycan-key"></i>Laycan</small></div></div>')
        if not plan["voyages"]:
            st.caption("No planned voyages")
            return
        first, last = _axis(plan)
        span = (last - first).total_seconds()
        at = lambda moment: 100 * (moment - first).total_seconds() / span
        ticks, mark = [], first
        while mark < last:
            mid = ' class="mid"' if mark.day == 15 else ""  # mid-month labels drop out on narrow screens
            ticks.append(f'<span{mid} style="left:{at(mark):.2f}%">{mark.day} {mark:%b}</span>')
            mark = mark.replace(day=15) if mark.day == 1 else (mark.replace(day=1) + timedelta(days=32)).replace(day=1)
        rows = []
        for v in plan["voyages"]:
            cursor, segments = v["start"], []
            for stage, days in v["days"].items():
                if days <= 0:
                    continue
                end = cursor + timedelta(days=days)
                segments.append(f'<i class="seg seg-{stage}" style="left:{at(cursor):.2f}%;width:{at(end) - at(cursor):.2f}%"></i>')
                cursor = end
            opens, closes = v["laycan"]
            picked = focus is not None and focus["vessel_id"] == v["vessel_id"]
            label = (f'{v["vessel_id"]} → {v["cargo_id"]}: available {day(v["start"])}, laycan {day(opens)} to {day(closes)}, '
                     f'free {day(v["end"])}, {laycan_display.format_slack(v["slack"])} slack')
            rows.append(f'<div class="tl-row{" picked" if picked else ""}" role="img" aria-label="{e(label)}">'
                        f'<b>{e(v["vessel_id"])} <span>→ {e(v["cargo_id"])}</span></b>'
                        f'<div class="tl-track"><i class="tl-start" style="left:{at(v["start"]):.2f}%"></i>{"".join(segments)}'
                        f'<i class="tl-laycan" style="left:{at(opens):.2f}%;width:{at(closes) - at(opens):.2f}%"></i></div>'
                        f'<em class="{"warn" if v["tight"] else "good"}">{laycan_display.format_slack(v["slack"])}</em></div>')
        st.html(f'<div class="tl"><div class="tl-axis"><b>Vessel → cargo</b><div>{"".join(ticks)}</div><em>Slack</em></div>'
                f'<div class="tl-body">{"".join(rows)}</div></div>')


def _availability(plan):
    groups = []
    for title, rows, date_key in (("Owned fleet", plan["availability"], "free"),
                                  ("Chartered redelivery", plan["chartered"], "redelivery")):
        items = []
        for row in rows:
            rate = f'<small>{money(row["hire"])}/day</small>' if "hire" in row else ""
            items.append(f'<tr><td><time>{day(row[date_key])}</time></td><th scope="row">{e(row["vessel_id"])}</th>'
                         f'<td>{e(row["port"])}</td><td>{e(row["after"] or "Not in plan")}{rate}</td></tr>')
        if not items and date_key == "redelivery":
            items.append('<tr><td colspan="4">No chartered vessels in this plan.</td></tr>')
        groups.append(f'<tbody><tr><th colspan="4" scope="rowgroup">{title}</th></tr>{"".join(items)}</tbody>')
    return ('<div class="avail"><table class="availability-table" aria-label="Next availability"><thead><tr>'
            '<th scope="col">Date</th><th scope="col">Vessel</th><th scope="col">Location</th>'
            '<th scope="col">After</th></tr></thead>' + "".join(groups) + '</table></div>')


def _moves(changes):
    return ", ".join(f'{c["vessel_id"]} {"idle" if c["to"] is None else "→ " + c["to"]}' for c in changes)


def _failed_at_minimum(row, ports):
    reasons = []
    for check in row["failed_checks"]:
        if check == "port_draft":
            for port in row["port_draft_checks"]:
                if not port["passes"]:
                    allowed = port["limit_m"] - port["required_margin_m"]
                    reasons.append(f'{port["port_role"]} at {ports[port["port_code"]]} allows {allowed:.2f} m, '
                                   f'modelled draft {row["estimated_sailing_draft_m"]:.3f} m')
        elif check == "laycan":
            reasons.append(f'arrives {laycan_display.format_slack(-row["laycan_slack_days"])} after laycan closes')
        else:
            reasons.append(CHECKS.get(check, check))
    return f'{row["vessel_id"]} — ' + ", ".join(reasons)


def unassigned_view(plan):
    ports = {p["port_code"]: p["port_name"] for p in load_tables()["ports"]}
    covered = plan["committed"] - len(plan["uncovered"])
    with st.container(key="unassigned_scroll"):
        if plan["uncovered"]:
            st.warning(f"Best partial plan covers {covered} of {plan['committed']} commitments. "
                       f"Uncovered: {', '.join(plan['uncovered'])}.")
        if not plan["unassigned"]:
            st.caption("Every cargo has an assigned vessel.")
        for cargo in sorted(plan["unassigned"], key=lambda c: c not in plan["uncovered"]):
            committed = cargo in plan["uncovered"]
            evidence = unassigned_cargo(plan["period"], cargo, controls=active_controls())
            best = evidence["best"]
            label = "Uncovered commitment" if committed else "Market cargo"
            if best:
                count, total = best["score"]
                delta = total - plan["contribution"]
                if count < covered:
                    reason = f"Taking it reduces coverage to {count} of {plan['committed']}"
                elif abs(delta) < .005:
                    reason = "An alternative plan ties at the same coverage"
                else:
                    reason = f"Taking it costs the fleet ${-delta:,.0f} at the same coverage"
            else:
                reason = "No eligible vessel at the minimum lift"
            with st.expander(f"{cargo} ({label}) — {reason}", expanded=committed):
                if best:
                    row = best["row"]
                    st.markdown(f"In the best plan including {cargo}, {best['vessel']} carries {row['selected_lift_tonnes']:,.0f} t "
                                rf"for \${row['voyage_contribution_usd']:,.0f} after hire. Fleet contribution is \${total:,.0f}.")
                    dropped = [v["cargo_id"] for v in plan["voyages"] if v["cargo_id"] not in best["assignment"].values()]
                    if dropped:
                        st.write("Cargoes displaced: " + ", ".join(dropped) + ".")
                else:
                    st.write(f"All {len(evidence['rejected'])} managed and market vessels were checked at the contract minimum of "
                             f"{evidence['minimum']:,.0f} t. No smaller lift is permitted.")
                if committed:
                    recovery = evidence["recovery"]
                    if recovery:
                        row = recovery["row"]
                        arrival = datetime.fromisoformat(row["arrival_at_load_utc"])
                        # Round up so the published closing time is actually sufficient.
                        close = (arrival + timedelta(minutes=1)).replace(second=0, microsecond=0) if arrival.second or arrival.microsecond else arrival
                        st.write(f"If the laycan close moves to {close:%d %b %Y %H:%M} UTC, "
                                 f"{row['vessel_id']} can carry {evidence['minimum']:,.0f} t. "
                                 f"The fleet could cover {recovery['covered']} of {plan['committed']} commitments.")
                    else:
                        st.write("Extending this cargo’s laycan close alone cannot increase fleet coverage with the current vessels and lift limits.")
                for row in evidence["rejected"]:
                    st.caption(_failed_at_minimum(row, ports))


def _option(label, result):
    if not result["feasible"]:
        return f'<li class="off"><b>{e(label)}</b><span>Fails {e(check_names(result["reasons"]))}</span><em>—</em></li>'
    detail = _moves(result["changes"]) or "No other changes"
    if not result["covers_all"]:
        detail = f'{result["covered"]} of {result["committed"]} commitments covered. {detail}'
    tone = "bad" if result["delta"] < -0.5 else ""
    return f'<li><b>{e(label)}</b><span>{e(detail)}</span><em class="{tone}">{e(signed(result["delta"]))}</em></li>'


def _focused_options(plan, focus):
    """Every other use of the focused vessel and every other vessel for its cargo, each re-planned in full."""
    tables, period = load_tables(), plan["period"]
    controls = active_controls()
    cargoes = [c["cargo_id"] for c in tables["committed_cargoes"] + tables["market_cargoes"]]
    vessels = [v["vessel_id"] for v in tables["managed_vessels"] + tables["market_vessels"]]

    def ranked(pairs):
        results = [(label, what_if(period, v, c, controls=controls)) for label, v, c in pairs]
        shown = sorted((r for r in results if r[1]["feasible"]), key=lambda r: (-r[1]["covered"], -r[1]["delta"]))
        failed = [r for r in results if not r[1]["feasible"]]
        return "".join(_option(*r) for r in shown + failed)

    uses = ranked([(f'→ {c}', focus["vessel_id"], c) for c in cargoes if c != focus["cargo_id"]])
    carriers = ranked([(v, v, focus["cargo_id"]) for v in vessels if v != focus["vessel_id"]])
    return (f'<h4 class="first">Other uses of {e(focus["vessel_id"])}</h4><ol class="alts">{uses}</ol>'
            f'<h4>Other vessels for {e(focus["cargo_id"])}</h4><ol class="alts">{carriers}</ol>')


def _worth_row(w):
    if w.get("locked"):
        return (f'<li><b>{e(w["vessel_id"])} → {e(w["cargo_id"])}</b>'
                f'<span>Assignment pinned</span><em>—</em></li>')
    if w["given_up"] is None:
        return (f'<li><b>{e(w["vessel_id"])} → {e(w["cargo_id"])}</b>'
                f'<span>Dropping this pairing reduces commitment coverage</span><em>—</em></li>')
    return (f'<li><b>{e(w["vessel_id"])} → {e(w["cargo_id"])}</b><span>Next best: {e(_moves(w["changes"]))}</span>'
            f'<em class="bad">{e(signed(-w["given_up"]))}</em></li>')


def _swap_row(s):
    pair = f'{e(s["pair"][0])} ⇄ {e(s["pair"][1])}'
    if not s["feasible"]:
        why = "; ".join(f"{k} fails {check_names(v)}" for k, v in s["reasons"].items())
        return f'<li class="off"><b>{pair}</b><span>{e(why)}</span><em>—</em></li>'
    tone = "bad" if s["delta"] < -0.5 else ""
    return (f'<li><b>{pair}</b><span>{e(s["pair"][0])} → {e(s["cargoes"][1])}, {e(s["pair"][1])} → {e(s["cargoes"][0])}</span>'
            f'<em class="{tone}">{e(signed(s["delta"]))}</em></li>')


FOOT = '<p class="foot">Changes are measured against the displayed plan. Commitment coverage takes priority over contribution.</p>'


def _charter_options(plan, controls):
    rows = []
    for rule, label in (("any", "Any cargo"), ("committed", "Committed only")):
        active = ' <small>(active)</small>' if rule == controls.charter_rule else ""
        heading = f'<b>{label}{active}</b>'
        try:
            scenario_controls = set_charter_policy(plan["period"], controls, rule)
        except ValueError as exc:
            rows.append((2, f'<li class="off">{heading}<span>{e(exc)}</span><em>—</em></li>'))
            continue
        scenario = build_plan(plan["period"], controls=scenario_controls)
        covered = scenario["committed"] - len(scenario["uncovered"])
        total = scenario["contribution"]
        delta = total - plan["contribution"]
        coverage = f'{covered} of {scenario["committed"]} commitments covered'
        if scenario["uncovered"]:
            coverage += f'. Uncovered {", ".join(scenario["uncovered"])}'
        detail = f'{coverage}. ${total:,.0f} after hire.'
        tone = ' class="bad"' if delta < -0.5 else ""
        rows.append((bool(scenario["uncovered"]), f'<li>{heading}<span>{e(detail)}</span>'
                     f'<em{tone}>{e(signed(delta))}</em></li>'))
    return ('<h4 class="first">Charter policy</h4><ol class="alts">'
            + "".join(row for _, row in sorted(rows, key=lambda pair: pair[0])) + "</ol>")


def alternatives_view(plan, focus, note):
    """The plan's alternatives: what each pairing is worth and vessel swaps, or every
    other use of a focused vessel and every other vessel for its cargo."""
    controls = active_controls()
    charter_options = _charter_options(plan, controls)
    if focus:
        with note:
            st.button("Back to whole plan", key="alt_clear",
                      icon=":material/close:", type="tertiary",
                      on_click=focus_row, args=(focus["vessel_id"], focus["cargo_id"], focus["lift"]))
        with st.container(key="alt_scroll"):
            st.html(f'<div class="avail alts-view">{charter_options}{_focused_options(plan, focus)}{FOOT}</div>')
        return
    note.html('<div class="panel-head plan-note"><small>Select a pairing to see every other option</small></div>')
    alts = alternatives(plan["period"], controls=controls)
    with st.container(key="alt_scroll"):
        st.html(f'<div class="avail alts-view">{charter_options}<h4>Cost of dropping each pairing</h4></div>')
        lifts = {v["vessel_id"]: v["lift"] for v in plan["voyages"]}
        for w in alts["worth"]:
            with st.container(key=f"plan_row_alt_{w['vessel_id']}"):
                st.html(f'<div class="avail alts-view"><ol class="alts">{_worth_row(w)}</ol></div>')
                st.button(f'Focus {w["vessel_id"]} → {w["cargo_id"]}', key=f"alt_pick_{w['vessel_id']}",
                          on_click=focus_row, args=(w["vessel_id"], w["cargo_id"], lifts[w["vessel_id"]]))
        ranked = sorted(alts["swaps"], key=lambda s: (not s["feasible"], -s.get("delta", 0)))
        swaps = "".join(_swap_row(s) for s in ranked) or \
            '<li class="off note"><span>Fewer than two planned voyages</span></li>'
        idle = f'<p>Idle owned vessels: {e(", ".join(alts["idle"]))}</p>' if alts["idle"] else ""
        st.html(f'<div class="avail alts-view"><h4>Swap assigned cargoes</h4><ol class="alts">{swaps}</ol>{idle}{FOOT}</div>')


def next_availability(plan):
    with st.container(key="availability_panel"):
        st.html('<div class="panel-head"><h3>Next availability</h3><small>Owned and chartered</small></div>')
        st.html(_availability(plan))


def suggestions(plan, focus):
    voyage = focus or plan["tightest"]
    if not voyage:
        return ["Which committed cargoes can the owned fleet cover?"]
    others = [v for v in plan["voyages"] if v is not voyage]
    return [f'Why is {voyage["cargo_id"]} on {voyage["vessel_id"]}?',
            f'Compare all options for {voyage["cargo_id"]} at {voyage["lift"]:,.0f} t',
            f'What drives {others[0]["vessel_id"]}\'s TCE on {others[0]["cargo_id"]}?' if others else "Which voyage has the least laycan slack?"]


def shippy_drawer(drawer, plan, focus, render_chat, start_new_chat):
    """Right-side drawer. It stays mounted while closed, so the conversation and any draft survive."""
    with drawer:
        top, new, close = st.columns([1, .34, .1], vertical_alignment="center", gap="small")
        top.html('<h2 class="shippy-title" id="shippy-title"><span class="lucide icon-message-circle" aria-hidden="true"></span>Ask Shippy</h2>')
        new.button("New chat", icon=":material/add:", key="new_conversation", on_click=start_new_chat, type="tertiary")
        close.html('<button type="button" class="shippy-close" data-shippy-close aria-label="Close assistant">'
                   '<span class="lucide icon-x" aria-hidden="true"></span></button>')
        state = st.session_state
        chip = (f'{state.selected_vessel} → {state.selected_cargo}' if state.get("selected_vessel") and state.get("selected_cargo")
                else "Whole plan")
        note = "selected in plan" if focus else "selected voyage" if chip != "Whole plan" else f'{len(plan["voyages"])} voyages'
        st.html(f'<div class="shippy-context"><small>Context</small><span class="chip">{e(chip)}</span><small>{e(note)}</small></div>')
        render_chat(suggestions=suggestions(plan, focus), compact=True)
