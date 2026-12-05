"""Scenario conditions the desk sets on the Overview plan card, and the fleet re-planned under them.

A condition applies to one vessel (managed MF or market MV) or to the whole fleet. It holds a fuel
price change, a port cost change and extra days at any of four stages (Clarifications - Round 2,
answer 5: state when the delay occurs; a delay before arrival needs a fresh laycan check; fuel and
draft are rechecked at the affected stage):

  before arrival  extra ballast sailing at the vessel's economical ballast speed; laycan rechecked
  load wait       waiting at the load port after arrival: idle fuel and hire
  slower loading  more days loading: working-rate fuel and hire
  discharge wait  waiting at the discharge port: idle fuel and hire; the fuel is carried from
                  laden departure, so deadweight and draft are rechecked

Combination rule: a vessel's own condition replaces the whole-fleet values only for the fields it
sets (any nonzero value); fields it leaves at zero follow the whole-fleet condition. There is at
most one condition per target.
"""
from dataclasses import dataclass, fields, replace
from decimal import Decimal
from functools import lru_cache

from voyage.data import derived, load_tables
from voyage.decision import ballast_delay_nm
from voyage.engine import VoyageScenario
from voyage.market import all_cargoes, all_vessels
from voyage.plan import DEFAULT_CONTROLS, FleetScenario, _changes, _options, _row, build_plan, plan_voyage

# (field, editor label, phrase used in summaries)
STAGES = (
    ("ballast_delay_days", "Before arrival at load port", "before arrival at the load port"),
    ("idle_delay_days", "Waiting at load port", "waiting at the load port"),
    ("working_delay_days", "Slower loading", "slower loading"),
    ("discharge_delay_days", "Waiting at discharge", "waiting at discharge"),
)
PRICE_FIELDS = (("bunker_increase", "Fuel"), ("port_cost_increase", "Port costs"))
PRICE_RANGE = (-90.0, 200.0)   # percent; Cargill suggests -20 to +20 in 5-point steps
DELAY_RANGE = (0.0, 30.0)      # days; Cargill suggests 0 to 5 in one-day steps
WHOLE_FLEET = "Whole fleet"
HOW_DELAYS_COST = (
    "Before arrival: extra ballast sailing at the vessel's economical ballast speed, so it arrives "
    "later and laycan is checked again.\n"
    "Waiting at load port: idle fuel and hire after arrival.\n"
    "Slower loading: working-rate fuel and hire for the extra days.\n"
    "Waiting at discharge: idle fuel and hire. That fuel is carried from laden departure, so "
    "deadweight and draft are checked again.\n"
    "Every voyage is re-planned with its lift searched again under the condition.")
COMBINE_RULE = ("A vessel's own condition replaces the whole-fleet values only for the fields it sets. "
                "Fields it leaves at zero follow the whole-fleet condition.")


@dataclass(frozen=True)
class Condition:
    """One scenario condition. target is a vessel id, or None for the whole fleet. Price changes
    are fractions (0.1 = +10%); delays are days."""

    target: str | None = None
    bunker_increase: float = 0.0
    port_cost_increase: float = 0.0
    ballast_delay_days: float = 0.0
    idle_delay_days: float = 0.0
    working_delay_days: float = 0.0
    discharge_delay_days: float = 0.0

    def __post_init__(self):
        for f in fields(self)[1:]:
            object.__setattr__(self, f.name, float(getattr(self, f.name)))

    def values(self):
        """The fields this condition sets, as {field: value}."""
        return {f.name: getattr(self, f.name) for f in fields(self)[1:] if getattr(self, f.name)}


