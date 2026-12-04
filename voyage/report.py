"""Self-contained Analytics export built only from executed engine evidence."""
from datetime import datetime, timezone
from html import escape
import json

from voyage.analysis import analyst_facts, result_frame
from voyage.charts import earnings_chart, cost_chart, duration_chart
from voyage.decision import TCE_GAP_NOTE
from voyage.fuel import shortage_message
from voyage.market import inputs_rows


def _inputs_table(rows, unit, e):
    body = "".join(
        f'<tr><td>{e(r["ID"])}</td><td>{r["Value"]:,.2f}</td><td>{e(r["Status"])}</td>'
        f'<td>{r["Default"]:,.2f}</td><td>{e(r["Basis"])}</td><td>{e(r["Quote date / source"]) or "-"}</td></tr>'
        for r in rows)
    return (f'<div class="table-wrap"><table><thead><tr><th>ID</th><th>In use ({unit})</th><th>Status</th>'
            f'<th>Default ({unit})</th><th>Default basis</th><th>Quote date / source</th></tr></thead>'
            f'<tbody>{body}</tbody></table></div>')


def _notes_section(notes, e):
    """Trader plan notes, {vessel_id: {"cargo", "original_cargo", "text", "saved_at"}}; read defensively."""
    if not isinstance(notes, dict):
        return ""
    items = []
    for vessel, note in sorted(notes.items(), key=lambda item: str(item[0])):
        if not isinstance(note, dict) or not str(note.get("text") or "").strip():
            continue
        cargo, original = note.get("cargo"), note.get("original_cargo")
        voyage = f"{cargo or 'Idle'}" + (f" (plan: {original or 'Idle'})" if original != cargo else "")
        saved = f', saved {e(note["saved_at"])}' if note.get("saved_at") else ""
        items.append(f'<li><b>{e(vessel)}</b> on {e(voyage)}{saved}<br>{e(str(note["text"]).strip())}</li>')
    return f'<h3>Trader notes</h3><ul>{"".join(items)}</ul>' if items else ""


