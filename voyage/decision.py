"""Compare individual voyages; this is not a fleet allocation optimiser."""

from dataclasses import asdict
import math
from decimal import Decimal

from voyage import engine
from voyage.data import index
from voyage.market import all_cargoes
from voyage.engine import calculate, calculate_from_tables, VoyageScenario
from voyage.policy import load_policy, conventions

OBJECTIVES = {
    "contribution": ("voyage_contribution_usd", "Contribution after hire", "USD"),
    "tce": ("tce_usd_per_day", "TCE before hire", "USD/day"),
    "stress_contribution": ("stress_contribution_usd", "Stressed contribution", "USD"),
}
BASE = VoyageScenario()
DEFAULT_STRESS = VoyageScenario(bunker_increase="0.20", idle_delay_days=3, port_cost_increase="0.15")

def serializable(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {k: serializable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [serializable(v) for v in value]
    return value


def present(result):
    row = serializable(result)
    row["failed_checks"] = [k.removesuffix("_pass") for k in ("quantity_pass", "laycan_pass", "deadweight_pass", "draft_pass", "fuel_pass") if not row[k]]
    if row['port_draft_policy'] == 'exclude' and not row['port_draft_pass']:
        row['failed_checks'].append('port_draft')
    row['warnings'] = []
    if row['planning_purchase_assumed']:
        plan = row["bunker_plan"]
        stops = []
        for port, key, timing in (
            (plan["current_port"], "purchase_before_ballast_tonnes", "before ballast departure"),
            (plan["load_port"], "purchase_at_load_tonnes", "on arrival at loading"),
        ):
            purchases = ", ".join(f'{grade} {entry[key]:,.3f} t' for grade, entry in plan["by_grade"].items() if entry[key] > 0)
            if purchases:
                stops.append(f"{port} {timing} ({purchases})")
        if stops:
            row["warnings"].append("Fuel replenishment assumed covered at " + " and ".join(stops) + ".")
    for check in row['port_draft_checks']:
        if not check['passes']:
            row['warnings'].append(f"{check['port_role'].title()} port {check['port_code']}: departure-draft proxy fails the separate port check (headroom {check['headroom_m']:.3f} m). Policy: {row['port_draft_policy']}.")
    row["feasible"] = not row["failed_checks"]
    return row


def evaluate_voyage(vessel_id, cargo_id, lift_tonnes, period=None, policy=None):
    policy = policy or load_policy()
    return {"rows": [present(calculate(vessel_id, cargo_id, lift_tonnes, period, policy))], "conventions": conventions(policy)}


LIFT_RESOLUTION_T = 100  # convention: optimised lifts are rounded down to the nearest 100 t


def within_load_limits(row):
    """Deadweight and draft checks: the only checks that tighten as the lift grows."""
    return row["deadweight_pass"] and row["draft_pass"] and (
        row["port_draft_policy"] != "exclude" or row["port_draft_pass"])


def max_loadable_lift(fits, low, high, resolution=LIFT_RESOLUTION_T):
    """Largest lift in [low, high] that passes `fits`, rounded down to `resolution`, or None.

    Bisection is valid because deadweight and draft only tighten as the lift grows. The search
    runs over whole multiples of `resolution`, so the result is the largest legal multiple,
    always less than one step below the true limit (stopping the search within one step and
    then rounding down again could lose almost two steps). Shared by the Overview plan and the
    ranking so both reach the same cargo size."""
    if not fits(low):
        return None
    if fits(high):
        return high
    first, last = math.ceil(low / resolution), math.floor(high / resolution)
    if first > last or not fits(first * resolution):
        return low
    while first < last:
        mid = (first + last + 1) // 2
        first, last = (mid, last) if fits(mid * resolution) else (first, mid - 1)
    return type(low)(first * resolution)


def quantity_grid(cargo):
    low, nominal, high = (Decimal(cargo[f"{bound}_quantity_tonnes"])
                          for bound in ("minimum", "nominal", "maximum"))
    step = Decimal(1000)
    choices = {low, nominal, high} | {low + i * step for i in range(int((high - low) // step) + 1)}
    threshold = Decimal(cargo["special_freight_threshold_tonnes"] or 0)
    if low <= threshold <= high:
        choices.add(threshold)
    return sorted(choices)


# Runner-up gap split into its causes (Clarifications - Round 2, answer 1). Each entry is the
# winner's figure minus the runner-up's; positive means the item favours the winner.
GAP_PARTS = (("freight_net_usd", "Freight after commission", 1), ("hire_cost_usd", "Hire", -1),
             ("bunker_cost_usd", "Fuel cost", -1), ("port_cost_usd", "Port costs", -1))


def gap_breakdown(winner, runner, basis="base case"):
    """Contribution gap between two candidates by cause, plus the distances and days behind it.

    The parts add up to the contribution gap: freight after commission less hire, fuel and port
    costs (canal cost is zero). Ballast distance and voyage days explain the fuel and hire parts.
    Returns None for rows that do not carry the cost fields."""
    needed = ("freight_revenue_usd", "commission_usd", "hire_cost_usd", "bunker_cost_usd", "port_cost_usd",
              "ballast_distance_nm", "voyage_days", "selected_lift_tonnes", "voyage_contribution_usd")
    if any(k not in r for r in (winner, runner) for k in needed):
        return None
    net = lambda r: r["freight_revenue_usd"] - r["commission_usd"]
    parts = {"freight_net_usd": net(winner) - net(runner)}
    for key, _, sign in GAP_PARTS[1:]:
        parts[key] = sign * (winner[key] - runner[key])
    return {"basis": basis, "parts": parts, "labels": {k: label for k, label, _ in GAP_PARTS},
            "total_usd": winner["voyage_contribution_usd"] - runner["voyage_contribution_usd"],
            "ballast_nm": winner["ballast_distance_nm"] - runner["ballast_distance_nm"],
            "voyage_days": winner["voyage_days"] - runner["voyage_days"],
            "lift_tonnes": winner["selected_lift_tonnes"] - runner["selected_lift_tonnes"]}


TCE_GAP_NOTE = ("Ranked by TCE before hire. The near-tie flag and gap use contribution after hire, "
                "as Cargill defines the alert, so the percentage can be negative when the TCE leader "
                "earns less over the voyage.")



def ranking_evidence(ranked, objective, objective_winners, near_tie_pct=1.0):
    """Winner, runner-up and status. near_tie_pct: a contribution gap at or below this share of
    the winner's contribution is flagged as too close to call (Round 2, answer 6; configurable
    in config/modelling.toml)."""
    metric, label, unit = OBJECTIVES[objective]
    if not ranked:
        return {"objective": objective, "label": label, "status": "No feasible recommendation",
                "draft_limited": False, "status_display": "No feasible recommendation",
                "winner": None, "runner_up": None, "difference": None, "unit": unit,
                "dominant_vs_runner_up": False, "near_tie": False, "contribution_gap_pct": None,
                "gap_breakdown": None, "near_tie_pct": near_tie_pct}
    winner = ranked[0]
    runner = ranked[1] if len(ranked) > 1 else None
    metrics = ("voyage_contribution_usd", "tce_usd_per_day", "laycan_slack_days", "voyage_days")
    deltas = {k: winner[k] - runner[k] for k in metrics} if runner else {}
    dominance = [deltas[k] if k != "voyage_days" else -deltas[k] for k in deltas]
    dominant = bool(dominance) and min(dominance) >= -1e-7 and max(dominance) > 1e-7
    # The lift search fills each vessel to its draft limit, so nearly every winner
    # sits within 0.10 m of the minimum. Report that as a qualifier, not the status,
    # or it would hide the objective and dominance comparison on every cargo.
    minimum = winner["required_summer_draft_margin_m"]
    draft_limited = winner["limiting_draft_margin_m"] < minimum + 0.10
    if not winner["stress_feasible"] or winner["stress_contribution_usd"] < 0:
        status = "Scenario-sensitive"
    elif len(set(objective_winners.values())) > 1:
        status = "Objective-dependent"
    elif dominant:
        status = "Dominant"
    else:
        status = "Trade-off" if runner else "Sole feasible option"
    # The gap is measured on the contribution the ranking used: stressed when ranking by stressed
    # contribution, so the near-tie flag and the percentage shown describe the same comparison.
    basis = "stress_contribution_usd" if objective == "stress_contribution" else "voyage_contribution_usd"
    gap_pct = None
    if runner and winner[basis]:
        gap_pct = 100 * (winner[basis] - runner[basis]) / abs(winner[basis])
    near_tie = gap_pct is not None and abs(gap_pct) <= near_tie_pct
    notes = ([f'a near tie ({gap_pct:.1f}% contribution gap)'] if near_tie else []) + (
        [f'a draft-limited lift ({winner["limiting_draft_margin_m"]:.3f} m limiting margin)'] if draft_limited else [])
    display = status + (", with " + " and ".join(notes) if notes else "")
    return {"objective": objective, "label": label, "status": status,
            "draft_limited": draft_limited, "status_display": display,
            "winner": winner["vessel_id"], "lift_tonnes": winner["selected_lift_tonnes"],
            "speed": winner["speed"], "runner_up": runner["vessel_id"] if runner else None,
            "difference": winner[metric] - runner[metric] if runner else None, "unit": unit,
            "runner_up_comparison": deltas, "dominant_vs_runner_up": dominant,
            "near_tie": near_tie, "near_tie_pct": near_tie_pct, "contribution_gap_pct": gap_pct,
            # The breakdown explains a contribution gap, so it is built only where the ranking is by
            # contribution; compare_vessels rebuilds it from the stressed voyages for that objective.
            "gap_breakdown": gap_breakdown(winner, runner) if runner and objective == "contribution" else None}


def compare_vessels(cargo_id, lift_tonnes=None, period=None, policy=None, *,
                    objective="contribution", speeds=("economical",), stress=None, vessel_ids=None,
                    include_market=False):
    """Rank each vessel's best eligible candidate, keeping exclusions visible.

    Managed vessels are always candidates. include_market adds the chartered-in market vessels,
    at their assumed hire, for any cargo: Clarifications - Round 2, answer 6, compares MF-01 with
    MV-06 on market cargo MC-02. This ranking compares single voyages; the fleet plan (voyage.plan)
    may charter market vessels for either cargo type unless its charter policy limits them to
    committed cargoes."""
    if objective not in OBJECTIVES:
        raise ValueError("Choose contribution, tce or stress_contribution.")
    if not speeds:
        raise ValueError("Choose at least one voyage speed.")
    stress = stress if stress is not None else DEFAULT_STRESS
    policy = policy or load_policy()
    tables = engine.load_tables()
    cargo = all_cargoes().get(cargo_id)
    if cargo is None:
        raise ValueError("Choose a cargo CC-01 to CC-03 or MC-01 to MC-08.")
    grid = [lift_tonnes] if lift_tonnes is not None else quantity_grid(cargo)
    pool = tables["managed_vessels"] + tables["market_vessels"]
    if vessel_ids is None:
        pool = tables["managed_vessels"] + (tables["market_vessels"] if include_market else [])
    vessels = [v for v in pool if vessel_ids is None or v["vessel_id"] in vessel_ids]
    if not vessels:
        raise ValueError("Select at least one vessel.")
    candidates = []
    for vessel in vessels:
        for speed in speeds:
            lifts = grid
            if lift_tonnes is None:
                # Add this vessel's largest loadable lift, found to the same 100 t as the plan.
                # Without it the 1,000 t grid can stop up to ~1,000 t short of the limit.
                fits = lambda lift: within_load_limits(
                    calculate_from_tables(tables, vessel["vessel_id"], cargo_id, lift, period, policy, speed, BASE))
                top = max_loadable_lift(fits, grid[0], grid[-1])
                extra = {top} if top is not None else set()
                if objective == "stress_contribution":
                    # The stress can tighten deadweight or draft, so the best stressed lift may sit
                    # below the base limit and between grid steps: search the stressed limit too.
                    stress_fits = lambda lift: within_load_limits(
                        calculate_from_tables(tables, vessel["vessel_id"], cargo_id, lift, period, policy, speed, stress))
                    top_stressed = max_loadable_lift(stress_fits, grid[0], grid[-1])
                    extra |= {top_stressed} if top_stressed is not None else set()
                lifts = sorted(set(grid) | extra)
            for lift in lifts:
                args = (tables, vessel["vessel_id"], cargo_id, lift, period, policy, speed)
                base = present(calculate_from_tables(*args, BASE))
                stressed = present(calculate_from_tables(*args, stress))
                base.update(
                    stress_feasible=stressed["feasible"],
                    stress_failed_checks=stressed["failed_checks"],
                    stress_contribution_usd=stressed["voyage_contribution_usd"],
                    stress_tce_usd_per_day=stressed["tce_usd_per_day"],
                    stress_voyage_days=stressed["voyage_days"],
                    stress_laycan_slack_days=stressed["laycan_slack_days"],
                    stress_limiting_draft_margin_m=stressed["limiting_draft_margin_m"],
                    downside_loss_usd=base["voyage_contribution_usd"] - stressed["voyage_contribution_usd"],
                )
                candidates.append(base)

    baseline = [r for r in candidates if r["feasible"]]
    objective_winners = {}
    for key, (metric, _, _) in OBJECTIVES.items():
        eligible = [r for r in baseline if key != "stress_contribution" or r["stress_feasible"]]
        if eligible:
            winner = min(eligible, key=lambda r: (-r[metric], -r["voyage_contribution_usd"],
                         r["vessel_id"], r["selected_lift_tonnes"]))
            objective_winners[key] = winner["vessel_id"]

    metric = OBJECTIVES[objective][0]
    for row in candidates:
        row["ranking_eligible"] = row["feasible"] and (objective != "stress_contribution" or row["stress_feasible"])
    candidates.sort(key=lambda r: (not r["ranking_eligible"], not r["feasible"], -r[metric],
                                   -r["voyage_contribution_usd"], r["vessel_id"], r["selected_lift_tonnes"]))
    best = {}
    for row in candidates:
        best.setdefault(row["vessel_id"], row)
    rows = list(best.values())
    ranked = [row for row in rows if row["ranking_eligible"]]
    scope = ("One cargo at the requested lift." if lift_tonnes is not None else
             "One cargo with a 1,000 t search grid plus contractual endpoints, nominal lift and freight threshold.")
    ranking = ranking_evidence(ranked, objective, objective_winners, float(policy.near_tie_pct))
    if objective == "stress_contribution" and len(ranked) > 1:
        # Explain the stressed gap with the stressed voyages, so the parts add up to the displayed difference.
        stressed = [present(calculate_from_tables(tables, r["vessel_id"], cargo_id, r["selected_lift_tonnes"], period,
                                                  policy, r["speed"], stress)) for r in ranked[:2]]
        ranking["gap_breakdown"] = gap_breakdown(*stressed, basis="stress case")
    return {
        "rows": rows, "conventions": dict(conventions(policy), speed=", ".join(dict.fromkeys(speeds))), "scope": scope,
        "ranking": ranking,
        "objective_winners": objective_winners, "stress_scenario": serializable(asdict(stress)),
        "baseline_feasible_candidates": len(baseline), "evaluated_candidates": len(candidates),
        "excluded_combinations": [
            {"vessel_id": r["vessel_id"], "cargo_id": r["cargo_id"],
             "reasons": r["failed_checks"] or r["stress_failed_checks"]}
            for r in rows if not r["ranking_eligible"]
        ],
    }


SWITCH_FACTORS = {
    "bunker_increase": (Decimal("-0.9"), Decimal("1.0")),   # share of base fuel price, e.g. 0.039 = +3.9%
    "idle_delay_days": (Decimal(0), Decimal(30)),          # waiting at the load port after arrival
    "working_delay_days": (Decimal(0), Decimal(30)),       # slower loading
    "discharge_delay_days": (Decimal(0), Decimal(30)),     # waiting at the discharge port
    "ballast_delay_days": (Decimal(0), Decimal(30)),       # delay before arrival, as extra ballast sailing
    "port_cost_increase": (Decimal("-0.9"), Decimal("5.0")),
}


def _switch_scenario(tables, vessel_id, factor, value):
    """VoyageScenario for one vessel; a ballast delay in days becomes extra miles at that vessel's
    economical ballast speed, so every vessel loses the same time."""
    if factor != "ballast_delay_days":
        return VoyageScenario(**{factor: value})
    return VoyageScenario(additional_ballast_nm=ballast_delay_nm(tables, vessel_id, value))


def ballast_delay_nm(tables, vessel_id, days):
    """A delay before arrival of `days`, as extra ballast miles at the vessel's economical
    ballast speed: the voyage engine models it as extra sailing, so laycan is rechecked."""
    vessel = index(tables["managed_vessels"] + tables["market_vessels"], "vessel_id")[vessel_id]
    knots = Decimal(str(vessel["economical_ballast_speed_knots"]))
    days = Decimal(str(days)) if isinstance(days, float) else Decimal(days)
    return days * knots * 24


def switch_point(cargo_id, leader, challenger, factor="bunker_increase", period=None, policy=None,
                 direction=1, tolerance=Decimal("0.0001")):
    """Smallest stress at which the choice between `leader` and `challenger` on one cargo changes.

    The choice changes at the first of: the challenger matching or beating the leader on contribution
    ("economics"), the leader failing a check ("leader infeasible"), or the challenger failing one
    ("challenger infeasible", after which the leader stands unopposed). The cause and the failed
    checks are returned so a switch is never reported after the leader has already become infeasible
    (Clarifications - Round 2, answer 6: what would change the decision; answer 5: a delay before
    arrival needs a fresh laycan check). At every stress level each vessel carries its largest lift
    that is legal under that stress, to the nearest 100 t, so a vessel counts as infeasible only when
    no lift in the contract range passes the checks, not when its base-case lift no longer fits (a
    discharge delay adds fuel carried at departure). The comparison is between these two vessels
    only; compare_vessels ranks the whole fleet. direction=1 searches increases, -1 decreases (bunker
    and port cost only). Returns None when the leader does not lead at the base case, or when nothing
    changes across the range."""
    if factor not in SWITCH_FACTORS:
        raise ValueError("Choose one of: " + ", ".join(SWITCH_FACTORS))
    policy = policy or load_policy()
    tables = engine.load_tables()
    cargo = all_cargoes()[cargo_id]
    low_q, high_q = Decimal(cargo["minimum_quantity_tonnes"]), Decimal(cargo["maximum_quantity_tonnes"])

    def lift_for(vessel_id, scenario):
        fits = lambda q: within_load_limits(calculate_from_tables(tables, vessel_id, cargo_id, q, period, policy,
                                                                  "economical", scenario))
        return max_loadable_lift(fits, low_q, high_q)

    vessels = (leader, challenger)
    if any(lift_for(v, BASE) is None for v in vessels):
        return None

    def state(x):
        rows = {}
        for v in vessels:
            scenario = _switch_scenario(tables, v, factor, x)
            # Lowest contract lift when none fits, so the row reports which check fails.
            lift = lift_for(v, scenario) or low_q
            rows[v] = present(calculate_from_tables(tables, v, cargo_id, lift, period, policy, "economical", scenario))
        if not rows[leader]["feasible"]:
            return "leader infeasible", rows
        if not rows[challenger]["feasible"]:
            return "challenger infeasible", rows
        gap = rows[leader]["voyage_contribution_usd"] - rows[challenger]["voyage_contribution_usd"]
        return ("holds" if gap > 0 else "economics"), rows

    lo_bound, hi_bound = SWITCH_FACTORS[factor]
    if direction < 0 and lo_bound >= 0:
        raise ValueError(f"{factor} only increases")
    start, end = Decimal(0), (hi_bound if direction > 0 else lo_bound)
    first, base_rows = state(start)
    if first != "holds" or state(end)[0] == "holds":
        return None
    for _ in range(60):
        mid = (start + end) / 2
        start, end = (mid, end) if state(mid)[0] == "holds" else (start, mid)
        if abs(end - start) < tolerance:
            break
    cause, rows = state(end)
    failed = {v: r["failed_checks"] for v, r in rows.items() if not r["feasible"]}
    return {"cargo_id": cargo_id, "leader": leader, "challenger": challenger, "factor": factor,
            "switch_at": float(end), "cause": cause, "failed_checks": failed,
            "new_choice": leader if cause == "challenger infeasible" else challenger,
            "lifts": {v: float(base_rows[v]["selected_lift_tonnes"]) for v in vessels},
            "lifts_at_switch": {v: float(r["selected_lift_tonnes"]) for v, r in rows.items()},
            "baseline_gap_usd": base_rows[leader]["voyage_contribution_usd"] - base_rows[challenger]["voyage_contribution_usd"]}