def make_condition(target, fuel_pct=0.0, port_pct=0.0, **delays):
    """A validated Condition from editor inputs: percentages and days. Raises ValueError."""
    if target is not None and target not in all_vessels():
        raise ValueError(f"Unknown vessel {target}. Choose a vessel from the data or the whole fleet.")
    low, high = PRICE_RANGE
    for label, value in (("Fuel price change", fuel_pct), ("Port cost change", port_pct)):
        if value is None or not low <= value <= high:
            raise ValueError(f"{label} must be between {low:+.0f}% and {high:+.0f}%.")
    known = {name for name, _, _ in STAGES}
    if delays.keys() - known:
        raise ValueError("Unknown delay stage.")
    low, high = DELAY_RANGE
    for name, label, _ in STAGES:
        days = delays.get(name) or 0.0
        if not low <= days <= high:
            raise ValueError(f"{label} must be between {low:g} and {high:g} days.")
    condition = Condition(target, round(fuel_pct / 100, 6), round(port_pct / 100, 6),
                          **{name: delays.get(name) or 0.0 for name in known})
    if not condition.values():
        raise ValueError("Set a price change or a delay, or cancel.")
    return condition


def _pct(value):
    return f"{value * 100:+.4g}%"


def _days(value):
    return f"{value:g} day{'s' if value != 1 else ''}"


def summary(condition):
    """Plain summary such as 'Fuel +10%, 2 days waiting at the load port'."""
    parts = [f"{label} {_pct(getattr(condition, name))}" for name, label in PRICE_FIELDS
             if getattr(condition, name)]
    parts += [f"{_days(getattr(condition, name))} {phrase}" for name, _, phrase in STAGES
              if getattr(condition, name)]
    return ", ".join(parts) or "No change"


def target_label(condition):
    return condition.target or WHOLE_FLEET


NEW = "new"


def upsert(conditions, condition, replacing=NEW):
    """The conditions with `condition` added (replacing=NEW) or put in place of the one whose
    target is `replacing` (a vessel id, or None for the whole fleet). One condition per target:
    a second one for the same target raises ValueError."""
    others = conditions if replacing == NEW else [c for c in conditions if c.target != replacing]
    if any(c.target == condition.target for c in others):
        raise ValueError(f"{target_label(condition)} already has a condition. Edit that one instead.")
    if replacing == NEW:
        return (*conditions, condition)
    return tuple(condition if c.target == replacing else c for c in conditions)


def remove(conditions, target):
    return tuple(c for c in conditions if c.target != target)


def to_whole_fleet(conditions, target):
    """Copy one vessel's values to the whole-fleet condition, replacing any it had. The vessel
    keeps its own condition."""
    source = next(c for c in conditions if c.target == target)
    fleet = replace(source, target=None)
    rest = tuple(c for c in conditions if c.target is not None)
    return (fleet, *rest)


def _engine_scenario(vessel_id, values, tables):
    stress = {k: Decimal(str(v)) for k, v in values.items() if k != "ballast_delay_days"}
    if values.get("ballast_delay_days"):
        stress["additional_ballast_nm"] = ballast_delay_nm(tables, vessel_id, values["ballast_delay_days"])
    return VoyageScenario(**stress)


def fleet_scenario(conditions):
    """The scenario the fleet planner runs under these conditions: None when there are none, a
    plain VoyageScenario when one whole-fleet condition applies the same way to every vessel,
    otherwise a FleetScenario with each affected vessel's combined values (COMBINE_RULE). A delay
    before arrival is converted per vessel, so a whole-fleet one gives every vessel an entry."""
    if not conditions:
        return None
    tables = load_tables()
    fleet = next((c.values() for c in conditions if c.target is None), {})
    own = {c.target: c.values() for c in conditions if c.target is not None}
    if not own and "ballast_delay_days" not in fleet:
        return _engine_scenario(None, fleet, tables)
    vessels = all_vessels() if "ballast_delay_days" in fleet else own
    by_vessel = tuple((v, _engine_scenario(v, {**fleet, **own.get(v, {})}, tables)) for v in sorted(vessels))
    default = None if "ballast_delay_days" in fleet or not fleet else _engine_scenario(None, fleet, tables)
    return FleetScenario(default, by_vessel)