def analytics_report(case, plan_notes=None):
    """The Analytics HTML report. plan_notes are the trader's plan notes, if any (session state)."""
    comparison = case["comparison"]
    rows = comparison["rows"]
    ranking = comparison.get("ranking")
    facts = analyst_facts(rows, ranking)
    focus = next(row for row in rows if row["vessel_id"] == facts["focus_vessel"])
    cargo = case["cargo"]
    e = lambda value: escape(str(value))
    frame = result_frame(rows)
    frame["Status"] = ["Feasible" if row.get("ranking_eligible", row["feasible"]) else
                       "Excluded: " + ", ".join(row["failed_checks"] or row.get("stress_failed_checks", []))
                       for row in rows]
    frame = frame.rename(columns={"vessel_id": "Vessel", "voyage_days": "Days", "tce_usd_per_day": "TCE (USD/day)",
        "voyage_contribution_usd": "Contribution (USD)", "profit_margin_pct": "Margin (%)"})
    columns = ["Vessel", "Status", "Days", "TCE (USD/day)", "Contribution (USD)", "Margin (%)"]
    if ranking:
        frame = frame.rename(columns={"selected_lift_tonnes": "Lift (t)", "stress_contribution_usd": "Stress (USD)"})
        columns = ["Vessel", "Lift (t)", *columns[1:], "Stress (USD)"]
    table = frame[columns].to_html(
        index=False, escape=True, border=0, float_format=lambda value: f"{value:,.2f}")
    warnings = []
    for row in rows:
        notes = list(row["warnings"])
        if not row.get("ranking_eligible", row["feasible"]):
            checks = row["failed_checks"] or row.get("stress_failed_checks", [])
            notes.insert(0, "Excluded from ranking. Failed checks: " + ", ".join(checks) + ".")
        if not row["fuel_pass"]:
            notes.append(shortage_message(row))
        warnings.extend(f"<li><b>{e(row['vessel_id'])}</b>: {e(note)}</li>" for note in notes)
    figures = []
    if facts["feasible_count"]:
        figures.append(("Earnings comparison", earnings_chart(rows, dark=False)))
    figures.extend([(f"Cost drivers: {focus['vessel_id']}", cost_chart(focus, dark=False)),
                    ("Voyage time: all evaluated options", duration_chart(rows, dark=False))])
    charts = "".join(f"<section><h2>{e(title)}</h2>" + figure.to_html(full_html=False,
        include_plotlyjs=(idx == 0), config={"displaylogo": False, "responsive": True}) + "</section>"
        for idx, (title, figure) in enumerate(figures))
    conventions = "".join(f"<tr><th>{e(key.replace('_', ' ').title())}</th><td>{e(value)}</td></tr>"
        for key, value in comparison["conventions"].items())
    focus_label = "Highest contribution among feasible options"
    if not facts["feasible_count"]:
        focus_label = "No eligible options for this objective. Cost figures below are hypothetical."
    elif ranking and ranking["objective"] != "contribution":
        focus_label = ranking["label"]
    stress_note = ""
    if ranking and ranking["winner"]:
        stress_note = (f'<p>{e(ranking["status_display"])}. Stressed contribution '
                       f'USD {focus["stress_contribution_usd"]:,.2f}.</p>')
        if ranking["objective"] == "tce":
            stress_note += f'<p>{e(TCE_GAP_NOTE)}</p>'
    if ranking:
        scenario = comparison["stress_scenario"]
        stress_note += (f'<p>Stress case uses {scenario["bunker_increase"]:.0%} higher bunker prices, '
                       f'{scenario["port_cost_increase"]:.0%} higher port charges and '
                       f'{scenario["idle_delay_days"]:g} extra idle days at loading.</p>')
    inputs = inputs_rows()
    overridden = sum(r["Status"] == "Override" for r in inputs)
    inputs_html = (
        '<h2>Inputs</h2><p>Market hire and freight used in every result above. Defaults are derived from the '
        "data pack's FFA references (Documents › Market rate assumptions); overrides were entered in Settings. "
        + (f"{overridden} of {len(inputs)} values are overridden.</p>" if overridden else "All values are defaults.</p>")
        + "<h3>Market hire by vessel</h3>" + _inputs_table([r for r in inputs if r["Input"] == "Market hire"], "USD/day", e)
        + "<h3>Market freight by cargo</h3>" + _inputs_table([r for r in inputs if r["Input"] == "Market freight"], "USD/t", e)
        + f'<h3>Modelling policy</h3><div class="table-wrap"><table>{conventions}</table></div>'
        + _notes_section(plan_notes, e))
    generated = datetime.now(timezone.utc).strftime("%d %b %Y, %H:%M UTC")
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>KingFish Analytics - {e(focus['cargo_id'])}</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#f0f4f8;color:#14243b;font:15px/1.6 Arial,sans-serif}}
main{{max-width:1100px;margin:32px auto;padding:28px;background:white;border-radius:12px}}
h1{{margin:0;font-size:30px}}h2{{font-size:20px;margin:24px 0 12px}}h3{{font-size:16px;margin:16px 0 8px}}p{{margin:8px 0}}.muted{{color:#62768e}}
.summary{{background:#edf6ff;border-left:4px solid #087bf5;padding:16px;margin:20px 0}}
.table-wrap{{overflow-x:auto}}table{{border-collapse:collapse;width:100%;font-size:13px}}th,td{{padding:10px;text-align:left;border-bottom:1px solid #e0e7ef;vertical-align:top}}th{{background:#f3f6fa}}
li{{margin:8px 0}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px}}section{{break-inside:avoid}}
@media(max-width:600px){{main{{margin:0;padding:16px;border-radius:0}}}}@media print{{body{{background:white}}main{{margin:0;padding:0;max-width:none}}.modebar{{display:none!important}}}}
</style></head><body><main>
<header><p class="muted">KingFish Voyage Decision Support</p><h1>Analytics report</h1><p class="muted">Generated {generated}</p></header>
<p><b>{e(focus['cargo_id'])}</b>: {e(cargo['load_port'])} → {e(cargo['discharge_port'])}, {focus['selected_lift_tonnes']:,.0f} tonnes, bunker price month {e(focus['bunker_price_period'])}</p>
<p>Selected vessel: {e(case['row']['vessel_id'])}. {e(comparison['scope'])}</p>
<div class="summary"><b>{e(focus_label)}</b><p>{e(focus['vessel_id'])}: contribution USD {focus['voyage_contribution_usd']:,.2f} and TCE USD {focus['tce_usd_per_day']:,.2f}/day. {facts['feasible_count']} of {facts['evaluated_count']} options are feasible.</p></div>
<p>TCE is before hire; contribution is after hire for the whole voyage. Voyage durations differ, so contribution ranking is not a fleet allocation plan.</p>
<h2>Vessel comparison</h2><div class="table-wrap">{table}</div>
<h2>Feasibility and planning notes</h2><ul>{''.join(warnings) or '<li>No additional engine warnings.</li>'}</ul>
{charts}
{inputs_html}
<h2>Methodology and assumptions</h2>
<p>Fuel is valued at the loading port's regional price proxy for the selected month. A price proxy does not establish a bunkering location. Canal cost is provisionally zero.</p>
{stress_note}
<p>Market quotes and fleet-wide allocation are outside this comparison.</p>
<details><summary>Full calculation evidence</summary><pre>{e(json.dumps(comparison, indent=2))}</pre></details>
</main></body></html>'''
