"""Overview page: plan, route map, fleet timeline, next availability and the Shippy drawer.

Every figure comes from voyage.plan, which is built from the voyage engine."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from html import escape, unescape
from pathlib import Path

import streamlit as st
from voyage import laycan_display, scenario_view, tce_display

from voyage.map_view import _coordinates, _draw, locations, route_leg
from voyage.analytics_charts import CHECKS
from voyage.month_picker import PRICING_TIP
from voyage.data import load_tables
from voyage.market import all_cargoes, all_vessels
from voyage.plan import (DEFAULT_CONTROLS, TIGHT_SLACK_DAYS, _changes, _row as plan_row, alternatives,
                         assignment_gap, best_voyage, build_plan, plan_gap_breakdown, plan_voyage,
                         reassignment, set_charter_policy, unassigned_cargo, what_if, why_not)
from voyage.plan_insight import (NOTES_KEY, shippy_suggestions, assignment, changed_from_recommendation, describe, note_status,
                                 recommended_assignment, save_note, switch_candidates)
from voyage.plan_report import plan_csv, plan_report
from voyage.plan_session import active_controls, apply_plan_action, apply_plan_actions
from voyage.voyages_view import check_reasons

CONTRIBUTION_TIP = ("Portfolio = Σ voyage contribution over all planned voyages\n"
                    "Voyage contribution = freight revenue − commission − bunker cost − port costs − hire\n"
                    "Hire = daily hire rate × voyage days, owned vessels included")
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
# Overview selection keys and fleet timeline picks: mounted with the timeline, so it only lives on
# the Overview page and goes away with it.
_KEYS = st.components.v2.component(
    "overview_keys",
    js=Path(__file__).with_name("overview_keys.js").read_text(encoding="utf8"),
    isolate_styles=False,
)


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


def _pick_action():
    """A fleet timeline click toggles focus exactly like a plan row click. The Up and Down keys only
    move the focus, so a repeated key press never clears it."""
    payload = st.session_state.overview_keys.pick
    if not isinstance(payload, dict):
        return
    vessel, cargo = payload.get("vessel_id"), payload.get("cargo_id")
    plan = build_plan(st.session_state.get("price_period"), controls=active_controls())
    voyage = plan_voyage(plan, vessel)
    if not voyage or voyage["cargo_id"] != cargo:
        return
    if payload.get("mode") == "select":
        state = st.session_state
        if tuple(state.get("plan_focus") or ()) == (vessel, cargo):
            return
    focus_row(vessel, cargo, voyage["lift"])


def is_alternative(plan):
    """True when the session's edits give a different assignment from the recommendation."""
    return assignment(plan) != recommended_assignment(plan["period"])


def header(plan, pricing_control):
    with st.container(key="overview_head"):
        title, label, pricing, export, ask = st.columns([1, .08, .16, .1, .14], vertical_alignment="center", gap="small")
        if plan is None:
            title.html('<div class="overview-title"><h1>Overview</h1></div>')
        else:
            stamp = plan["computed"].astimezone(timezone.utc).strftime("%d %b, %H:%M UTC")
            prices = (datetime.strptime(plan["period"], "%Y-%m").strftime("%b %Y") if plan["period"] else "laycan-month") + " prices"
            name = ("Full plan infeasible" if plan["uncovered"] else
                    "Alternative Plan" if is_alternative(plan) else "Recommended Plan")
            title.html(f'<div class="overview-title"><h1>{name}</h1><span class="computed">'
                       f'Computed {e(stamp)}<br>{e(prices)}</span></div>')
        label.html(f'<span class="pricing-label" tabindex="0" data-tip="{e(PRICING_TIP)}">Pricing</span>')
        with pricing:
            pricing_control()
        if plan is None:
            return
        with export:
            export_menu(plan)
        ask.html('<button type="button" class="ask-shippy" data-shippy-open aria-haspopup="dialog">'
                 '<span class="lucide icon-message-circle" aria-hidden="true"></span>Ask Shippy</button>')


def export_menu(plan):
    """The plan on screen, edits included, as an HTML record and a CSV of its voyages."""
    stem = f'kingfish_plan_{plan["period"] or "laycan-month"}'
    with st.popover("Export", icon=":material/download:", key="plan_export"):
        with st.container(key="plan_export_menu"):
            st.download_button("Plan report (HTML)", lambda: plan_report(
                plan, avg_tce=tce_display.average(plan), avg_basis=tce_display.basis(),
                notes=st.session_state.get(NOTES_KEY)), file_name=f"{stem}.html", mime="text/html",
                on_click="ignore", key="plan_export_html", width="stretch")
            st.download_button("Voyages (CSV)", lambda: plan_csv(plan), file_name=f"{stem}.csv", mime="text/csv",
                               on_click="ignore", key="plan_export_csv", width="stretch")


def _kpi_delta(value, text, better_when_higher=True):
    """A KPI's change against the recommended plan, for the right of its title. Empty when unchanged."""
    if value is None or not text:
        return ""
    tone = "good" if (value > 0) == better_when_higher else "bad"
    return f'<em class="kpi-delta {tone}">{e(text)}</em>'


def _signed_whole(value, unit=""):
    return f'{"−" if value < 0 else "+"}${abs(value):,.0f}{unit}'