def _covered(plan):
    return plan["committed"] - len(plan["uncovered"])


@derived
@lru_cache(maxsize=32)
def compare(period, conditions, controls=DEFAULT_CONTROLS):
    """The fleet re-planned under the conditions against the current plan (same rules and pins).

    Returns totals, coverage, the assignments that change, and one row per affected vessel (those
    the conditions name, every vessel for a whole-fleet condition, and any vessel that moves): its
    voyage before and after and, when its current pairing no longer passes, the checks it fails
    at the contract minimum. With pins that cannot hold under the conditions, returns an error and
    the failing pinned pairings."""
    base = build_plan(period, controls=controls)
    scenario = fleet_scenario(conditions)
    targets = {c.target for c in conditions}
    affected = sorted(all_vessels()) if None in targets else sorted(targets)
    try:
        plan = build_plan(period, scenario, controls=controls)
    except ValueError as exc:
        options = _options(period, scenario)[0]
        pins = [{"vessel_id": v, "cargo_id": c, "failed_checks": _failed(v, c, period, scenario)}
                for v, c in controls.pins if c is not None and (v, c) not in options]
        return {"error": str(exc), "pins": pins, "base": base}
    before = {v["vessel_id"]: v["cargo_id"] for v in base["voyages"]}
    after = {v["vessel_id"]: v["cargo_id"] for v in plan["voyages"]}
    options = _options(period, scenario)[0]
    moves = _changes(before, after)
    affected = sorted(set(affected) | {m["vessel_id"] for m in moves})
    rows = []
    for vessel in affected:
        was, now = plan_voyage(base, vessel), plan_voyage(plan, vessel)
        if not was and not now and None in targets:
            continue
        failed = []
        if was and (vessel, was["cargo_id"]) not in options:
            failed = _failed(vessel, was["cargo_id"], period, scenario)
        rows.append({"vessel_id": vessel, "before": was and was["cargo_id"], "after": now and now["cargo_id"],
                     "before_contribution": was["contribution"] if was else 0.0,
                     "after_contribution": now["contribution"] if now else 0.0,
                     "after_slack": now["slack"] if now else None, "failed_checks": failed})
    change = plan["contribution"] - base["contribution"]
    return {"error": None, "base": base, "plan": plan, "contribution": plan["contribution"],
            "base_contribution": base["contribution"], "change": change,
            "change_pct": 100 * change / base["contribution"] if base["contribution"] else 0.0,
            "covered": _covered(plan), "base_covered": _covered(base), "committed": plan["committed"],
            "uncovered": plan["uncovered"], "moves": moves, "rows": rows}


def _failed(vessel, cargo, period, scenario):
    low = float(all_cargoes()[cargo]["minimum_quantity_tonnes"])
    return list(_row(vessel, cargo, low, period, scenario)["failed_checks"]) or ["no feasible lift"]


def context_line(period, conditions, controls=DEFAULT_CONTROLS):
    """One line for the assistant's context: the active conditions and the fleet result."""
    if not conditions:
        return ""
    listed = "; ".join(f"{target_label(c)}: {summary(c)}" for c in conditions)
    result = compare(period, conditions, controls)
    if result["error"]:
        return f"Scenario conditions on the plan card ({listed}) cannot hold with the pinned assignments: {result['error']}"
    moves = ", ".join(f'{m["vessel_id"]} {m["from"] or "idle"} to {m["to"] or "idle"}' for m in result["moves"]) or "none"
    return (f"Scenario conditions on the plan card ({listed}). Combination rule: {COMBINE_RULE} "
            f"Re-planned fleet contribution after hire ${result['contribution']:,.0f} against "
            f"${result['base_contribution']:,.0f} in the current plan ({result['change']:+,.0f}, "
            f"{result['change_pct']:+.1f}%), {result['covered']} of {result['committed']} commitments covered, "
            f"assignments that change: {moves}")
