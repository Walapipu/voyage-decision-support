"""Fleet analytics (managed vessels, plus market vessels on request) using the same lift, objective and eligibility rules as the cargo ranking."""
from functools import lru_cache

from voyage.data import derived, load_tables
from voyage.market import all_cargoes
from voyage.decision import OBJECTIVES, compare_vessels

BASES = {"selected": "Selected lift", "best": "Best feasible lift", "nominal": "Contract quantity", "min": "Contract minimum", "max": "Contract maximum"}
QUANTITY = {"nominal": "nominal_quantity_tonnes", "min": "minimum_quantity_tonnes", "max": "maximum_quantity_tonnes"}


def vessel_ids():
    """Managed vessels, then the market vessels that could be chartered in at the assumed hire."""
    tables = load_tables()
    return [v["vessel_id"] for v in tables["managed_vessels"] + tables["market_vessels"]]


def managed_ids():
    """The default selection: Cargill's four managed vessels."""
    return [v["vessel_id"] for v in load_tables()["managed_vessels"]]


def cargo_ids():
    tables = load_tables()
    return [c["cargo_id"] for c in tables["committed_cargoes"] + tables["market_cargoes"]]


def committed_ids():
    return [c["cargo_id"] for c in load_tables()["committed_cargoes"]]


def periods():
    return sorted({r["period"] for r in load_tables()["bunker_forward_curve"]})


def ranking_lift(cargo_id, basis, selected_lift=None):
    if basis == "selected":
        return selected_lift or None
    if basis == "best":
        return None
    return float(all_cargoes()[cargo_id][QUANTITY[basis]])


@derived
@lru_cache(maxsize=256)
def _ranked(cargo_id, lift, period, objective):
    return compare_vessels(cargo_id, lift, period, objective=objective, include_market=True)["rows"]


def grid(period, basis="best", vessels=None, cargoes=None, feasible_only=False, *, selected_lift=None,
         selected_cargo=None, objective="contribution"):
    """Rows for every vessel and cargo. The selected lift is one cargo's tonnage: on the "selected"
    basis it applies to selected_cargo only, and every other cargo uses its best feasible lift."""
    rows = []
    for cargo_id in cargoes or cargo_ids():
        own = basis != "selected" or cargo_id == selected_cargo
        lift = ranking_lift(cargo_id, basis if own else "best", selected_lift)
        rows.extend(row for row in _ranked(cargo_id, lift, period, objective)
                    if (not vessels or row["vessel_id"] in vessels) and (not feasible_only or row["ranking_eligible"]))
    return rows


@derived
@lru_cache(maxsize=2048)
def _at_lift(vessel_id, cargo_id, lift, period, objective):
    return compare_vessels(cargo_id, lift, period, objective=objective, vessel_ids=[vessel_id],
                          include_market=True)["rows"][0]


def month_series(rows, objective):
    """Keep each displayed lift fixed so only the bunker price month varies."""
    return {p: [_at_lift(r["vessel_id"], r["cargo_id"], r["selected_lift_tonnes"], p, objective)
                for r in rows] for p in periods()}


@derived
@lru_cache(maxsize=128)
def lift_curve(vessel_id, cargo_id, period, steps=24, *, selected_lift=None, objective="contribution"):
    """Include the exact displayed lift as well as the contract range."""
    cargo = all_cargoes()[cargo_id]
    low, high = float(cargo["minimum_quantity_tonnes"]), float(cargo["maximum_quantity_tonnes"])
    lifts = {round(low + (high - low) * i / steps) for i in range(steps + 1)}
    lifts.update((low, high, float(cargo["nominal_quantity_tonnes"])))
    if selected_lift:
        lifts.add(selected_lift)
    return tuple(_at_lift(vessel_id, cargo_id, lift, period, objective) for lift in sorted(lifts))


def margin(row):
    return 100 * row["voyage_contribution_usd"] / row["freight_revenue_usd"] if row["freight_revenue_usd"] else None


def summary(rows, objective="contribution"):
    feasible = [r for r in rows if r["ranking_eligible"]]
    best = max(feasible, key=lambda r: r[OBJECTIVES[objective][0]], default=None)
    tightest = min(feasible, key=lambda r: r["laycan_slack_days"], default=None)
    return {"count": len(rows), "feasible": len(feasible), "best": best, "tightest": tightest,
            "avg_tce": sum(r["tce_usd_per_day"] for r in feasible) / len(feasible) if feasible else None,
            "bunker_cost": sum(r["bunker_cost_usd"] for r in feasible) / len(feasible) if feasible else None}