def kpi_deltas(plan):
    """{kpi: (delta html, tooltip line)} against the unedited recommendation, or {} when the plan
    on screen is the recommendation (no vessel replaced)."""
    if not plan["voyages"] or not is_alternative(plan):
        return {}
    base = build_plan(plan["period"], controls=DEFAULT_CONTROLS)
    out = {}
    gap = plan["contribution"] - base["contribution"]
    if abs(gap) >= 0.5:
        pct = f' ({100 * gap / base["contribution"]:+.2f}%)' if base["contribution"] else ""
        out["contribution"] = (_kpi_delta(gap, _signed_whole(gap)),
                               f'Recommended plan: ${base["contribution"]:,.0f}. This plan: {_signed_whole(gap)}{pct}')
    avg, base_avg = tce_display.average(plan), tce_display.average(base)
    if avg is not None and base_avg is not None and abs(avg - base_avg) >= 0.5:
        out["tce"] = (_kpi_delta(avg - base_avg, _signed_whole(avg - base_avg, "/day")),
                      f"Recommended plan: ${base_avg:,.0f}/day. This plan: {_signed_whole(avg - base_avg, '/day')}")
    covered = plan["committed"] - len(plan["uncovered"])
    base_covered = base["committed"] - len(base["uncovered"])
    if covered != base_covered:
        out["covered"] = (_kpi_delta(covered - base_covered, f"{covered - base_covered:+d}"),
                          f"Recommended plan covers {base_covered} of {base['committed']}")
    bunker = plan["bunker_cost"] - base["bunker_cost"]
    if abs(bunker) >= 0.5:
        out["bunker"] = (_kpi_delta(bunker, _signed_whole(bunker), better_when_higher=False),
                         f'Recommended plan: ${base["bunker_cost"]:,.0f}. This plan: {_signed_whole(bunker)}')
    if plan["tightest"] and base["tightest"]:
        diff = laycan_display.amount(plan["tightest"]["slack"]) - laycan_display.amount(base["tightest"]["slack"])
        if abs(diff) >= 0.05:
            text = f"{diff:+.1f} {laycan_display.unit()}".replace("-", "−")
            out["slack"] = (_kpi_delta(diff, text),
                            f'Recommended plan: {laycan_display.format_slack(base["tightest"]["slack"])}. This plan: {text}')
    return out


def kpis(plan):
    deltas = kpi_deltas(plan)
    tightest = plan["tightest"]
    avg, fivetc = tce_display.average(plan), plan["fivetc"]
    premium = 100 * (avg - fivetc) / fivetc if avg is not None and fivetc else None
    vs = f'vs 5TC {money(fivetc)}\n{premium:+.0f}%' if premium is not None else "5TC not supplied" if plan["period"] else ""
    tce_tip = tce_display.tip() + ("" if vs else "\nSelect a curve month to compare with 5TC")
    if premium is not None:
        tce_tip += "\n5TC premium = (Avg TCE − 5TC) ÷ 5TC"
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

    def card(label, value, note_html, tone="", tip="", delta=None, compact=None):
        # A change sits right beside the value; to make room, the card's small note moves into its tooltip.
        # On a card too narrow for both, a long value shows its compact form (CSS container query).
        value_html = f"<strong>{e(value)}</strong>"
        if delta:
            moved = note_html.replace("\n", " ") if note_html else ""
            tip = "\n".join(filter(None, (tip, moved and unescape(moved), f"{label}: {value}", delta[1])))
            note_html = ""
            if compact:
                # Not a <strong>: the Overview's count-up animation rewrites each strong's text.
                value_html = (f'<strong class="kpi-full">{e(value)}</strong>'
                              f'<b class="kpi-compact" aria-hidden="true">{e(compact)}</b>')
                tone += " has-delta"
        attrs = (f' tabindex="0" role="group" aria-label="{e(label)}" aria-description="{e(tip)}" data-tip="{e(tip)}"'
                 if tip else "")
        note = f"<small>{note_html}</small>" if note_html else ""
        return (f'<div class="kpi {tone}"{attrs}><h4><span>{e(label)}</span></h4><div class="kpi-reading">'
                f'<span class="kpi-value">{value_html}{delta[0] if delta else ""}</span>{note}</div></div>')

    lead_label = "Portfolio contribution after hire"
    lead_delta, lead_tip = deltas.get("contribution", ("", ""))
    lead_tip = "\n".join(filter(None, (CONTRIBUTION_TIP, lead_tip)))
    tiles = [
        (f'<div class="kpi lead" tabindex="0" role="group" aria-label="{lead_label}" '
         f'aria-description="{e(lead_tip)}" data-tip="{e(lead_tip)}"><div class="portfolio-amount"><h4><span>{lead_label}</span></h4>'
         f'<span class="kpi-value"><strong>${plan["contribution"]:,.0f}</strong>{lead_delta}</span></div><small><b class="voyage-count">{count}</b> '
         f'{"voyage" if count == 1 else "voyages"}</small></div>'),
        card("Avg TCE", money(avg) if avg is not None else "—", e(vs),
             "" if premium is None else "good-note" if premium > 0 else "bad-note", tce_tip, deltas.get("tce")),
        card("Committed cargoes covered", f"{covered} of {plan['committed']}", e(coverage),
             "good-note" if not plan["uncovered"] else "warn", delta=deltas.get("covered")),
        card("Bunker cost", f'${plan["bunker_cost"]:,.0f}', e(f"VLSFO and MGO\n{month} curve"), delta=deltas.get("bunker"),
             compact=money(plan["bunker_cost"])),
        card("Tightest laycan slack", slack_value, e(pairing), slack_tone, slack_tip, deltas.get("slack")),
    ]
    # Equal card widths for the recommendation; an edited plan widens the lead card for its change.
    st.html(f'<div class="kpi-grid{" edited" if deltas else ""}">' + "".join(tiles) + "</div>")


