"""Overview export: a self-contained record of the fleet plan on screen.

It records the plan as the desk left it: the pricing month, any charter policy, vessel rules,
pins and swaps, and how that plan differs from the unedited recommendation. Built only from
plan.build_plan output, so it shows the same figures as the Overview.
"""
import csv
import io
from datetime import datetime, timezone
from html import escape as e

from voyage import laycan_display
from voyage.market import inputs_rows
from voyage.plan import DEFAULT_CONTROLS, TIGHT_SLACK_DAYS, _changes, build_plan, controls_summary
from voyage.report import _inputs_table, _notes_section

COLUMNS = ("Vessel", "Vessel type", "Cargo", "Cargo type", "Route", "Lift (t)", "TCE (USD/day)",
           "Contribution after hire (USD)", "Bunker cost (USD)", "Hire (USD/day)", "Laycan slack (days)",
           "Start (UTC)", "End (UTC)", "Flags")


def _status(plan):
    if plan["uncovered"]:
        return "Full plan infeasible: best partial plan"
    recommended = build_plan(plan["period"], controls=DEFAULT_CONTROLS)
    return "Alternative plan" if _assignment(plan) != _assignment(recommended) else "Recommended plan"


def _assignment(plan):
    return {v["vessel_id"]: v["cargo_id"] for v in plan["voyages"]}


def _pricing(plan):
    if not plan["period"]:
        return "Each cargo's laycan month"
    return datetime.strptime(plan["period"], "%Y-%m").strftime("%b %Y") + " forward curve"


def _flags(v):
    return ", ".join(f for f, on in (("Draft at limit", v["draft_limited"]),
                                      (f"Tight laycan (under {TIGHT_SLACK_DAYS:g} days)", v["tight"])) if on)


def voyage_rows(plan):
    """One dict per planned voyage, in the Overview's order."""
    return [{"Vessel": v["vessel_id"], "Vessel type": "Owned" if v["owned"] else "Chartered in",
             "Cargo": v["cargo_id"], "Cargo type": "Market" if v["market_cargo"] else "Committed",
             "Route": v["route"], "Lift (t)": round(float(v["lift"])), "TCE (USD/day)": round(float(v["tce"]), 2),
             "Contribution after hire (USD)": round(float(v["contribution"]), 2),
             "Bunker cost (USD)": round(float(v["bunker_cost"]), 2), "Hire (USD/day)": round(v["hire"], 2),
             "Laycan slack (days)": round(float(v["slack"]), 2),
             "Start (UTC)": v["start"].strftime("%Y-%m-%d %H:%M"), "End (UTC)": v["end"].strftime("%Y-%m-%d %H:%M"),
             "Flags": _flags(v)} for v in plan["voyages"]]


def plan_csv(plan):
    """Voyage rows with the plan's status and pricing on every line, so the file stands alone."""
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=("Plan", "Pricing", *COLUMNS))
    writer.writeheader()
    status, pricing = _status(plan), _pricing(plan)
    for row in voyage_rows(plan):
        writer.writerow({"Plan": status, "Pricing": pricing, **row})
    return out.getvalue().encode("utf-8-sig")  # BOM so Excel reads the arrows and dashes


def _money(value):
    return f"USD {value:,.0f}"


