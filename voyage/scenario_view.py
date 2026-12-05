"""Scenarios view of the Overview plan card: the desk's scenario conditions, the fleet re-planned
under them against the current plan, and Cargill's Round 2 stress tests. Read-only analysis: the
plan itself is not edited. Logic lives in voyage.scenarios."""
from html import escape

import streamlit as st

from voyage.analytics_charts import CHECKS
from voyage.dashboard import help_icon
from voyage.market import all_vessels
from voyage.plan import scenario_table
from voyage.plan_session import active_conditions, active_controls
from voyage.scenarios import (COMBINE_RULE, DELAY_RANGE, HOW_DELAYS_COST, NEW, PRICE_RANGE, STAGES, WHOLE_FLEET,
                              compare, make_condition, remove, summary, target_label, to_whole_fleet, upsert)

KEY = "scenario_conditions"
PENDING = "_scn_round2"
CONDITIONS_TIP = ("Each condition applies to one vessel or to the whole fleet, one condition per target.\n"
                  + COMBINE_RULE + "\nApply to whole fleet copies a vessel's values to the whole-fleet condition.")
RESULT_TIP = ("The fleet is re-planned under the conditions with the active rules and pins, coverage first, "
              "then total contribution after hire, and compared with the current plan.\n" + HOW_DELAYS_COST)
ROUND2_TIP = ("Cargill's Round 2 stress tests (answer 5) on the current plan: fuel price from -20% to +20% in "
              "5% steps, 1 to 5 days waiting at the load port, 1 to 5 days waiting at discharge, tested "
              "separately, and one combined case. Each case applies to the whole fleet and re-plans it.")


def e(value):
    return escape(str(value))


def dollars(value):
    return f'{"−" if value <= -0.5 else ""}${abs(value):,.0f}'


def signed(value):
    return f'{"−" if value <= -0.5 else "+"}${abs(value):,.0f}'


def _tip(lines):
    text = "\n".join(line for line in lines if line)
    return f' tabindex="0" data-tip="{e(text)}"' if text else ""


def _row(tip, label, detail, value, tone="", cls=""):
    classes = f' class="{cls}"' if cls else ""
    tone = f' class="{tone}"' if tone else ""
    return f'<li{classes}{_tip(tip)}><b>{e(label)}</b><span>{e(detail)}</span><em{tone}>{e(value)}</em></li>'


def _checks(failed):
    return ", ".join(CHECKS.get(c, c) for c in failed)


# ---- Editing the conditions -----------------------------------------------------------------

def _open_editor(target):
    state = st.session_state
    state.scn_editing = target
    state.scn_token = state.get("scn_token", 0) + 1


def _close_editor():
    st.session_state.pop("scn_editing", None)


def _remove(target):
    st.session_state[KEY] = remove(active_conditions(), target)


def _to_fleet(target):
    st.session_state[KEY] = to_whole_fleet(active_conditions(), target)


def _vessel_label(vessel):
    if vessel is None:
        return WHOLE_FLEET
    return f'{vessel} {"managed" if vessel.startswith("MF") else "market"}'


@st.dialog("Scenario condition", on_dismiss=_close_editor)
def _editor():
    state = st.session_state
    editing, token = state.get("scn_editing", NEW), state.get("scn_token", 0)
    conditions = active_conditions()
    current = None if editing == NEW else next((c for c in conditions if c.target == editing), None)
    taken = {c.target for c in conditions if current is None or c.target != current.target}
    options = [None, *all_vessels()]
    start = current.target if current else next((o for o in options if o not in taken), None)
    with st.form(f"scn_form_{token}", border=False, enter_to_submit=False):
        target = st.selectbox("Applies to", options, index=options.index(start), format_func=_vessel_label,
                              key=f"scn_target_{token}")
        low, high = PRICE_RANGE
        fuel_col, port_col = st.columns(2)
        fuel = fuel_col.number_input("Fuel price change, %", low, high, step=5.0, format="%.1f",
                                     value=100 * (current.bunker_increase if current else 0.0), key=f"scn_fuel_{token}")
        port = port_col.number_input("Port cost change, %", low, high, step=5.0, format="%.1f",
                                     value=100 * (current.port_cost_increase if current else 0.0), key=f"scn_port_{token}")
        st.html(f'<div class="scn-dialog-head">Extra days, by when they happen {help_icon(HOW_DELAYS_COST)}</div>')
        delays, columns = {}, st.columns(2)
        for i, (name, label, _) in enumerate(STAGES):
            delays[name] = columns[i % 2].number_input(
                label, *DELAY_RANGE, step=0.5, format="%.1f", key=f"scn_{name}_{token}",
                value=getattr(current, name) if current else 0.0)
        save_col, cancel_col = st.columns(2)
        save = save_col.form_submit_button("Save", type="primary", width="stretch")
        cancel = cancel_col.form_submit_button("Cancel", width="stretch")
    if cancel:
        _close_editor()
        st.rerun()
    if save:
        try:
            condition = make_condition(target, fuel, port, **delays)
            state[KEY] = upsert(conditions, condition, NEW if current is None else current.target)
        except ValueError as exc:
            st.error(str(exc))
            return
        _close_editor()
        st.rerun()