def _status(voyage):
    tags = []
    if voyage["draft_limited"]:
        tags.append('<span class="tag warn">Draft at limit</span>')
    hours = " slack-hours" if laycan_display.unit() == "hours" else ""
    tags.append(f'<span class="tag {"warn" if voyage["tight"] else "good"}{hours}">{laycan_display.format_slack(voyage["slack"])} slack</span>')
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
    if action == "switch":
        _switch_action(payload.get("vessel_id"), payload.get("other_vessel"), payload.get("cargo_id"))
        return
    if action == "replan":  # Replace dialog: the vessel takes the cargo and the rest is re-planned
        _switch_action(payload.get("other_vessel"), payload.get("vessel_id"), payload.get("cargo_id"))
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


def _switch_action(vessel_id, challenger, cargo_id):
    """Apply a switch orb's suggestion: pin the challenger to the cargo, as the plan editor does
    for a manual reassignment, and re-plan the rest. A pin holding the cargo on the current vessel
    is released first, since the cargo moves."""
    state = st.session_state
    pins = dict(active_controls().pins)
    edits = [dict(action="unpin", vessel_id=v) for v, c in pins.items() if c == cargo_id and v != challenger]
    edits.append(dict(action="pin", vessel_id=challenger, cargo_id=cargo_id))
    try:
        if vessel_id not in all_vessels():
            raise ValueError("Choose a vessel from the plan.")
        apply_plan_actions(edits)
    except ValueError as exc:
        state.overview_plan_feedback = (False, str(exc))
    else:
        state.overview_plan_feedback = (True, f"{challenger} now carries {cargo_id} instead of {vessel_id}.")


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
    vessel, other, cargo = candidate["vessel_id"], candidate["challenger"], candidate["cargo_id"]
    chip = f'plan-switch-{vessel}'
    tip = f"{tip}\nSelect to give {cargo} to {other} and re-plan the rest."
    return (f'<button type="button" class="plan-switch-orb" aria-expanded="false" aria-controls="{e(chip)}" '
            f'aria-label="{e(aria)}"></button>'
            f'<span class="plan-switch-chip" id="{e(chip)}" hidden>'
            f'<button type="button" class="plan-switch-apply" data-plan-switch="{e(other)}" '
            f'data-plan-switch-from="{e(vessel)}" data-plan-switch-cargo="{e(cargo)}" data-tip="{e(tip)}" '
            f'aria-description="{e(tip)}">'
            f'<i class="lucide icon-swap" aria-hidden="true"></i>{e(label)}</button></span>')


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
    carrier = {c: v for v, c in assigned.items()}
    # A straight swap fails when the cargo's current vessel cannot take the incoming vessel's cargo.
    # Those moves are offered as a re-plan instead: the vessel is put on the cargo and the plan
    # search places the displaced vessel and cargo (voyage.plan.reassignment).
    replan = {}
    for v in vessels:
        for c in cargoes:
            origin, displaced = carrier.get(c), assigned.get(v)
            if (c == displaced or c in blocked[v] or not origin or not displaced
                    or displaced not in blocked.get(origin, {})):
                continue
            replan.setdefault(v, {})[c] = _replan_entry(plan["period"], controls, v, c, origin, displaced,
                                                        blocked[origin][displaced])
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
            "replan": replan,
        },
        on_action_change=_plan_action,
    )


def _replan_entry(period, controls, vessel, cargo, origin, displaced, swap_problem):
    """What the Replace dialog shows for a move that needs a re-plan rather than a swap."""
    result = reassignment(period, vessel, cargo, controls=controls)
    swap = f"{origin} cannot carry {displaced} ({swap_problem})"
    if not result["feasible"]:
        why = check_names(result["reasons"])
        return {"feasible": False, "message": f"{swap}, and re-planning around {vessel} on {cargo} fails: {why}."}
    others = [ch for ch in result["changes"] if ch["vessel_id"] != vessel]
    moves = ", ".join(f'{ch["vessel_id"]} takes {ch["to"]}' if ch["to"] else f'{ch["vessel_id"]} goes idle'
                      for ch in others)
    dropped = [ch["from"] for ch in result["changes"]
               if ch["from"] and ch["from"] not in {other["to"] for other in result["changes"]}]
    if dropped:
        moves += ("; " if moves else "") + ", ".join(dropped) + " returns to the available cargo pool"
    return {"feasible": True,
            "changes": [[ch["vessel_id"], ch["to"]] for ch in result["changes"]],
            "message": (f"{vessel} takes {cargo}. {swap}, so the rest is re-planned: {moves}. "
                        f"Contribution {signed(result['delta'])} against the current plan.")}


def _restore_recommended():
    try:
        result = apply_plan_action("reset")
    except ValueError as exc:
        st.session_state.overview_plan_feedback = (False, str(exc))
    else:
        st.session_state.overview_plan_feedback = (True, result["message"])
        _clear_selection()


def _clear_selection():
    """Restore recommended is a reset: the plan card goes back to its first voyage, and the shared
    vessel, cargo and lift selection is cleared, so Voyages and the other pages open with nothing
    picked. A plain row selection still carries over to them; only this reset clears it."""
    state = st.session_state
    state.pop("selection_from_chat", None)
    state.selected_vessel = state.selected_cargo = state.selected_lift = None
    state.plan_focus = None
    state.plan_whole = False
    state.map_view = "Selected"
    for key in ("voyage_search", "voyage_port", "voyage_query", "voyage_globe_focus", "voyage_globe_trail",
                "voyage_globe_resume"):
        state.pop(key, None)