def plan_report(plan, *, avg_tce, avg_basis, notes=None):
    """The Overview as a standalone HTML page. avg_tce and avg_basis follow the Settings choice."""
    recommended = build_plan(plan["period"], controls=DEFAULT_CONTROLS)
    current, original = _assignment(plan), _assignment(recommended)
    status, pricing = _status(plan), _pricing(plan)
    covered = plan["committed"] - len(plan["uncovered"])
    fivetc = plan["fivetc"]
    vs = f" ({100 * (avg_tce - fivetc) / fivetc:+.0f}% against 5TC {_money(fivetc)}/day)" if avg_tce and fivetc else ""
    tightest = plan["tightest"]
    kpis = [
        ("Portfolio contribution after hire", _money(plan["contribution"]) + f' over {len(plan["voyages"])} voyages'),
        (f"Avg TCE ({avg_basis.lower()})", (_money(avg_tce) + "/day" + vs) if avg_tce is not None else "—"),
        ("Committed cargoes covered", f'{covered} of {plan["committed"]}'
         + (f' (uncovered: {", ".join(plan["uncovered"])})' if plan["uncovered"] else "")),
        ("Bunker cost", _money(plan["bunker_cost"])),
        ("Tightest laycan slack", f'{laycan_display.format_slack(tightest["slack"])}, {tightest["vessel_id"]} → {tightest["cargo_id"]}'
         if tightest else "—"),
    ]
    kpi_html = "".join(f"<tr><th>{e(k)}</th><td>{e(v)}</td></tr>" for k, v in kpis)
    rows = voyage_rows(plan)
    head = "".join(f"<th>{e(c)}</th>" for c in COLUMNS)
    body = "".join("<tr>" + "".join(f"<td>{e(f'{r[c]:,}' if isinstance(r[c], (int, float)) else r[c])}</td>"
                                    for c in COLUMNS) + "</tr>" for r in rows)
    moves = _changes(original, current)
    if moves:
        delta = plan["contribution"] - recommended["contribution"]
        items = "".join(f'<li><b>{e(m["vessel_id"])}</b>: {e(m["from"] or "idle")} → {e(m["to"] or "idle")}</li>' for m in moves)
        edits = (f"<p>This plan differs from the unedited recommendation ({_money(recommended['contribution'])}) "
                 f"by {'+' if delta >= 0 else '−'}{_money(abs(delta))}.</p><ul>{items}</ul>")
    else:
        edits = "<p>Same assignments as the unedited recommendation.</p>"
    controls = plan.get("controls", DEFAULT_CONTROLS)
    idle = [a["vessel_id"] for a in plan["availability"] if a["after"] is None]
    unassigned = ", ".join(plan["unassigned"]) or "none"
    inputs = inputs_rows()
    generated = datetime.now(timezone.utc).strftime("%d %b %Y, %H:%M UTC")
    computed = plan["computed"].astimezone(timezone.utc).strftime("%d %b %Y, %H:%M UTC")
    title = f"KingFish fleet plan - {pricing}"
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)}</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#f0f4f8;color:#14243b;font:15px/1.6 Arial,sans-serif}}
main{{max-width:1200px;margin:32px auto;padding:28px;background:white;border-radius:12px}}
h1{{margin:0;font-size:30px}}h2{{font-size:20px;margin:24px 0 12px}}h3{{font-size:16px;margin:16px 0 8px}}p{{margin:8px 0}}.muted{{color:#62768e}}
.summary{{background:#edf6ff;border-left:4px solid #087bf5;padding:16px;margin:20px 0}}
.table-wrap{{overflow-x:auto}}table{{border-collapse:collapse;width:100%;font-size:13px}}th,td{{padding:8px 10px;text-align:left;border-bottom:1px solid #e0e7ef;vertical-align:top}}th{{background:#f3f6fa}}
li{{margin:6px 0}}@media print{{body{{background:white}}main{{margin:0;padding:0;max-width:none}}}}
</style></head><body><main>
<header><p class="muted">KingFish Voyage Decision Support</p><h1>{e(status)}</h1>
<p class="muted">Bunker pricing: {e(pricing)}. Plan computed {e(computed)}; exported {e(generated)}.</p></header>
<div class="summary"><table>{kpi_html}</table></div>
<h2>Voyages</h2><div class="table-wrap"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>
<p>Idle owned vessels: {e(", ".join(idle) or "none")}. Unassigned cargoes: {e(unassigned)}.</p>
<h2>Desk edits</h2><p>{e(controls_summary(controls))}.</p>{edits}
{_notes_section(notes, e)}
<h2>Inputs</h2>
<h3>Market hire by vessel</h3>{_inputs_table([r for r in inputs if r["Input"] == "Market hire"], "USD/day", e)}
<h3>Market freight by cargo</h3>{_inputs_table([r for r in inputs if r["Input"] == "Market freight"], "USD/t", e)}
<h2>Method</h2>
<p>Cover commitments first, then maximise Σ contribution after hire. Each vessel takes at most one voyage at its best feasible lift; idle vessels contribute zero.</p>
<p>Voyage contribution = freight revenue − commission − bunker cost − port costs − daily hire × voyage days. TCE = (freight revenue − commission − bunker cost − port costs) ÷ voyage days.</p>
<p>Avg TCE: {"Σ voyage TCE ÷ number of voyages" if avg_basis.lower().startswith("simple") else "Σ cashflow before hire ÷ Σ voyage days"}.</p>
</main></body></html>'''.encode("utf-8")
