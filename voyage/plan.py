"""Recommended fleet plan, built from the voyage engine.

Each vessel takes at most one voyage: a committed cargo (CC) or a market cargo (MC).
Owned and chartered-in market vessels can carry either kind of cargo unless restricted.
Market hire and market freight are the stated assumptions in voyage.market.

The search is exhaustive: coverage first, then total contribution. An owned vessel left idle
contributes zero; the comparison does not put voyages of different lengths on a common horizon.

Every function takes an optional engine.VoyageScenario (bunker price change, load-port idle or
working delay, discharge-port delay, extra ballast, port-cost change). The scenario is applied
to every voyage and the plan is re-optimised, lifts included: Clarifications - Round 2, answer 5.
A FleetScenario instead gives chosen vessels their own VoyageScenario, so a delay to one vessel
re-plans the fleet with only that vessel's voyages repriced. The default (None) is the base case.
"""
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import lru_cache

from voyage.data import derived, index, load_tables
from voyage.decision import GAP_PARTS, max_loadable_lift, present, within_load_limits
from voyage.engine import calculate, VoyageScenario
from voyage.market import all_cargoes, all_vessels
from voyage.policy import load_policy

TIGHT_SLACK_DAYS = 3.0      # planning buffer; arrival at laycan close still passes the engine check
DRAFT_AT_LIMIT_M = 0.05     # summer-draft headroom within this of the required margin
STAGES = ("ballast", "wait", "load", "laden", "discharge")
RULES = {"any": "Any cargo", "committed": "Committed only", "market": "Market only", "idle": "Idle"}


@dataclass(frozen=True)
class PlanControls:
    """Session edits, stored as sorted tuples so equivalent edits share a cache key."""

    rules: tuple[tuple[str, str], ...] = ()
    pins: tuple[tuple[str, str | None], ...] = ()
    charter_rule: str = "any"

    def without_pin(self, vessel_id):
        return replace(self, pins=tuple(pair for pair in self.pins if pair[0] != vessel_id))


DEFAULT_CONTROLS = PlanControls()


def _allows(rule, cargo, committed):
    if cargo is None:
        return True
    return (rule == "any" or rule == "committed" and cargo in committed
            or rule == "market" and cargo not in committed)


def _charter_allows(controls, vessel, cargo, hired, committed):
    return vessel not in hired or _allows(controls.charter_rule, cargo, committed)


def _has_conflicting_cargoes(pins):
    assigned = [cargo for cargo in pins.values() if cargo is not None]
    return len(set(assigned)) != len(assigned)