def _alternative_badge(plan, current, original):
    """Marks an edited plan whose assignment differs from the recommendation, with the moves and
    the contribution difference in its tooltip. The Plan view adds a button that restores it."""
    if current == original:
        return ""
    recommended = build_plan(plan["period"], controls=DEFAULT_CONTROLS)["contribution"]
    delta = plan["contribution"] - recommended
    tip = "\n".join([
        "This is an alternative, not the recommended plan. Your edits changed the assignment.",
        f"Moves from the recommendation: {_moves(_changes(original, current))}",
        f"Contribution {_dollars(plan['contribution'])} against {_dollars(recommended)} recommended, {signed(delta)}",
        "Restore recommended clears every plan edit and returns to the recommendation.",
    ])
    return (f'<span class="tag warn plan-alt-badge" tabindex="0" data-tip="{e(tip)}" '
            f'aria-description="{e(tip)}">Alternative plan</span>')


def _recommended_voyages(plan):
    """The unedited recommendation's voyages, by vessel and by cargo, for comparing an edited row."""
    base = build_plan(plan["period"], controls=DEFAULT_CONTROLS)["voyages"]
    return {"vessel": {v["vessel_id"]: v for v in base}, "cargo": {v["cargo_id"]: v for v in base}}


def _plan_value(voyage, base, field, label, unit="", higher_is_better=True):
    """A plan-table figure. On a row that differs from the recommendation it carries an arrow (green
    when better, red when worse) and a tooltip with the recommended figure and the change in percent.
    The row is compared with the recommended voyage of the same vessel, or else of the same cargo."""
    value = voyage[field]
    text = f"${value:,.0f}"
    if not base or (voyage["vessel_id"], voyage["cargo_id"]) in {
            (b["vessel_id"], b["cargo_id"]) for b in base["vessel"].values()}:
        return f'<span class="num">{text}</span>'
    old = base["vessel"].get(voyage["vessel_id"]) or base["cargo"].get(voyage["cargo_id"])
    if old is None:
        tip = (f"{label[0].upper()}{label[1:]}: {text}{unit}\nNot in the recommended plan: {voyage['vessel_id']} "
               f"was idle and {voyage['cargo_id']} unassigned")
        return f'<span class="num plan-val" tabindex="0" data-tip="{e(tip)}">{text}</span>'
    diff = value - old[field]
    if abs(diff) < 0.5:
        return f'<span class="num">{text}</span>'
    good = (diff > 0) == higher_is_better
    pct = f" ({100 * diff / abs(old[field]):+.1f}%)".replace("-", "−") if old[field] else ""
    tip = "\n".join([f"Recommended: {old['vessel_id']} → {old['cargo_id']}, {label} ${old[field]:,.0f}{unit}",
                     f"This plan: {voyage['vessel_id']} → {voyage['cargo_id']}, ${value:,.0f}{unit}",
                     f"Change: {_signed_whole(diff, unit)}{pct}"
                     + ("" if higher_is_better else ", lower is better")])
    arrow = "▲" if diff > 0 else "▼"
    return (f'<span class="num plan-val" tabindex="0" data-tip="{e(tip)}" aria-description="{e(tip)}">{text}'
            f'<i class="plan-arrow {"good" if good else "bad"}" aria-hidden="true">{arrow}</i></span>')


