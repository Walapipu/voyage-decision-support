"""Overview and Shippy apply edits to the same session-local fleet plan."""
import streamlit as st

from voyage.market import all_vessels
from voyage.plan import (
    DEFAULT_CONTROLS, RULES, _validate_pins, build_plan,
    plan_voyage, reassignment_controls, set_charter_policy, set_vessel_rule, swap_assignments,
)
from voyage.plan_insight import assistant_context


def active_controls():
    return st.session_state.get("fleet_controls", DEFAULT_CONTROLS)


def active_period():
    """The Overview pricing month; None is each cargo's laycan month."""
    return st.session_state.get("price_period")


def active_conditions():
    """The plan card's scenario conditions (voyage.scenarios.Condition), oldest first."""
    return tuple(st.session_state.get("scenario_conditions", ()))


def _edit(period, controls, action, vessel_id=None, *, cargo_id=None, other_vessel=None, rule=None):
    if action not in {"reset", "charter_rule"} and vessel_id not in all_vessels():
        raise ValueError("Choose a vessel from the plan editor.")
    if action == "rule":
        updated = set_vessel_rule(period, controls, vessel_id, rule)
        description = f"{vessel_id} rule set to {RULES[rule].lower()}."
    elif action == "charter_rule":
        updated = set_charter_policy(period, controls, rule)
        description = ("Charters are restricted to committed cargoes." if rule == "committed"
                       else "All charters can carry either cargo type.")
    elif action == "pin" and cargo_id:
        # The cargo moves to this vessel, so a pin holding it on another vessel is released.
        updated = _validate_pins(period, reassignment_controls(controls, vessel_id, cargo_id))
        description = f"Assigned {vessel_id} to {cargo_id}."
    elif action == "swap" and other_vessel:
        updated = swap_assignments(period, controls, vessel_id, other_vessel)
        description = f"Swapped the assignments of {vessel_id} and {other_vessel}."
    elif action == "unpin":
        updated = controls.without_pin(vessel_id)
        description = f"Released the assignment lock on {vessel_id}."
    elif action == "reset":
        updated = DEFAULT_CONTROLS
        description = "Restored the unrestricted recommended plan."
    else:
        raise ValueError("Specify an assignment, swap, or rule and the vessel or cargo it applies to.")

    return updated, description


def apply_plan_action(action, vessel_id=None, **values):
    return apply_plan_actions([dict(action=action, vessel_id=vessel_id, **values)])


def apply_plan_actions(edits):
    """Validate every requested move before publishing the new plan to this session."""
    state = st.session_state
    updated = active_controls()
    period = active_period()
    descriptions = []
    for edit in edits:
        updated, description = _edit(period, updated, **edit)
        descriptions.append(description)
    plan = build_plan(period, controls=updated)
    state.fleet_controls = updated
    state.plan_context = assistant_context(plan, active_conditions())
    focus = state.get("plan_focus")
    if focus:
        row = plan_voyage(plan, focus[0])
        state.plan_focus = (row["vessel_id"], row["cargo_id"]) if row else None
        if (state.get("selected_vessel"), state.get("selected_cargo")) == tuple(focus):
            state.selection_from_chat = {
                "selected_vessel": row["vessel_id"] if row else None,
                "selected_cargo": row["cargo_id"] if row else None,
                "selected_lift": row["lift"] if row else None,
            }
    covered = plan["committed"] - len(plan["uncovered"])
    return {"message": " ".join(descriptions), "covered": covered, "commitments": plan["committed"],
            "contribution": plan["contribution"]}
