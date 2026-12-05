"""Plan-row insight for the Overview: which assignments the trader changed from the
recommendation, the reasons they recorded, and which planned voyages could switch vessel.

Clarifications - Round 2, answer 2: a better position after discharge or a customer commitment
can justify a different choice, and the trader records that reason. Answer 6: show both ships
when a plausible change in price or delay reverses their ranking, with the contribution gap in
dollars and percent and what would change the decision; answer 5 bounds "plausible" at fuel
price +/-20% and 0 to 5 extra days of delay."""
from datetime import datetime, timezone
from functools import lru_cache

from voyage.data import derived
from voyage.decision import switch_point
from voyage.plan import DEFAULT_CONTROLS, _allows, _charter_allows, _options, build_plan
from voyage.policy import load_policy

NOTES_KEY = "plan_notes"
NOTE_LIMIT = 2000
FUEL_BOUND = 0.20       # fuel price +/-20% (answer 5)
DELAY_BOUND = 5.0       # 0 to 5 extra days (answer 5)
CHALLENGERS = 3         # strongest feasible alternatives per cargo, by base contribution
# (factor, direction, bound): every plausible change searched for each pair.
MOVES = (("bunker_increase", 1, FUEL_BOUND), ("bunker_increase", -1, FUEL_BOUND),
         ("idle_delay_days", 1, DELAY_BOUND), ("discharge_delay_days", 1, DELAY_BOUND),
         ("ballast_delay_days", 1, DELAY_BOUND))


def assignment(plan):
    return {v["vessel_id"]: v["cargo_id"] for v in plan["voyages"]}


def recommended_assignment(period):
    """The unedited recommendation: the plan with no rules, pins or charter limit."""
    return assignment(build_plan(period, controls=DEFAULT_CONTROLS))


def changed_from_recommendation(vessel_id, current, original):
    """True when the vessel's cargo (or idleness) differs from the recommendation. This covers a
    vessel moved to another cargo, one that took over a cargo another vessel carried, and one
    left idle or newly used."""
    return current.get(vessel_id) != original.get(vessel_id)


def note_status(note, vessel_id, current, original):
    """'applies' while the vessel still carries the cargo the note was written for and that
    assignment still differs from the recommendation; otherwise 'stale'. Stale notes are kept,
    so a reset followed by the same edit does not lose the trader's text."""
    if not note:
        return None
    applies = (note.get("cargo") == current.get(vessel_id)
               and changed_from_recommendation(vessel_id, current, original))
    return "applies" if applies else "stale"