def plan_table(plan, focus, chosen=None):
    """chosen is the focus the user picked; focus may also be the default first voyage."""
    with st.container(key="plan_panel"):
        title, switch, note = st.columns([.3, .5, 1], vertical_alignment="center", gap="small")
        current, original = assignment(plan), recommended_assignment(plan["period"])
        title.html(f'<div class="panel-head plan-title"><h3>The plan</h3>{_alternative_badge(plan, current, original)}</div>')
        with switch:
            view = st.segmented_control("Plan view", ["Plan", "Alternatives", "Unassigned", "Scenarios"], key="plan_view",
                                        format_func=lambda v: f"Unassigned ({len(plan['unassigned'])})" if v == "Unassigned" else v,
                                        default="Plan", label_visibility="collapsed", required=True)
        st.session_state.pop(scenario_view.PENDING, None)
        if view == "Scenarios":
            scenario_view.scenarios_view(plan, note)
            return
        if view == "Unassigned":
            unassigned_view(plan)
            return
        if view == "Alternatives":
            alternatives_view(plan, chosen, note)
            return
        controls = active_controls()
        tables = load_tables()
        rules, pins = dict(controls.rules), dict(controls.pins)
        notes = st.session_state.get(NOTES_KEY) or {}
        candidates = switch_candidates(plan["period"], controls)
        feedback = st.session_state.pop("overview_plan_feedback", None)
        alternative = current != original
        if feedback or alternative:
            with note.container(key="plan_status", horizontal=True, horizontal_alignment="right",
                                vertical_alignment="center", gap="small"):
                if feedback:
                    ok, message = feedback
                    st.html(f'<div class="panel-head plan-note" role="{"status" if ok else "alert"}">'
                            f'<small tabindex="0" data-tip="{e(message)}">{e(message)}</small></div>')
                if alternative:
                    st.button("Restore recommended", key="plan_restore", type="tertiary", icon=":material/undo:",
                              on_click=_restore_recommended)
        with st.container(key="plan_scroll"):
            st.html('<div class="plan-grid plan-head plan-edit-row"><span>Vessel</span><span>Cargo</span><span>Route</span>'
                    '<span class="num">TCE /day</span><span class="num">Bunker</span><span class="num">Contribution</span>'
                    '<span class="num">Status</span>'
                    '<span aria-hidden="true"></span></div>')
            base = _recommended_voyages(plan) if alternative else {}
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
                            f'{_plan_value(v, base, "tce", "TCE", "/day")}{_plan_value(v, base, "bunker_cost", "bunker cost", higher_is_better=False)}'
                            f'{_plan_value(v, base, "contribution", "contribution")}'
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
                        f'<span class="route">{e(status)}</span><span></span><span></span><span></span>'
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
            legs.append(route_leg(v["origin_port"], v["load_port"], "ballast-dim" if dim else "ballast", where))
            legs.append(route_leg(v["load_port"], v["discharge_port"], "laden-dim" if dim else "laden", where))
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
            rows.append(f'<div class="tl-row{" picked" if picked else ""}" role="button" tabindex="0" '
                        f'aria-pressed="{"true" if picked else "false"}" data-tl-vessel="{e(v["vessel_id"])}" '
                        f'aria-label="{e(label)}">'
                        f'<b>{e(v["vessel_id"])} <span>→ {e(v["cargo_id"])}</span></b>'
                        f'<div class="tl-track"><i class="tl-start" style="left:{at(v["start"]):.2f}%"></i>{"".join(segments)}'
                        f'<i class="tl-laycan" style="left:{at(opens):.2f}%;width:{at(closes) - at(opens):.2f}%"></i></div>'
                        f'<em class="{"warn" if v["tight"] else "good"}">{laycan_display.format_slack(v["slack"])}</em></div>')
        st.html(f'<div class="tl"><div class="tl-axis"><b>Vessel → cargo</b><div>{"".join(ticks)}</div><em>Slack</em></div>'
                f'<div class="tl-body">{"".join(rows)}</div></div>')
        _KEYS(key="overview_keys", on_pick_change=_pick_action,
              data={"rows": [{"vessel_id": v["vessel_id"], "cargo_id": v["cargo_id"]} for v in plan["voyages"]],
                    "picked": focus["vessel_id"] if focus else None})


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


def _tip(lines):
    """Tooltip attributes for an option row: the app shows data-tip on hover and keyboard focus."""
    text = "\n".join(line for line in lines if line)
    return f' tabindex="0" data-tip="{e(text)}"' if text else ""


def _amount(value, unit, places=0):
    """A signed non-money difference such as +120 nm or −0.4 days."""
    shown = round(abs(value), places)
    return f'{"−" if value < 0 and shown else "+"}{shown:,.{places}f} {unit}'


def _dollars(value):
    """Whole dollars with a true minus sign, never abbreviated (the gaps can be small)."""
    return f'{"−" if value <= -0.5 else ""}${abs(value):,.0f}'


def _assignment(plan):
    return {v["vessel_id"]: v["cargo_id"] for v in plan["voyages"]}


def _apply(base, changes):
    """The assignment that results from applying _changes entries to the plan."""
    other = dict(base)
    for change in changes:
        if change["to"] is None:
            other.pop(change["vessel_id"], None)
        else:
            other[change["vessel_id"]] = change["to"]
    return other


def _drivers(plan, other, base=None, scope="Fleet"):
    """What moves contribution when the plan becomes `other`: the money parts by size, then the
    change in ballast distance and voyage days behind them."""
    gap = assignment_gap(plan["period"], other, _assignment(plan) if base is None else base, plan.get("scenario"))
    parts = sorted(((gap["labels"][k], v) for k, v in gap["parts"].items() if abs(v) >= 0.5), key=lambda p: -abs(p[1]))
    lines = []
    if parts:
        lines.append("Drivers: " + ", ".join(f"{label.lower()} {signed(v)}" for label, v in parts[:3]))
    distance = [f'ballast {_amount(gap["ballast_nm"], "nm")}' if abs(gap["ballast_nm"]) >= 0.5 else "",
                _amount(gap["voyage_days"], "voyage days", 1) if abs(gap["voyage_days"]) >= 0.05 else ""]
    if any(distance):
        lines.append(f"{scope}: " + ", ".join(d for d in distance if d))
    return lines


def _failure_lines(plan, vessel, cargo, reasons):
    """Rule and pin reasons from why_not, then each failed engine check with its figures at the
    contract minimum lift."""
    lines = [r[:1].upper() + r[1:] for r in reasons if r not in CHECKS and r != "no feasible lift"]
    low = float(all_cargoes()[cargo]["minimum_quantity_tonnes"])
    row = plan_row(vessel, cargo, low, plan["period"], plan.get("scenario"))
    if not row["feasible"]:
        lines.append(f"At the {low:,.0f} t contract minimum:")
        lines += check_reasons(row) or ["No feasible lift"]
    return lines


def _feasible_lines(plan, head, delta, covered, committed, changes):
    """A feasible alternative: what moves, coverage, the contribution effect and its drivers."""
    lines = [head, f"Moves: {_moves(changes)}" if changes else "No other vessel moves",
             f"Covers {covered} of {committed} commitments" if covered != committed else "",
             f'Fleet contribution {signed(delta)}, {_dollars(plan["contribution"] + delta)} in total']
    return lines + _drivers(plan, _apply(_assignment(plan), changes))