def _condition_rows(conditions):
    for i, condition in enumerate(conditions):
        name = target_label(condition)
        with st.container(key=f"scn_cond_{i}", horizontal=True, vertical_alignment="center", gap="small"):
            st.html(f'<div class="scn-cond"><b>{e(name)}</b><span>{e(summary(condition))}</span></div>')
            # Apply to whole fleet comes first, so Edit and Remove line up on every row.
            if condition.target is not None:
                st.button(f"Apply {name} values to the whole fleet", key=f"scn_act_fleet_{i}",
                          icon=":material/groups:", type="tertiary", on_click=_to_fleet, args=(condition.target,))
            st.button(f"Edit {name}", key=f"scn_act_edit_{i}", icon=":material/edit:", type="tertiary",
                      on_click=_open_editor, args=(condition.target,))
            st.button(f"Remove {name}", key=f"scn_act_remove_{i}", icon=":material/remove:", type="tertiary",
                      on_click=_remove, args=(condition.target,))


# ---- The re-planned fleet -------------------------------------------------------------------

def _result_html(result):
    if result["error"]:
        failing = "".join(_row([f'{p["vessel_id"]} → {p["cargo_id"]} is pinned and fails {_checks(p["failed_checks"])}',
                                "Release the pin in the plan editor to re-plan without it"],
                               f'{p["vessel_id"]} → {p["cargo_id"]}', f'Pinned, fails {_checks(p["failed_checks"])}', "—",
                               cls="off") for p in result["pins"])
        return (f'<p>The pinned assignments cannot hold under these conditions. {e(result["error"])}</p>'
                f'<ol class="alts whole">{failing}</ol>')
    change, pct = result["change"], result["change_pct"]
    tone = "bad" if change < -0.5 else ""
    covered, base_covered, committed = result["covered"], result["base_covered"], result["committed"]
    cover_note = "unchanged" if covered == base_covered else f"{base_covered} of {committed} in the current plan"
    moves = ", ".join(f'{m["vessel_id"]} {m["from"] or "idle"} to {m["to"] or "idle"}' for m in result["moves"])
    summary_rows = [
        _row([f'Re-planned {dollars(result["contribution"])} against {dollars(result["base_contribution"])} now',
              f"{pct:+.2f}% of the current plan's contribution"],
             "Contribution", f'{dollars(result["contribution"])} against {dollars(result["base_contribution"])}, {pct:+.1f}%',
             signed(change), tone, cls="total"),
        _row(["Committed cargoes the re-planned fleet still carries",
              f'Uncovered: {", ".join(result["uncovered"])}' if result["uncovered"] else ""],
             "Coverage", f"{covered} of {committed} commitments, {cover_note}", f"{covered} of {committed}",
             "bad" if covered < base_covered else ""),
        _row(["Vessels whose cargo differs from the current plan"], "Assignments",
             moves or "No assignment changes", str(len(result["moves"]))),
    ]
    voyages = []
    for r in result["rows"]:
        was, now, delta = r["before"], r["after"], r["after_contribution"] - r["before_contribution"]
        tip = [f'{r["vessel_id"]} now: {was or "idle"}, {dollars(r["before_contribution"])}',
               f'Under the conditions: {now or "idle"}, {dollars(r["after_contribution"])}']
        if r["failed_checks"]:
            detail = f'{was} fails {_checks(r["failed_checks"])}, now {now or "idle"}'
            tip.append(f'{r["vessel_id"]} → {was} fails {_checks(r["failed_checks"])} at the contract minimum')
        elif was == now:
            detail = f'{now or "Idle"}, unchanged' + (f', {r["after_slack"]:.1f} days laycan slack' if now else "")
        else:
            detail = f'{now or "Idle"}, was {was or "idle"}'
        voyages.append(_row(tip, r["vessel_id"], detail, signed(delta) if was or now else "—",
                            "bad" if delta < -0.5 else "", cls="moved" if was != now else ""))
    affected = (f'<h4>Affected vessels</h4><ol class="alts whole">{"".join(voyages)}</ol>' if voyages else "")
    return f'<ol class="alts whole">{"".join(summary_rows)}</ol>{affected}'