def save_note(notes, vessel_id, text, current, original, now=None):
    """Store, replace or (with empty text) clear a vessel's reason. Returns a status message.
    Raises ValueError when the vessel's assignment matches the recommendation."""
    text = str(text or "").strip()[:NOTE_LIMIT]
    if not text:
        if notes.pop(vessel_id, None) is None:
            return f"No reason was recorded for {vessel_id}."
        return f"Cleared the reason for {vessel_id}."
    if not changed_from_recommendation(vessel_id, current, original):
        raise ValueError(f"{vessel_id} matches the recommendation. Change its assignment before recording a reason.")
    notes[vessel_id] = {"cargo": current.get(vessel_id), "original_cargo": original.get(vessel_id), "text": text,
                        "saved_at": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")}
    return f"Recorded the reason for {vessel_id}."


def _pct(gap, a, b):
    """Gap as a share of the larger (leading) contribution, as in decision.ranking_evidence."""
    leader = abs(max(a, b))
    return 100 * gap / leader if leader else None


@derived
@lru_cache(maxsize=512)
def _switch(cargo, vessel, challenger, period):
    """Smallest plausible change, relative to its bound, that makes `challenger` earn at least as
    much as `vessel` on `cargo` with both still feasible; None if nothing in range does. Cached
    per pair, so a plan edit only searches the pairs it creates."""
    found, policy = [], load_policy()
    for factor, direction, bound in MOVES:
        result = switch_point(cargo, vessel, challenger, factor, period, policy, direction=direction)
        if result and result["cause"] == "economics" and abs(result["switch_at"]) <= bound + 1e-9:
            found.append((abs(result["switch_at"]) / bound, dict(result, direction=direction)))
    return min(found, key=lambda pair: pair[0], default=None)


@derived
@lru_cache(maxsize=16)
def switch_candidates(period=None, controls=DEFAULT_CONTROLS):
    """{vessel_id: candidate} for each planned voyage whose vessel has a challenger within reach.

    For voyage V -> C the challengers are the CHALLENGERS other vessels that can feasibly carry C
    (owned or market, allowed by the session's rules and charter policy), strongest first. A
    challenger qualifies when a plausible fuel or delay change makes it earn at least as much as V
    on C with both ships still feasible, or when the base contribution gap is within the near-tie
    threshold. The plan optimises the whole fleet, so a challenger may already earn more on C
    alone ("fleet_level"): its gap is then negative, and only a near tie qualifies it, since no
    change is needed for it to lead this cargo. The smallest move wins; near ties without a
    switch rank after every switch."""
    plan = build_plan(period, controls=controls)
    options, _, hired, committed = _options(period)
    rules = dict(controls.rules)
    near_tie = float(load_policy().near_tie_pct)
    carries = assignment(plan)
    found = {}
    for voyage in plan["voyages"]:
        vessel, cargo, own = voyage["vessel_id"], voyage["cargo_id"], voyage["contribution"]
        rivals = sorted(((other, row) for (other, c), row in options.items()
                         if c == cargo and other != vessel and _allows(rules.get(other, "any"), cargo, committed)
                         and _charter_allows(controls, other, cargo, hired, committed)),
                        key=lambda pair: (-pair[1]["voyage_contribution_usd"], pair[0]))[:CHALLENGERS]
        best = None
        for other, row in rivals:
            theirs = row["voyage_contribution_usd"]
            gap = own - theirs
            switch = _switch(cargo, vessel, other, period) if gap > 0 else None
            pct = _pct(gap, own, theirs)
            near = pct is not None and abs(pct) <= near_tie
            if not switch and not near:
                continue
            move, result = switch if switch else (None, None)
            if result:  # the switch search uses each ship's largest legal lift: quote its own gap
                gap = result["baseline_gap_usd"]
                pct = _pct(gap, own, own - gap)
            candidate = {"vessel_id": vessel, "cargo_id": cargo, "challenger": other,
                         "challenger_cargo": carries.get(other), "contribution": own,
                         "challenger_contribution": theirs, "gap_usd": gap, "gap_pct": pct,
                         "near_tie": near, "near_tie_pct": near_tie, "fleet_level": gap <= 0,
                         "factor": result["factor"] if result else None,
                         "switch_at": result["switch_at"] if result else None, "move": move}
            rank = (move is None, move or 0, abs(gap))
            if best is None or rank < best[0]:
                best = (rank, candidate)
        if best:
            found[vessel] = best[1]
    return found


def _money(value):
    return f"${abs(value):,.0f}"


def _share(pct):
    return f"{abs(pct):.2f}%" if abs(pct) < .1 else f"{abs(pct):.1f}%"


def change_phrase(candidate, short=False):
    """What moves: 'fuel +2.9%', '2.9 d ballast delay' (short) or 'adding 2.9 days of delay
    before arrival at the load port' (long)."""
    factor, at = candidate["factor"], candidate["switch_at"]
    if factor == "bunker_increase":
        return f"fuel {'+' if at >= 0 else '−'}{_share(at * 100)}"
    what = {"idle_delay_days": ("load-port wait", "waiting at the load port"),
            "discharge_delay_days": ("discharge delay", "delay at the discharge port"),
            "ballast_delay_days": ("ballast delay", "delay before arrival at the load port")}[factor]
    if at < 1:
        hours = max(1, round(at * 24))
        amount = f"{hours} h" if short else f"{hours} hour{'s' if hours != 1 else ''}"
    else:
        amount = f"{at:.1f} d" if short else f"{at:.1f} days"
    return f"{amount} {what[0]}" if short else f"adding {amount} of {what[1]}"


def describe(candidate):
    """(chip label, tooltip, aria label) for a switch candidate."""
    vessel, other, cargo = candidate["vessel_id"], candidate["challenger"], candidate["cargo_id"]
    gap, pct = candidate["gap_usd"], candidate["gap_pct"]
    share = f" ({_share(pct)})" if pct is not None else ""
    threshold = f"{candidate['near_tie_pct']:g}%"
    busy = (f" {other} carries {candidate['challenger_cargo']} in this plan, so a switch would also re-plan "
            f"{candidate['challenger_cargo']}."
            if candidate.get("challenger_cargo") else "")
    if candidate["fleet_level"]:
        label = f"{other} ahead alone"
        tip = (f"On {cargo} alone {other} earns {_money(gap)}{share} more than {vessel}, within the {threshold} "
               f"near-tie alert. The fleet plan keeps {vessel} here because moving {other} to {cargo} "
               f"lowers the fleet total. Both ships are feasible.{busy}")
        return label, tip, f"{vessel} is within {threshold} of {other} on {cargo}"
    lead = f"At base {vessel} earns {_money(gap)}{share} more than {other} on {cargo}."
    if candidate["factor"]:
        change = change_phrase(candidate)
        label = f"{other} if {change_phrase(candidate, short=True)}"
        tip = (f"{lead} {change[0].upper()}{change[1:]} would make {other} the better ship for {cargo}; "
               f"both stay feasible. Checked fuel ±20% and up to 5 days of delay.{busy}")
    else:
        label = f"{other} within {_share(pct)}"
        tip = (f"{lead} That is within the {threshold} near-tie alert. No fuel change within ±20% or delay "
               f"up to 5 days reverses the ranking on its own. Both ships are feasible.{busy}")
    return label, tip, f"{vessel} could switch to {other} on {cargo}"


def _cargo_id(cargo):
    return cargo if isinstance(cargo, str) else cargo["cargo_id"]


def shippy_suggestions(plan, focus=None, candidates=None, alternative=False, limit=3):
    """Questions for the Ask Shippy drawer, led by what currently needs attention in the plan.

    Order: why the selected voyage (and its own switch alert, if any); then an uncovered committed
    cargo, a plan the desk has changed from the recommendation, the nearest switch alert, the
    tightest laycan and an unassigned market cargo; routine questions about the selected or tightest
    voyage fill any space left. Everything is
    read from the current plan, so the questions follow new data, pins and applied switches."""
    candidates = candidates or {}
    voyages = plan["voyages"]
    if not voyages:
        return ["Which committed cargoes can the owned fleet cover?"]
    picks = []

    def add(question):
        if question and question not in picks:
            picks.append(question)

    def switch_question(c):
        if c.get("near_tie"):
            return f'How close is {c["challenger"]} to {c["vessel_id"]} on {c["cargo_id"]}?'
        return f'What would make {c["challenger"]} take {c["cargo_id"]} from {c["vessel_id"]}?'

    if focus:
        add(f'Why is {focus["cargo_id"]} on {focus["vessel_id"]}?')
        if focus["vessel_id"] in candidates:
            add(switch_question(candidates[focus["vessel_id"]]))
    for cargo in plan.get("uncovered") or ():
        add(f"Why is {_cargo_id(cargo)} not covered by the plan?")
        break
    if alternative:
        add("How does my plan compare with the recommended plan?")
    if candidates:
        nearest = min(candidates.values(), key=lambda c: (not c.get("near_tie"), abs(c.get("move") or 0)))
        add(switch_question(nearest))
    tight = plan.get("tightest")
    if tight and tight.get("tight"):
        add(f'How much delay can {tight["vessel_id"]} absorb before the {tight["cargo_id"]} laycan closes?')
    uncovered = {_cargo_id(c) for c in plan.get("uncovered") or ()}
    for cargo in plan.get("unassigned") or ():
        if _cargo_id(cargo) not in uncovered:
            add(f"Why is {_cargo_id(cargo)} left unassigned?")
            break
    base = focus or tight or voyages[0]
    add(f'Why is {base["cargo_id"]} on {base["vessel_id"]}?')
    add(f'Compare all options for {base["cargo_id"]} at {base["lift"]:,.0f} t')
    return picks[:limit]


def assistant_context(plan, conditions=()):
    """plan_summary plus what the drawer's suggestions ask about: switch alerts, how an edited
    plan compares with the recommendation, and market cargoes left unassigned. conditions are the
    plan card's scenario conditions (voyage.scenarios); when set, one line gives them and the
    fleet re-planned under them."""
    from voyage.plan import plan_summary
    controls = plan.get("controls", DEFAULT_CONTROLS)
    lines = [plan_summary(plan)]
    if plan["voyages"]:
        alerts = [describe(c)[1] for c in switch_candidates(plan["period"], controls).values()]
        if alerts:
            lines.append("Switch alerts: " + " ".join(alerts))
    recommended = build_plan(plan["period"], controls=DEFAULT_CONTROLS)
    current, original = assignment(plan), assignment(recommended)
    if current != original:
        moves = [f"{v} {original.get(v) or 'idle'} to {current.get(v) or 'idle'}"
                 for v in sorted(set(current) | set(original)) if current.get(v) != original.get(v)]
        lines.append(f"This is an alternative plan edited by the desk, not the recommendation. Moves from the "
                     f"recommended plan: {', '.join(moves)}. Contribution after hire ${plan['contribution']:,.0f} "
                     f"against ${recommended['contribution']:,.0f} recommended "
                     f"({plan['contribution'] - recommended['contribution']:+,.0f})")
    uncovered = set(plan.get("uncovered") or ())
    market = [_cargo_id(c) for c in plan.get("unassigned") or () if _cargo_id(c) not in uncovered]
    if market:
        lines.append(f"Market cargoes left unassigned: {', '.join(market)}")
    if conditions:
        from voyage.scenarios import context_line
        lines.append(context_line(plan["period"], tuple(conditions), controls))
    return "; ".join(lines)