def _best(plan, vessel, cargo):
    return best_voyage(vessel, cargo, plan["period"], plan.get("scenario"))


def _option(label, result, plan=None, vessel=None, cargo=None):
    if not result["feasible"]:
        tip = ([f"{vessel} → {cargo} is not possible", *_failure_lines(plan, vessel, cargo, result["reasons"])]
               if plan is not None else [])
        return (f'<li class="off"{_tip(tip)}><b>{e(label)}</b><span>Fails {e(check_names(result["reasons"]))}</span>'
                f'<em>—</em></li>')
    detail = _moves(result["changes"]) or "No other changes"
    if not result["covers_all"]:
        detail = f'{result["covered"]} of {result["committed"]} commitments covered. {detail}'
    tip = []
    if plan is not None:
        row = _best(plan, vessel, cargo)
        head = (f'Best plan with {vessel} → {cargo}: {row["selected_lift_tonnes"]:,.0f} t, '
                f'{_dollars(row["voyage_contribution_usd"])} on this voyage')
        tip = _feasible_lines(plan, head, result["delta"], result["covered"], result["committed"], result["changes"])
    tone = "bad" if result["delta"] < -0.5 else ""
    return (f'<li{_tip(tip)}><b>{e(label)}</b><span>{e(detail)}</span>'
            f'<em class="{tone}">{e(signed(result["delta"]))}</em></li>')


def _focused_options(plan, focus):
    """Every other use of the focused vessel and every other vessel for its cargo, each re-planned in full."""
    tables, period = load_tables(), plan["period"]
    controls = active_controls()
    cargoes = [c["cargo_id"] for c in tables["committed_cargoes"] + tables["market_cargoes"]]
    vessels = [v["vessel_id"] for v in tables["managed_vessels"] + tables["market_vessels"]]

    def ranked(pairs):
        results = [(label, what_if(period, v, c, controls=controls), v, c) for label, v, c in pairs]
        shown = sorted((r for r in results if r[1]["feasible"]), key=lambda r: (-r[1]["covered"], -r[1]["delta"]))
        failed = [r for r in results if not r[1]["feasible"]]
        return "".join(_option(label, result, plan, v, c) for label, result, v, c in shown + failed)

    uses = ranked([(f'→ {c}', focus["vessel_id"], c) for c in cargoes if c != focus["cargo_id"]])
    carriers = ranked([(v, v, focus["cargo_id"]) for v in vessels if v != focus["vessel_id"]])
    return (f'<h4 class="first">Other uses of {e(focus["vessel_id"])}</h4><ol class="alts">{uses}</ol>'
            f'<h4>Other vessels for {e(focus["cargo_id"])}</h4><ol class="alts">{carriers}</ol>')


def _worth_row(w, plan=None):
    """One planned pairing and the cost of dropping it. Its Focus button covers the row, so app.py
    also shows this tooltip while that button is hovered or focused."""
    pairing = f'{w["vessel_id"]} → {w["cargo_id"]}'
    select = "Select to see every other option for this voyage"
    if w.get("locked"):
        tip = [f"{pairing} is pinned in the plan editor, so every alternative keeps it",
               "Release the pin to price dropping it", select]
        return (f'<li data-tip="{e(chr(10).join(tip))}"><b>{e(pairing)}</b>'
                f'<span>Assignment pinned</span><em>—</em></li>')
    if w["given_up"] is None:
        tip = [f"Without {pairing} no plan covers as many commitments",
               "Commitment coverage takes priority over contribution, so this pairing stays", select]
        return (f'<li data-tip="{e(chr(10).join(tip))}"><b>{e(pairing)}</b>'
                f'<span>Dropping this pairing reduces commitment coverage</span><em>—</em></li>')
    tip = [f"Without {pairing} the best plan moves {_moves(w['changes'])}",
           f'Fleet contribution {signed(-w["given_up"])}']
    if plan is not None:
        if plan["contribution"]:
            tip[1] += f' ({100 * w["given_up"] / plan["contribution"]:.2f}%)'
        tip += _drivers(plan, _apply(_assignment(plan), w["changes"]))
    tip.append(select)
    return (f'<li data-tip="{e(chr(10).join(tip))}"><b>{e(pairing)}</b><span>Next best: {e(_moves(w["changes"]))}</span>'
            f'<em class="bad">{e(signed(-w["given_up"]))}</em></li>')


def _swap_row(s, plan=None):
    pair = f'{e(s["pair"][0])} ⇄ {e(s["pair"][1])}'
    if not s["feasible"]:
        why = "; ".join(f"{k} fails {check_names(v)}" for k, v in s["reasons"].items())
        tip = [f'{s["pair"][0]} and {s["pair"][1]} cannot swap cargoes']
        for leg, reasons in s["reasons"].items():
            vessel, cargo = leg.split(" → ")
            tip.append(f"{leg}:")
            tip += _failure_lines(plan, vessel, cargo, reasons) if plan is not None else [check_names(reasons)]
        return f'<li class="off"{_tip(tip)}><b>{pair}</b><span>{e(why)}</span><em>—</em></li>'
    legs = f'{s["pair"][0]} → {s["cargoes"][1]}, {s["pair"][1]} → {s["cargoes"][0]}'
    tip = [f"Swap fixes {legs} and re-plans the rest"]
    if plan is not None and "changes" in s:
        tip = _feasible_lines(plan, tip[0], s["delta"], s["covered"], plan["committed"], s["changes"])
    tone = "bad" if s["delta"] < -0.5 else ""
    return (f'<li{_tip(tip)}><b>{pair}</b><span>{e(legs)}</span>'
            f'<em class="{tone}">{e(signed(s["delta"]))}</em></li>')