def _round2_html(rows):
    body = []
    for r in rows:
        tone = ' class="bad"' if r["change"] < -0.5 else ""
        moved = ", ".join(f'{m["vessel_id"]} to {m["to"] or "idle"}' for m in r["moves"])
        allocation = f"Changes: {moved}" if r["allocation_changed"] else "Unchanged"
        if r["uncovered"]:
            allocation += f'. Uncovered {", ".join(r["uncovered"])}'
        change = "—" if r["kind"] == "base" else f'{signed(r["change"])}, {r["change_pct"]:+.1f}%'
        body.append(f'<tr><th scope="row">{e(r["scenario"])}<small>{e(r["when"])}</small></th>'
                    f'<td class="num">{e(dollars(r["contribution"]))}</td><td class="num"><span{tone}>{e(change)}</span></td>'
                    f'<td>{e(allocation)}</td></tr>')
    return ('<table class="scn-table" aria-label="Cargill Round 2 stress tests"><thead><tr>'
            '<th scope="col">Case and when it applies</th><th scope="col" class="num">Fleet contribution</th>'
            '<th scope="col" class="num">Change</th><th scope="col">Allocation</th></tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table>')


def scenarios_view(plan, note):
    """The Scenarios view. The Round 2 table is filled at the end of the run (finish_deferred),
    so the map and timeline draw first while it is computed the first time."""
    state = st.session_state
    conditions = active_conditions()
    controls = active_controls()
    with note:
        st.button("Add condition", key="scn_add", icon=":material/add:", type="tertiary",
                  on_click=_open_editor, args=(NEW,))
    with st.container(key="scenario_scroll"):
        st.html(f'<div class="avail alts-view"><h4 class="first">Conditions {help_icon(CONDITIONS_TIP)}</h4></div>')
        if conditions:
            _condition_rows(conditions)
            result = compare(plan["period"], conditions, controls)
            st.html(f'<div class="avail alts-view"><h4>Re-planned fleet {help_icon(RESULT_TIP)}</h4>'
                    f'{_result_html(result)}</div>')
        else:
            st.html('<div class="avail alts-view"><p>No conditions yet. Add one to re-plan the fleet with a delay or a '
                    'price change for one vessel or for the whole fleet.</p></div>')
        st.html(f'<div class="avail alts-view"><h4>Cargill Round 2 stress tests {help_icon(ROUND2_TIP)}</h4></div>')
        state[PENDING] = (st.empty(), plan["period"], controls)
    if "scn_editing" in state:
        _editor()


def finish_deferred():
    """Fill the Round 2 table left by scenarios_view in this run, if any. The first computation
    takes several seconds; by then the map, timeline and availability are drawn, and the previous
    view's stale rows are hidden by dashboard.css, so only the spinner waits."""
    pending = st.session_state.pop(PENDING, None)
    if not pending:
        return
    slot, period, controls = pending
    with slot.container():
        with st.spinner("Re-planning the fleet for 19 stress tests. This takes a few seconds the first time."):
            rows = scenario_table(period, controls=controls)
        st.html(f'<div class="avail alts-view">{_round2_html(rows)}</div>')