def _utc(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


_cargoes, _vessels = all_cargoes, all_vessels


@dataclass(frozen=True)
class FleetScenario:
    """Stress cases that differ by vessel. by_vessel gives listed vessels their own
    engine.VoyageScenario; every other vessel uses default (None is the base case). An entry
    replaces default for its vessel; voyage.scenarios.fleet_scenario builds the entries from the
    desk's conditions, combining a vessel's own condition with the whole-fleet one field by field.
    Hashable, so plans under it are cached like plans under a single VoyageScenario."""

    default: VoyageScenario | None = None
    by_vessel: tuple[tuple[str, VoyageScenario], ...] = ()

    def for_vessel(self, vessel_id):
        return dict(self.by_vessel).get(vessel_id, self.default)


def vessel_scenario(scenario, vessel_id):
    """The engine.VoyageScenario one vessel's voyages run under: a plain VoyageScenario (or None)
    applies to every vessel; a FleetScenario may give this vessel its own."""
    return scenario.for_vessel(vessel_id) if isinstance(scenario, FleetScenario) else scenario


@derived
@lru_cache(maxsize=8192)
def _voyage_row(vessel_id, cargo_id, lift, period, scenario=None):
    return present(calculate(vessel_id, cargo_id, lift, period, load_policy(), scenario=scenario))


def _row(vessel_id, cargo_id, lift, period, scenario=None):
    return _voyage_row(vessel_id, cargo_id, lift, period, vessel_scenario(scenario, vessel_id))


def best_voyage(vessel_id, cargo_id, period, scenario=None):
    """_best_voyage under the scenario this vessel's voyages run under (see vessel_scenario)."""
    return _best_voyage(vessel_id, cargo_id, period, vessel_scenario(scenario, vessel_id))


@derived
@lru_cache(maxsize=1024)
def _best_voyage(vessel_id, cargo_id, period, scenario=None):
    """Highest-contribution feasible lift inside the contract range, or None.

    Deadweight and draft only tighten as the lift grows, so the largest lift that
    passes them is found by bisection; the contract min, nominal, max and any freight
    threshold are tried as well and the best feasible row wins."""
    cargo = _cargoes()[cargo_id]
    low, high = float(cargo["minimum_quantity_tonnes"]), float(cargo["maximum_quantity_tonnes"])
    lifts = {low, float(cargo["nominal_quantity_tonnes"]), high}
    threshold = float(cargo["special_freight_threshold_tonnes"] or 0)
    if low < threshold < high:
        lifts.add(threshold)
    top = max_loadable_lift(lambda lift: within_load_limits(_row(vessel_id, cargo_id, lift, period, scenario)), low, high)
    if top is not None:
        lifts.add(float(top))
    rows = [_row(vessel_id, cargo_id, lift, period, scenario) for lift in sorted(lifts) if low <= lift <= high]
    feasible = [r for r in rows if r["feasible"]]
    return max(feasible, key=lambda r: r["voyage_contribution_usd"]) if feasible else None


def _flags(row):
    excess = row["draft_margin_m"] - row["required_summer_draft_margin_m"]
    if row["port_draft_policy"] == "exclude":
        excess = min(excess, *(port["headroom_m"] - port["required_margin_m"] for port in row["port_draft_checks"]))
    draft_limited = excess < DRAFT_AT_LIMIT_M
    tight = row["laycan_slack_days"] < TIGHT_SLACK_DAYS
    return draft_limited, tight


def _voyage(row, vessel, cargo, ports):
    start = _utc(vessel["available_from_utc"])
    days = dict(zip(STAGES, (row["ballast_days"], row["laycan_wait_days"], row["loading_days"],
                             row["laden_days"], row["discharge_days"])))
    draft_limited, tight = _flags(row)
    load, discharge = ports[cargo["load_port"]], ports[cargo["discharge_port"]]
    return {"vessel_id": vessel["vessel_id"], "cargo_id": cargo["cargo_id"],
            "owned": vessel["vessel_id"].startswith("MF"), "market_cargo": cargo["cargo_id"].startswith("MC"),
            "load_port": cargo["load_port"], "discharge_port": cargo["discharge_port"],
            "origin_port": vessel["current_port"],
            "route": f'{load["port_name"]} → {discharge["port_name"]}',
            "lift": row["selected_lift_tonnes"], "tce": row["tce_usd_per_day"],
            "contribution": row["voyage_contribution_usd"], "bunker_cost": row["bunker_cost_usd"],
            "hire": float(vessel["hire_rate_usd_per_day"]),
            "freight_rate": float(cargo["contract_freight_rate_usd_per_tonne"]),
            "slack": row["laycan_slack_days"], "draft_limited": draft_limited, "tight": tight,
            "start": start, "days": days, "end": start + timedelta(days=row["voyage_days"]),
            "laycan": (_utc(cargo["laycan_start_utc"]), _utc(cargo["laycan_end_utc"])),
            "row": row}


@derived
@lru_cache(maxsize=16)
def _options(period, scenario=None):
    """Best feasible voyage for every pairing the plan may use, keyed (vessel, cargo)."""
    tables = load_tables()
    owned = tuple(v["vessel_id"] for v in tables["managed_vessels"])
    hired = tuple(v["vessel_id"] for v in tables["market_vessels"])
    committed = tuple(c["cargo_id"] for c in tables["committed_cargoes"])
    market = tuple(c["cargo_id"] for c in tables["market_cargoes"])
    pairs = [(v, c) for v in owned + hired for c in committed + market]
    rows = {pair: best_voyage(*pair, period, scenario) for pair in pairs}
    return {pair: row for pair, row in rows.items() if row is not None}, owned, hired, committed


def _contribution(row):
    return float(row["voyage_contribution_usd"])


@derived
@lru_cache(maxsize=4096)
def optimise(period, exclude=frozenset(), force=None, scenario=None, *, controls=DEFAULT_CONTROLS):
    """Best assignment {vessel_id: cargo_id} with its score (committed covered, total contribution).

    exclude: pairings that may not be used. force: one (vessel, cargo) pairing that must be used.
    scenario: an engine.VoyageScenario applied to every voyage, or a FleetScenario that varies by
    vessel; the rules and pins still hold.
    Returns None when the pins and any forced pairing cannot be satisfied together."""
    options, owned, hired, committed = _options(period, scenario)
    usable = {pair: row for pair, row in options.items() if pair not in exclude}
    return _best_assignment(usable, owned, hired, committed, force, controls)


def _best_assignment(usable, owned, hired, committed, force, controls=DEFAULT_CONTROLS):
    vessels = owned + hired
    rules, pins = dict(controls.rules), dict(controls.pins)
    if force:
        vessel, cargo = force
        if vessel in pins and pins[vessel] != cargo:
            return None
        pins[vessel] = cargo
    if pins.keys() - set(vessels) or _has_conflicting_cargoes(pins):
        return None
    fixed = {v: c for v, c in pins.items() if c is not None}
    if any((v, c) not in usable or not _allows(rules.get(v, "any"), c, committed)
           or not _charter_allows(controls, v, c, hired, committed) for v, c in fixed.items()):
        return None

    reserved = set(fixed.values())
    available = sorted({cargo for vessel, cargo in usable if cargo not in reserved and vessel not in pins})
    cargo_bit = {cargo: 1 << i for i, cargo in enumerate(available)}
    committed_bits = sum(cargo_bit.get(cargo, 0) for cargo in committed)
    pinned_value = sum(_contribution(usable[pair]) for pair in fixed.items())
    pinned_cover = sum(cargo in committed for cargo in reserved)

    # For a given set of assigned cargoes, only the best contribution matters:
    # future vessels have the same available cargoes regardless of earlier assignments.
    states = {0: (0.0, ())}
    for vessel in sorted(set(vessels) - pins.keys()):
        choices = [(cargo, cargo_bit[cargo], _contribution(usable[vessel, cargo]))
                   for cargo in available if (vessel, cargo) in usable
                   and _allows(rules.get(vessel, "any"), cargo, committed)
                   and _charter_allows(controls, vessel, cargo, hired, committed)]
        updated = states.copy()
        for mask, (total, assignment) in states.items():
            for cargo, bit, contribution in choices:
                if mask & bit:
                    continue
                next_mask = mask | bit
                next_total = total + contribution
                previous = updated.get(next_mask)
                if previous is None or next_total > previous[0]:
                    updated[next_mask] = (next_total, assignment + ((vessel, cargo),))
        states = updated
    mask, (total, assignment) = max(
        states.items(), key=lambda item: ((item[0] & committed_bits).bit_count(), item[1][0])
    )
    score = pinned_cover + (mask & committed_bits).bit_count(), pinned_value + total
    return score, dict(sorted((*fixed.items(), *assignment)))


def _active_assignment(period, controls, scenario=None):
    active = optimise(period, scenario=scenario, controls=controls)
    if active is None:
        raise ValueError("The pinned assignments cannot be used together with the current data and rules.")
    return active


def _rule_reasons(controls, vessel, cargo, hired, committed):
    vessel_rule = dict(controls.rules).get(vessel, "any")
    reasons = []
    if not _allows(vessel_rule, cargo, committed):
        reasons.append(f"{vessel} rule is {RULES[vessel_rule].lower()}.")
    if not _charter_allows(controls, vessel, cargo, hired, committed):
        reasons.append("Charter policy allows committed cargoes only.")
    return reasons


def _pin_reasons(controls, vessel, cargo):
    reasons = []
    for pinned_vessel, pinned_cargo in controls.pins:
        if pinned_vessel == vessel and pinned_cargo != cargo:
            destination = pinned_cargo if pinned_cargo is not None else "idle"
            reasons.append(f"{vessel} is pinned to {destination}.")
        elif cargo is not None and cargo == pinned_cargo and pinned_vessel != vessel:
            reasons.append(f"{cargo} is pinned to {pinned_vessel}.")
    return reasons


def _validate_pins(period, controls):
    options, owned, hired, committed = _options(period)
    if _has_conflicting_cargoes(dict(controls.pins)):
        raise ValueError("A cargo cannot be pinned to more than one vessel.")
    for vessel, cargo in controls.pins:
        if vessel not in owned + hired:
            raise ValueError(f"Unknown vessel {vessel}.")
        if cargo is None:
            continue
        if cargo not in _cargoes():
            raise ValueError(f"Unknown cargo {cargo}.")
        reasons = _rule_reasons(controls, vessel, cargo, hired, committed)
        if (vessel, cargo) not in options:
            reasons.extend(why_not(vessel, cargo, period))
        if reasons:
            raise ValueError(f"{vessel} cannot carry {cargo}. " + " ".join(reasons))
    return controls


def set_charter_policy(period, controls, rule):
    """Limit chartered-in vessels to committed cargoes or allow all cargoes."""
    if rule not in {"any", "committed"}:
        raise ValueError(f"Unknown charter policy {rule}.")
    return _validate_pins(period, replace(controls, charter_rule=rule))


def set_vessel_rule(period, controls, vessel_id, rule):
    if vessel_id not in _vessels():
        raise ValueError(f"Unknown vessel {vessel_id}.")
    if rule not in RULES:
        raise ValueError(f"Unknown vessel rule {rule}.")
    rules = dict(controls.rules)
    if rule == "any":
        rules.pop(vessel_id, None)
    else:
        rules[vessel_id] = rule
    return _validate_pins(period, replace(controls, rules=tuple(sorted(rules.items()))))


def pin_assignment(period, controls, vessel_id, cargo_id):
    """Set or replace one vessel's pin. A cargo value of None keeps the vessel idle."""
    pins = dict(controls.pins)
    pins[vessel_id] = cargo_id
    return _validate_pins(period, replace(controls, pins=tuple(sorted(pins.items()))))


def swap_assignments(period, controls, vessel_a, vessel_b):
    """Exchange two current assignments, fixing both outcomes while reoptimising the rest."""
    if vessel_a == vessel_b or any(v not in _vessels() for v in (vessel_a, vessel_b)):
        raise ValueError("Choose two different vessels.")
    _, active = _active_assignment(period, controls)
    cargo_a, cargo_b = active.get(vessel_a), active.get(vessel_b)
    if cargo_a is None and cargo_b is None:
        raise ValueError("At least one vessel must have an assigned cargo.")
    pins = dict(controls.pins)
    pins.update({vessel_a: cargo_b, vessel_b: cargo_a})
    return _validate_pins(period, replace(controls, pins=tuple(sorted(pins.items()))))


@derived
@lru_cache(maxsize=16)
def build_plan(period=None, scenario=None, *, controls=DEFAULT_CONTROLS):
    tables = load_tables()
    ports = index(tables["ports"], "port_code")
    options = _options(period, scenario)[0]
    _, assignment = _active_assignment(period, controls, scenario)
    vessels, cargoes = _vessels(), _cargoes()
    voyages = sorted((_voyage(options[v, c], vessels[v], cargoes[c], ports) for v, c in assignment.items()),
                     key=lambda v: v["start"] + timedelta(days=v["days"]["ballast"] + v["days"]["wait"]))
    planned = {v["vessel_id"]: v for v in voyages}
    availability = sorted(
        ({"vessel_id": vid, "free": planned[vid]["end"], "port": ports[planned[vid]["discharge_port"]]["port_name"],
          "after": planned[vid]["cargo_id"]} if vid in planned else
         {"vessel_id": vid, "free": _utc(v["available_from_utc"]), "port": ports[v["current_port"]]["port_name"], "after": None}
         for vid, v in index(tables["managed_vessels"], "vessel_id").items()), key=lambda a: a["free"])
    chartered = [{"vessel_id": v["vessel_id"], "redelivery": v["end"], "port": ports[v["discharge_port"]]["port_name"],
                  "after": v["cargo_id"], "hire": v["hire"]} for v in voyages if not v["owned"]]
    fivetc = {r["period"]: float(r["reference_value"]) for r in tables["ffa_reference"] if r["route_code"] == "5TC_USD_PER_DAY"}
    tightest = min(voyages, key=lambda v: v["slack"], default=None)
    committed = [c["cargo_id"] for c in tables["committed_cargoes"]]
    return {"period": period, "scenario": scenario, "voyages": voyages, "availability": availability,
            "uncovered": [c for c in committed if c not in assignment.values()],
            "unassigned": [c for c in cargoes if c not in assignment.values()],
            "committed": len(committed),
            "contribution": sum(v["contribution"] for v in voyages),
            "avg_tce": sum(v["tce"] for v in voyages) / len(voyages) if voyages else None,
            # Days-weighted alternative (Settings): fleet cashflow before hire ÷ fleet voyage days.
            "fleet_tce": (sum(float(v["row"]["voyage_cashflow_usd"]) for v in voyages)
                          / sum(float(v["row"]["voyage_days"]) for v in voyages)) if voyages else None,
            "bunker_cost": sum(v["bunker_cost"] for v in voyages),
            "tightest": tightest, "fivetc": fivetc.get(period), "chartered": chartered,
            "computed": datetime.now().astimezone(), "controls": controls}


def _changes(base, other):
    """How another assignment differs from the plan, one entry per vessel that moves."""
    return [{"vessel_id": v, "from": base.get(v), "to": other.get(v)}
            for v in sorted(set(base) | set(other)) if base.get(v) != other.get(v)]


def why_not(vessel_id, cargo_id, period, scenario=None, *, controls=DEFAULT_CONTROLS):
    """Checks a pairing fails, tried at the contract minimum lift."""
    options, _, hired, committed = _options(period, scenario)
    reasons = (_rule_reasons(controls, vessel_id, cargo_id, hired, committed)
               + _pin_reasons(controls, vessel_id, cargo_id))
    if (vessel_id, cargo_id) in options:
        return reasons
    cargo = _cargoes()[cargo_id]
    row = _row(vessel_id, cargo_id, float(cargo["minimum_quantity_tonnes"]), period, scenario)
    return reasons + (list(row["failed_checks"]) or ["no feasible lift"])


@derived
@lru_cache(maxsize=512)
def what_if(period, vessel_id, cargo_id, scenario=None, *, controls=DEFAULT_CONTROLS):
    """The best plan that includes this pairing, against the recommended plan."""
    base = _active_assignment(period, controls, scenario)
    reasons = why_not(vessel_id, cargo_id, period, scenario, controls=controls)
    if reasons:
        return {"feasible": False, "reasons": reasons}
    forced = optimise(period, force=(vessel_id, cargo_id), scenario=scenario, controls=controls)
    if forced is None:
        return {"feasible": False, "reasons": ["no allocation includes this pairing"]}
    count = len(_options(period, scenario)[3])
    return {"feasible": True, "delta": forced[0][1] - base[0][1], "covered": forced[0][0],
            "committed": count, "covers_all": forced[0][0] == count, "changes": _changes(base[1], forced[1])}


def reassignment_controls(controls, vessel_id, cargo_id):
    """Controls that put a vessel on a cargo: it is pinned there, and a pin holding the cargo on
    another vessel is released, since the cargo moves. Other pins and rules stay."""
    pins = {v: c for v, c in controls.pins if not (c == cargo_id and v != vessel_id)}
    pins[vessel_id] = cargo_id
    return replace(controls, pins=tuple(sorted(pins.items())))


@derived
@lru_cache(maxsize=1024)
def reassignment(period, vessel_id, cargo_id, *, controls=DEFAULT_CONTROLS):
    """Put a vessel on a cargo and re-plan everything else around it, against the current plan.

    A straight swap fails when the cargo's current vessel cannot take the incoming vessel's cargo;
    here the plan search places the displaced vessel and cargo instead (another vessel, another cargo,
    idle or unassigned). Refused when no plan works with the other pins and rules, or when the move
    would leave a committed cargo uncovered that the current plan covers."""
    base = _active_assignment(period, controls)
    reasons = why_not(vessel_id, cargo_id, period, controls=replace(controls, pins=()))
    if reasons:
        return {"feasible": False, "reasons": reasons}
    result = optimise(period, controls=reassignment_controls(controls, vessel_id, cargo_id))
    if result is None:
        return {"feasible": False, "reasons": ["no plan carries it with the other pins and rules"]}
    (covered, total), assignment = result
    options, _, _, committed = _options(period)
    lost = [c for c in committed if c in base[1].values() and c not in assignment.values()]
    changes = [{**change, "slack": options[change["vessel_id"], change["to"]]["laycan_slack_days"]
                if change["to"] else None} for change in _changes(base[1], assignment)]
    return {"feasible": not lost,
            "reasons": [f"{', '.join(lost)} would be left uncovered"] if lost else [],
            "delta": total - base[0][1], "covered": covered, "committed": len(committed),
            "slack": options[vessel_id, cargo_id]["laycan_slack_days"], "changes": changes}


@derived
@lru_cache(maxsize=128)
def unassigned_cargo(period, cargo_id, scenario=None, *, controls=DEFAULT_CONTROLS):
    """Explain an omitted cargo against the same candidate pool and plan objective."""
    options, owned, hired, committed = _options(period, scenario)
    low = float(_cargoes()[cargo_id]["minimum_quantity_tonnes"])
    baseline, _ = _active_assignment(period, controls, scenario)
    best = None
    rejected = []
    late = []
    for vessel in owned + hired:
        pair = (vessel, cargo_id)
        reasons = (_rule_reasons(controls, vessel, cargo_id, hired, committed)
                   + _pin_reasons(controls, vessel, cargo_id))
        if pair in options and not reasons:
            score, assignment = optimise(period, force=pair, scenario=scenario, controls=controls)
            if best is None or score > best["score"]:
                best = {"score": score, "vessel": vessel, "row": options[pair], "assignment": assignment}
        else:
            row = _row(vessel, cargo_id, low, period, scenario)
            rejected.append({**row, "failed_checks": [*row["failed_checks"], *reasons]})
            if not reasons and row["failed_checks"] == ["laycan"]:
                late.append(row)

    recovery = None
    if cargo_id in committed:
        # Moving only the closing time changes eligibility, not arrival, waiting, prices or costs.
        # Only one vessel can take this cargo, so testing each late candidate individually suffices.
        for row in sorted(late, key=lambda r: r["arrival_at_load_utc"]):
            pair = (row["vessel_id"], cargo_id)
            score, _ = _best_assignment({**options, pair: row}, owned, hired, committed, pair, controls)
            if score[0] > baseline[0]:
                recovery = {"row": row, "covered": score[0]}
                break
    return {"minimum": low, "best": best, "rejected": rejected, "recovery": recovery}


@derived
@lru_cache(maxsize=16)
def alternatives(period=None, scenario=None, *, controls=DEFAULT_CONTROLS):
    """What each planned pairing is worth and the effect of swapping active voyages."""
    _, owned, _, _ = _options(period, scenario)
    (covered, total), assignment = _active_assignment(period, controls, scenario)
    pins = dict(controls.pins)
    worth = []
    for vessel, cargo in assignment.items():
        other = optimise(period, exclude=frozenset({(vessel, cargo)}), scenario=scenario, controls=controls)
        same_cover = other is not None and other[0][0] == covered
        worth.append({"vessel_id": vessel, "cargo_id": cargo, "locked": vessel in pins,
                      "given_up": total - other[0][1] if same_cover else None,
                      "changes": _changes(assignment, other[1]) if same_cover else []})
    swaps = []
    active = list(assignment)
    for i, a in enumerate(active):
        for b in active[i + 1:]:
            ca, cb = assignment[a], assignment[b]
            entry = {"pair": (a, b), "cargoes": (ca, cb), "feasible": True}
            swap_base = controls.without_pin(a).without_pin(b)
            reasons = {f"{v} → {c}": reasons for v, c in ((a, cb), (b, ca))
                       if (reasons := why_not(v, c, period, scenario, controls=swap_base))}
            if reasons:
                entry.update(feasible=False, reasons=reasons)
            else:
                updated = swap_assignments(period, controls, a, b)
                (swap_covered, swap_total), swapped = _active_assignment(period, updated, scenario)
                entry.update(delta=swap_total - total, covered=swap_covered, changes=_changes(assignment, swapped))
            swaps.append(entry)
    return {"worth": sorted(worth, key=lambda w: -(w["given_up"] or 0)), "swaps": swaps,
            "idle": [v for v in owned if v not in assignment]}


def plan_voyage(plan, vessel_id):
    return next((v for v in plan["voyages"] if v["vessel_id"] == vessel_id), None)


def plan_summary(plan):
    """The active fleet plan and constraints for the assistant's context."""
    lines = [f'{v["vessel_id"]} → {v["cargo_id"]} {v["route"]}, lift {v["lift"]:,.0f} t, TCE ${v["tce"]:,.0f}/day, '
             f'contribution ${v["contribution"]:,.0f}, laycan slack {v["slack"]:.1f} days'
             + ("" if v["owned"] else ", chartered-in market vessel")
             + (", market cargo at assumed freight" if v["market_cargo"] else "")
             + (", draft at limit" if v["draft_limited"] else "") for v in plan["voyages"]]
    idle = [a["vessel_id"] for a in plan["availability"] if a["after"] is None]
    if idle:
        lines.append(f'Unassigned owned vessels: {", ".join(idle)}')
    if plan["uncovered"]:
        lines.append(f'Uncovered cargoes: {", ".join(plan["uncovered"])}')
    lines.append(controls_summary(plan.get("controls", DEFAULT_CONTROLS)))
    return "; ".join(lines)


def controls_summary(controls):
    policy = "committed cargoes only" if controls.charter_rule == "committed" else "either cargo type"
    lines = [f"Charter policy allows {policy}"]
    if controls.rules:
        rules = ", ".join(f"{vessel} {RULES[rule].lower()}" for vessel, rule in controls.rules)
        lines.append(f"Vessel rules: {rules}")
    if controls.pins:
        pins = ", ".join(f"{vessel} to {cargo or 'idle'}" for vessel, cargo in controls.pins)
        lines.append(f"Pinned assignments: {pins}")
    return "; ".join(lines)


# ---- Scenarios at fleet level (Clarifications - Round 2, answers 5 and 6) -------------------

# Cargill: fuel price -20% to +20% in 5% steps; 0-5 extra days in one-day steps; loading and
# discharge delays tested separately; one combined example (10% higher fuel and one extra day).
FUEL_STEPS = tuple(x / 100 for x in range(-20, 25, 5) if x)
DELAY_DAYS = (1, 2, 3, 4, 5)


def round2_scenarios():
    """(label, kind, VoyageScenario) for the base case and Cargill's suggested stress tests."""
    out = [("Base case", "base", None)]
    out += [(f"Fuel price {x:+.0%}", "fuel price", VoyageScenario(bunker_increase=str(x))) for x in FUEL_STEPS]
    out += [(f"Loading delay +{d} day{'s' * (d > 1)}", "loading delay", VoyageScenario(idle_delay_days=d)) for d in DELAY_DAYS]
    out += [(f"Discharge delay +{d} day{'s' * (d > 1)}", "discharge delay", VoyageScenario(discharge_delay_days=d)) for d in DELAY_DAYS]
    out += [("Fuel +10% and loading delay +1 day", "combined", VoyageScenario(bunker_increase="0.10", idle_delay_days=1))]
    return out


ROUND2_TIMING = {
    "base": "No change",
    "fuel price": "Every tonne of fuel burned on the voyage",
    "loading delay": "Waiting at the load port after arrival, idle fuel and hire",
    "discharge delay": "Waiting at the discharge port, idle fuel and hire; fuel carried from laden departure",
    "combined": "Fuel on every leg, plus one day waiting at the load port after arrival",
}


@derived
@lru_cache(maxsize=8)
def scenario_table(period=None, *, controls=DEFAULT_CONTROLS):
    """The base plan re-optimised under each Round 2 scenario, with what moved.

    Three outcomes are kept apart: the change in contribution, whether the allocation changes,
    and whether committed-cargo coverage changes. Each row states when its delay occurs.
    Cached: the 19 re-plans take several seconds."""
    base = build_plan(period, controls=controls)
    base_assign = {v["vessel_id"]: v["cargo_id"] for v in base["voyages"]}
    rows = []
    for label, kind, scenario in round2_scenarios():
        plan = build_plan(period, scenario, controls=controls)
        assign = {v["vessel_id"]: v["cargo_id"] for v in plan["voyages"]}
        rows.append({"scenario": label, "kind": kind, "when": ROUND2_TIMING[kind], "contribution": plan["contribution"],
                     "change": plan["contribution"] - base["contribution"],
                     "change_pct": 100 * (plan["contribution"] - base["contribution"]) / base["contribution"],
                     "committed_covered": plan["committed"] - len(plan["uncovered"]), "uncovered": plan["uncovered"],
                     "allocation_changed": assign != base_assign, "moves": _changes(base_assign, assign),
                     "tightest": plan["tightest"]})
    return rows


def runner_up_plan(period=None, scenario=None, *, controls=DEFAULT_CONTROLS):
    """The best plan that differs from the recommended one, and the contribution gap to it.

    Every owned vessel either sails or stays idle and every committed cargo is covered in the
    base plan, so any other plan must drop at least one of its pairings; the best such plan is
    found by excluding each pairing in turn."""
    (score, assignment) = _active_assignment(period, controls, scenario)
    best = None
    for pair in assignment.items():
        other = optimise(period, exclude=frozenset({pair}), scenario=scenario, controls=controls)
        if other and (best is None or other[0] > best[0]):
            best = other
    if best is None:
        return None
    return {"assignment": best[1], "covered": best[0][0], "contribution": best[0][1],
            "gap_usd": score[1] - best[0][1], "gap_pct": 100 * (score[1] - best[0][1]) / score[1],
            "moves": _changes(assignment, best[1])}



def assignment_totals(period, assignment, scenario=None):
    """Fleet totals of an assignment {vessel: cargo}: the money parts of contribution and the
    ballast distance, days and tonnes behind them. Each pairing uses its best feasible lift."""
    options = _options(period, scenario)[0]
    rows = [options[pair] for pair in assignment.items()]
    totals = {"freight_net_usd": sum(r["freight_revenue_usd"] - r["commission_usd"] for r in rows)}
    for key, _, _ in GAP_PARTS[1:]:
        totals[key] = sum(r[key] for r in rows)
    totals.update(contribution_usd=sum(_contribution(r) for r in rows),
                  ballast_nm=sum(r["ballast_distance_nm"] for r in rows),
                  voyage_days=sum(r["voyage_days"] for r in rows),
                  lift_tonnes=sum(r["selected_lift_tonnes"] for r in rows), voyages=len(rows))
    return totals


def assignment_gap(period, winner, runner, scenario=None):
    """Contribution gap between two fleet assignments (winner minus runner) by cause.

    Parts follow decision.GAP_PARTS and are signed as effects on contribution: freight after
    commission less hire, fuel and port costs, so they add up to the total gap. Ballast distance
    and voyage days are the fleet totals behind the fuel and hire parts."""
    a, b = assignment_totals(period, winner, scenario), assignment_totals(period, runner, scenario)
    parts = {key: sign * (a[key] - b[key]) for key, _, sign in GAP_PARTS}
    return {"parts": parts, "labels": {key: label for key, label, _ in GAP_PARTS},
            "total_usd": a["contribution_usd"] - b["contribution_usd"],
            "ballast_nm": a["ballast_nm"] - b["ballast_nm"], "voyage_days": a["voyage_days"] - b["voyage_days"],
            "lift_tonnes": a["lift_tonnes"] - b["lift_tonnes"], "winner": a, "runner": b}


@derived
@lru_cache(maxsize=64)
def plan_gap_breakdown(period=None, scenario=None, *, controls=DEFAULT_CONTROLS):
    """The runner-up plan under the active controls and why it trails the recommended plan.

    Returns runner_up_plan's fields plus the recommended assignment, its score and the gap split
    (assignment_gap), or None when no other plan satisfies the rules and pins."""
    runner = runner_up_plan(period, scenario, controls=controls)
    if runner is None:
        return None
    (covered, total), base = _active_assignment(period, controls, scenario)
    return {**runner, **assignment_gap(period, base, runner["assignment"], scenario),
            "base_assignment": base, "base_contribution": total, "base_covered": covered,
            "committed": len(_options(period, scenario)[3])}

PLAN_SWITCH_FACTORS = {"bunker_increase": (-0.9, 1.0), "idle_delay_days": (0.0, 15.0),
                       "discharge_delay_days": (0.0, 15.0)}


def plan_switch_point(factor="bunker_increase", period=None, direction=1, tolerance=0.0001, *, controls=DEFAULT_CONTROLS):
    """Smallest change in one factor at which the recommended allocation changes, with the new plan.

    Bisection on the re-optimised plan (lifts included); switch_at is the first value found with the
    new plan, within `tolerance` of the true threshold. Returns None if the plan holds across
    the range. Each step re-optimises the fleet, so this takes a few seconds; cache the result."""
    lo, hi = PLAN_SWITCH_FACTORS[factor]
    end = hi if direction > 0 else lo
    if direction < 0 and lo >= 0:
        raise ValueError(f"{factor} only increases")
    base = _active_assignment(period, controls)[1]
    assign = lambda x: (optimise(period, scenario=VoyageScenario(**{factor: str(round(x, 6))}), controls=controls) or (None, None))[1]
    if assign(end) == base:
        return None
    a, b = 0.0, end
    while abs(b - a) > tolerance:
        mid = (a + b) / 2
        a, b = (mid, b) if assign(mid) == base else (a, mid)
    new = assign(b)
    # Cause: did a recommended voyage stop being feasible at this point, or did economics move?
    scenario = VoyageScenario(**{factor: str(round(b, 6))})
    options = _options(period, scenario)[0]
    lost = [{"vessel_id": v, "cargo_id": c,
             "failed_checks": _row(v, c, float(_cargoes()[c]["minimum_quantity_tonnes"]), period, scenario)["failed_checks"]}
            for v, c in base.items() if (v, c) not in options]
    return {"factor": factor, "switch_at": b, "moves": _changes(base, new),
            "cause": "feasibility" if lost else "economics", "infeasible": lost}