FOOT = '<p class="foot">Changes are measured against the displayed plan. Commitment coverage takes priority over contribution.</p>'
CHARTER_RULES = {"any": "Chartered vessels may carry committed or market cargoes",
                 "committed": "Chartered vessels may carry committed cargoes only"}


def _charter_options(plan, controls):
    rows = []
    for rule, label in (("any", "Any cargo"), ("committed", "Committed only")):
        active = ' <small>(active)</small>' if rule == controls.charter_rule else ""
        heading = f'<b>{label}{active}</b>'
        try:
            scenario_controls = set_charter_policy(plan["period"], controls, rule)
        except ValueError as exc:
            tip = [CHARTER_RULES[rule], f"Not possible with the current pins. {exc}"]
            rows.append((2, f'<li class="off"{_tip(tip)}>{heading}<span>{e(exc)}</span><em>—</em></li>'))
            continue
        scenario = build_plan(plan["period"], controls=scenario_controls)
        covered = scenario["committed"] - len(scenario["uncovered"])
        total = scenario["contribution"]
        delta = total - plan["contribution"]
        coverage = f'{covered} of {scenario["committed"]} commitments covered'
        if scenario["uncovered"]:
            coverage += f'. Uncovered {", ".join(scenario["uncovered"])}'
        detail = f'{coverage}. ${total:,.0f} after hire.'
        changes = _changes(_assignment(plan), _assignment(scenario))
        tip = [CHARTER_RULES[rule] + (", the active policy" if active else "")]
        tip += (_feasible_lines(plan, "", delta, covered, scenario["committed"], changes)[1:] if changes
                else ["Same plan as displayed"])
        tone = ' class="bad"' if delta < -0.5 else ""
        rows.append((bool(scenario["uncovered"]), f'<li{_tip(tip)}>{heading}<span>{e(detail)}</span>'
                     f'<em{tone}>{e(signed(delta))}</em></li>'))
    return ('<h4 class="first">Charter policy</h4><ol class="alts">'
            + "".join(row for _, row in sorted(rows, key=lambda pair: pair[0])) + "</ol>")


def _favours(value):
    if abs(value) < 0.5:
        return "No difference between the plans"
    return f'Favours the {"recommended plan" if value > 0 else "runner-up"} by ${abs(value):,.0f}'


def _row_html(tip, label, detail, value, tone="", cls=""):
    classes = f' class="{cls}"' if cls else ""
    tone = f' class="{tone}"' if tone else ""
    return (f'<li{classes}{_tip(tip)}><b>{e(label)}</b><span>{e(detail)}</span>'
            f'<em{tone}>{e(value)}</em></li>')


