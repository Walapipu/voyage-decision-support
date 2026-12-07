"""Allowlisted tool definitions and server-side argument validation."""

import json
from functools import lru_cache
from pathlib import Path

from jsonschema import Draft202012Validator

from voyage.data import catalog, derived, load_tables
from voyage.decision import evaluate_voyage, compare_vessels, OBJECTIVES
from voyage.analysis import analyst_facts

LIFT = {"type": "number", "exclusiveMinimum": 0, "maximum": 1000000,
        "description": "Explicitly requested cargo lift in tonnes."}


def definition(name, description, properties, required):
    return {"type": "function", "function": {"name": name, "description": description,
            "parameters": {"type": "object", "properties": properties,
                           "required": required, "additionalProperties": False}}}


@lru_cache(maxsize=1)
def guide_sections():
    guide = (Path(__file__).resolve().parents[1] / "docs" / "shippy_guide.md").read_text(encoding="utf-8")
    sections = {}
    for chapter in guide.split("\n## ")[1:]:
        title, _, body = chapter.partition("\n")
        sections[title.strip()] = body.strip()
    return sections


def read_kingfish_guide(topics):
    return {"source": "KingFish operator guide", "sections": {topic: guide_sections()[topic] for topic in topics}}


@derived
@lru_cache(maxsize=1)
def tool_definitions():
    """The allowlisted tools. Vessel, cargo and month choices come from the current data, so a
    vessel, cargo or price month added to the data is accepted without a code change."""
    tables = load_tables()
    committed, market_cargo = ([r["cargo_id"] for r in tables[t]] for t in ("committed_cargoes", "market_cargoes"))
    managed, market_vessel = ([r["vessel_id"] for r in tables[t]] for t in ("managed_vessels", "market_vessels"))
    cargo = {"type": "string", "enum": committed + market_cargo,
             "description": f"Committed cargoes ({', '.join(committed)}) use contract freight; "
                            f"market cargoes ({', '.join(market_cargo)}) use the assumed freight quote."}
    vessel = {"type": "string", "enum": managed + market_vessel,
              "description": f"Managed vessels ({', '.join(managed)}) use their own hire; "
                             f"market vessels ({', '.join(market_vessel)}) are chartered in at the assumed hire."}
    period = {"type": "string", "enum": sorted({r["period"] for r in tables["bunker_forward_curve"]}),
              "description": "Optional alternate pricing month. The default is the cargo laycan opening month."}
    return [
        definition("read_kingfish_guide", "Look up one or more help topics to explain KingFish controls, "
                   "rule interactions, plan previews, metrics or map behavior. This lookup is read-only.",
                   {"topics": {"type": "array", "minItems": 1, "uniqueItems": True,
                               "items": {"type": "string", "enum": list(guide_sections())}}}, ["topics"]),
        definition("edit_fleet_plan", "Request an explicit edit to the current Overview plan. "
                   "Pin a vessel to a cargo, swap two vessels' current assignments, release a vessel pin, "
                   "set a vessel rule, set the global charter policy (any or committed), or reset all edits.",
                   {"action": {"type": "string", "enum": list(EDIT_FIELDS)}, "vessel_id": vessel,
                    "other_vessel": vessel, "cargo_id": cargo,
                    "rule": {"type": "string", "enum": ["any", "committed", "market", "idle"]}}, ["action"]),
        definition("plan_replacements", "Find vessels that can take over one cargo in the CURRENT Overview plan. "
                   "Each option puts the vessel on the cargo and re-plans the rest of the fleet around it "
                   "(the displaced vessel and cargo are reassigned, left idle or unassigned), keeping every covered "
                   "committed cargo covered. Use this, not compare_vessels, to replace or reassign a cargo's vessel: "
                   "compare_vessels ranks each vessel alone and ignores what it already carries. Read-only.",
                   {"cargo_id": cargo,
                    "min_slack_days": {"type": "number", "minimum": 0, "maximum": 60,
                                       "description": "Only vessels arriving at least this many days before laycan closes."}},
                   ["cargo_id"]),
        definition("get_dataset_catalog", "List actual dataset vessels, cargoes, quantities and missing inputs.", {}, []),
        definition("calculate_voyage", "Calculate one vessel/cargo voyage in Python, including feasibility, TCE and contribution.",
                   {"vessel_id": vessel, "cargo_id": cargo, "lift_tonnes": LIFT, "period": period},
                   ["vessel_id", "cargo_id", "lift_tonnes"]),
        definition("compare_vessels", "Rank vessels for one cargo. Managed vessels are always included. Set include_market_vessels "
                   "to add chartered-in market vessels at the assumed hire, for either cargo type. Omit lift only when the user wants to optimise within cargo tolerance.",
                   {"cargo_id": cargo, "lift_tonnes": LIFT, "period": period,
                    "objective": {"type": "string", "enum": list(OBJECTIVES)},
                    "include_market_vessels": {"type": "boolean", "description": "Add chartered-in market vessels at the assumed hire, for either cargo type."}},
                   ["cargo_id"]),
    ]


