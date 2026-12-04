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


HANDLERS = {"read_kingfish_guide": read_kingfish_guide, "edit_fleet_plan": _propose_edit,
            "get_dataset_catalog": catalog, "calculate_voyage": evaluate_voyage, "compare_vessels": _compare}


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