def _whole_plan(plan, controls):
    """The runner-up plan (Round 2, answers 1 and 6): its assignment, the gap in dollars and
    percent, and the gap split into freight, hire, fuel and port costs with distance and days."""
    gap = plan_gap_breakdown(plan["period"], plan.get("scenario"), controls=controls)
    if gap is None:
        return '<h4 class="first">Runner-up plan</h4><p>No runner-up. No other plan meets the active rules and pins.</p>'
    base, other, moves = gap["base_assignment"], gap["assignment"], _moves(gap["moves"])
    count = lambda a: f'{len(a)} voyage{"s" * (len(a) != 1)}'
    fewer = ["The runner-up also covers fewer commitments"] if gap["covered"] < gap["base_covered"] else []
    summary = [
        _row_html(["Best plan under the active rules and pins", "Coverage first, then total contribution after hire"],
                  "Recommended", f'{count(base)}, {gap["base_covered"]} of {gap["committed"]} commitments covered',
                  _dollars(gap["base_contribution"])),
        _row_html(["Best plan that differs from the recommended one",
                   "Found by dropping each recommended pairing in turn and re-planning", f"Moves: {moves}"],
                  "Runner-up", f'{count(other)}, {gap["covered"]} of {gap["committed"]} commitments covered. Moves {moves}',
                  _dollars(gap["contribution"])),
        _row_html([f'Gap = recommended {_dollars(gap["base_contribution"])} − runner-up {_dollars(gap["contribution"])}',
                   f'Gap % = gap ÷ recommended contribution = {gap["gap_pct"]:.2f}%', *fewer],
                  "Gap", f'Runner-up earns {gap["gap_pct"]:.2f}% less', _dollars(gap["gap_usd"]), cls="total"),
    ]
    a, b = gap["winner"], gap["runner"]
    why = {"freight_net_usd": "Σ (freight revenue − commission) over all voyages",
           "hire_cost_usd": f'Σ (daily hire × voyage days): {a["voyage_days"]:,.1f} against {b["voyage_days"]:,.1f} days',
           "bunker_cost_usd": f'Σ fuel cost over every leg, with {a["ballast_nm"]:,.0f} against {b["ballast_nm"]:,.0f} nm in ballast',
           "port_cost_usd": "Σ port charges at every load and discharge port"}
    parts = []
    for key, label in gap["labels"].items():
        value = gap["parts"][key]
        parts.append(_row_html([why[key], f"Recommended {_dollars(a[key])}, runner-up {_dollars(b[key])}", _favours(value)],
                               label, f"{_dollars(a[key])} against {_dollars(b[key])}", signed(value),
                               "bad" if value < -0.5 else ""))
    terms = list(gap["parts"].values())
    sums = _dollars(terms[0]) + "".join(f' {"−" if v <= -0.5 else "+"} ${abs(v):,.0f}' for v in terms[1:])
    parts.append(_row_html(["Freight after commission − hire − fuel − port costs", f'{sums} = {_dollars(gap["total_usd"])}'],
                           "Total", "Equals the contribution gap", signed(gap["total_usd"]),
                           "bad" if gap["total_usd"] < -0.5 else "", cls="total"))
    for label, key, unit, places, note in (
            ("Ballast distance", "ballast_nm", "nm", 0, "Empty sailing to each loading port drives fuel and days"),
            ("Voyage days", "voyage_days", "days", 1, "Days at sea and in port drive hire and fuel")):
        parts.append(_row_html([note, f"Recommended {a[key]:,.{places}f} {unit}, runner-up {b[key]:,.{places}f} {unit}",
                                "Shown as recommended − runner-up"],
                               label, f"{a[key]:,.{places}f} against {b[key]:,.{places}f} {unit}",
                               _amount(gap[key], unit, places)))
    moved = {m["vessel_id"] for m in gap["moves"]}
    rows = []
    for vessel in sorted(set(base) | set(other)):
        was, now = base.get(vessel), other.get(vessel)
        if vessel not in moved:
            row = _best(plan, vessel, now)
            rows.append(_row_html([f"{vessel} → {now} in both plans",
                                   f'{_dollars(row["voyage_contribution_usd"])} on this voyage'],
                                  vessel, f"{now}, unchanged", "—"))
            continue
        mine, theirs = ({vessel: now} if now else {}), ({vessel: was} if was else {})
        single = assignment_gap(plan["period"], mine, theirs, plan.get("scenario"))
        tip = [f'{vessel} {"stays idle" if now is None else "carries " + now} instead of {was or "staying idle"}',
               f'Voyage contribution {_dollars(single["winner"]["contribution_usd"])} against '
               f'{_dollars(single["runner"]["contribution_usd"])} in the plan',
               *_drivers(plan, mine, theirs, scope="This voyage")]
        if now:
            row = _best(plan, vessel, now)
            tip.append(f'Passes every check at {row["selected_lift_tonnes"]:,.0f} t, '
                       f'{laycan_display.format_slack(row["laycan_slack_days"])} laycan slack')
        delta = single["total_usd"]
        rows.append(_row_html(tip, vessel, f'{now or "Idle"}, was {was or "idle"}', signed(delta),
                              "bad" if delta < -0.5 else "", cls="moved"))
    return (f'<h4 class="first">Runner-up plan</h4><ol class="alts whole">{"".join(summary)}</ol>'
            f'<h4>Gap by cause</h4><ol class="alts whole">{"".join(parts)}</ol>'
            '<p>Recommended − runner-up. Positive amounts favour the recommended plan.</p>'
            f'<h4>Runner-up assignment</h4><ol class="alts whole">{"".join(rows)}</ol>'
            '<p class="foot">Moved vessels are marked. Amounts are the runner-up voyage less the recommended one.</p>')


def alternatives_view(plan, focus, note):
    """The plan's alternatives. Individual: charter policy, what each pairing is worth and vessel
    swaps, or every other use of a focused vessel and every other vessel for its cargo.
    Whole plan: the runner-up plan and the gap to it by cause."""
    controls = active_controls()
    with st.container(key="alt_switch"):
        mode = st.segmented_control("Alternatives view", ["Individual", "Whole plan"], key="alt_mode",
                                    default="Individual", label_visibility="collapsed", required=True)
    if mode == "Whole plan":
        note.html('<div class="panel-head plan-note"><small>Best plan that differs from the recommended one</small></div>')
        with st.container(key="alt_scroll_whole"):
            st.html(f'<div class="avail alts-view">{_whole_plan(plan, controls)}</div>')
        return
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
                st.html(f'<div class="avail alts-view"><ol class="alts">{_worth_row(w, plan)}</ol></div>')
                st.button(f'Focus {w["vessel_id"]} → {w["cargo_id"]}', key=f"alt_pick_{w['vessel_id']}",
                          on_click=focus_row, args=(w["vessel_id"], w["cargo_id"], lifts[w["vessel_id"]]))
        ranked = sorted(alts["swaps"], key=lambda s: (not s["feasible"], -s.get("delta", 0)))
        swaps = "".join(_swap_row(s, plan) for s in ranked) or \
            '<li class="off note"><span>Fewer than two planned voyages</span></li>'
        idle = f'<p>Idle owned vessels: {e(", ".join(alts["idle"]))}</p>' if alts["idle"] else ""
        st.html(f'<div class="avail alts-view"><h4>Swap assigned cargoes</h4><ol class="alts">{swaps}</ol>{idle}{FOOT}</div>')


def finish_deferred():
    """Work the plan card left for the end of the run (the Scenarios view's Round 2 table)."""
    scenario_view.finish_deferred()


def next_availability(plan):
    with st.container(key="availability_panel"):
        st.html('<div class="panel-head"><h3>Next availability</h3><small>Owned and chartered</small></div>')
        st.html(_availability(plan))


def suggestions(plan, focus):
    """Drawer questions led by what needs attention now (see plan_insight.shippy_suggestions)."""
    candidates = switch_candidates(plan["period"], active_controls()) if plan["voyages"] else {}
    return shippy_suggestions(plan, focus, candidates, is_alternative(plan))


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