def _compare(include_market_vessels=False, **args):
    return compare_vessels(include_market=include_market_vessels, **args)


EDIT_FIELDS = {"pin": {"vessel_id", "cargo_id"}, "swap": {"vessel_id", "other_vessel"},
               "unpin": {"vessel_id"}, "rule": {"vessel_id", "rule"}, "charter_rule": {"rule"}, "reset": set()}


def _propose_edit(action, **values):
    if set(values) != EDIT_FIELDS[action]:
        raise ValueError(f"Check the vessels, cargo or rule specified for {action}.")
    if action == "charter_rule" and values["rule"] not in {"committed", "any"}:
        raise ValueError("The charter policy supports any cargo or committed cargo only.")
    return {"plan_edit": {"action": action, **values}}


def plan_replacements(cargo_id, min_slack_days=None):
    """Replacement vessels for a cargo in the session's plan, best contribution first."""
    from voyage.plan import _active_assignment, reassignment
    from voyage.plan_session import active_controls, active_period
    period, controls = active_period(), active_controls()
    _, current = _active_assignment(period, controls)
    carrier = next((v for v, c in current.items() if c == cargo_id), None)
    options, excluded = [], []
    for vessel in [v["vessel_id"] for t in ("managed_vessels", "market_vessels") for v in load_tables()[t]]:
        if vessel == carrier:
            continue
        result = reassignment(period, vessel, cargo_id, controls=controls)
        if not result["feasible"]:
            excluded.append({"vessel_id": vessel, "reasons": result["reasons"]})
            continue
        if min_slack_days is not None and result["slack"] < min_slack_days:
            excluded.append({"vessel_id": vessel, "reasons": [f"laycan slack {result['slack']:.1f} days"]})
            continue
        options.append({"vessel_id": vessel, "laycan_slack_days": round(result["slack"], 2),
                        "contribution_change_usd": round(result["delta"]),
                        "moves": [{"vessel_id": ch["vessel_id"], "from": ch["from"], "to": ch["to"]}
                                  for ch in result["changes"] if ch["vessel_id"] != vessel],
                        "left_unassigned": sorted({ch["from"] for ch in result["changes"] if ch["from"]}
                                                  - {ch["to"] for ch in result["changes"]})})
    options.sort(key=lambda o: -o["contribution_change_usd"])
    return {"cargo_id": cargo_id, "current_vessel": carrier, "period": period or "laycan month",
            "min_slack_days": min_slack_days, "replacements": options[:6], "more_replacements": max(0, len(options) - 6),
            "excluded_count": len(excluded),
            "note": "Contribution change is for the whole plan against the current plan. "
                    "Applying one pins the vessel to the cargo (edit_fleet_plan pin)."}


HANDLERS = {"read_kingfish_guide": read_kingfish_guide, "edit_fleet_plan": _propose_edit,
            "get_dataset_catalog": catalog, "plan_replacements": plan_replacements, "calculate_voyage": evaluate_voyage, "compare_vessels": _compare}


def execute_tool(name, arguments):
    if name not in HANDLERS:
        return {"error": "Unknown tool. No action was executed."}
    try:
        args = json.loads(arguments, parse_constant=lambda value: (_ for _ in ()).throw(ValueError("Non-finite number")))
    except (ValueError, TypeError):
        return {"error": "Tool arguments must be valid JSON with finite numbers."}
    schema = next(t["function"]["parameters"] for t in tool_definitions() if t["function"]["name"] == name)
    if not Draft202012Validator(schema).is_valid(args):
        return {"error": "Invalid tool arguments. Check vessel/cargo IDs, positive lift in tonnes, and month. No calculation ran."}
    try:
        result = HANDLERS[name](**args)
        if result.get("rows"):
            result["analysis"] = analyst_facts(result["rows"], result.get("ranking"))
        return result
    except ValueError as exc:
        return {"error": str(exc)}
