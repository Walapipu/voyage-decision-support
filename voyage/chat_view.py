"""Reusable chat panel for the dashboard and full assistant view."""
import re
from html import escape

import streamlit as st

from voyage.jump_nav import jump_anchor, jump_rail
from voyage.month_picker import unavailable_message
from voyage.plan import controls_summary
from voyage.plan_session import active_controls
from voyage.ui import render_evidence


def clear_chat():
    st.session_state.chat_generation = st.session_state.get('chat_generation', 0) + 1
    st.session_state.messages = []
    st.session_state.pending = None
    st.session_state.chat_error = None
    st.session_state.force_comparison = False
    st.session_state.pop("selection_from_chat", None)


def start_new_chat():
    clear_chat()
    st.session_state.close_voyage_selectors = True
    for key in ('selected_vessel', 'selected_cargo', 'selected_lift'):
        st.session_state[key] = None


def selection_from_evidence(evidence):
    """Choose the last calculated voyage or the lead vessel in its comparison."""
    for item in reversed(evidence):
        if item["tool"] not in {"compare_vessels", "calculate_voyage"}:
            continue
        rows = item["result"].get("rows")
        if not rows:
            continue
        # Comparisons are ordered by the requested objective.
        row = rows[0]
        return {"selected_vessel": row["vessel_id"], "selected_cargo": row["cargo_id"],
                "selected_lift": float(row["selected_lift_tonnes"]),
                "price_period": row.get("bunker_price_override", row["bunker_price_period"])}
    return None


MONTHS = {m: i + 1 for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"))}


def selection_from_prompt(text, state):
    """Read cargo, vessel, lift and month straight from a typed question, so the KPIs and
    heat map follow the conversation even before (or without) a model tool call.
    Only explicit mentions are used; a missing vessel is filled by the engine's top
    feasible candidate for that cargo and lift."""
    from voyage.data import load_tables
    from voyage.decision import compare_vessels

    tables = load_tables()
    lowered = text.lower()
    cargoes = {c["cargo_id"]: c for c in tables["committed_cargoes"] + tables["market_cargoes"]}
    vessels = {v["vessel_id"] for v in tables["managed_vessels"] + tables["market_vessels"]}
    periods = {r["period"] for r in tables["bunker_forward_curve"]}
    found = {}
    if match := re.search(r"\b(cc|mc)[\s-]?0*(\d{1,2})\b", lowered):
        found["selected_cargo"] = f"{match[1].upper()}-{int(match[2]):02d}"
    if match := re.search(r"\b(mf|mv)[\s-]?0*(\d{1,2})\b", lowered):
        found["selected_vessel"] = f"{match[1].upper()}-{int(match[2]):02d}"
    for match in re.finditer(r"(\d[\d,]*(?:\.\d+)?)\s*(k\b|kt\b|thousand\b)?\s*(t\b|mt\b|tonnes?\b|tons?\b)?", lowered):
        if not (match[2] or match[3] or "," in match[1]):
            continue
        amount = float(match[1].replace(",", "")) * (1000 if match[2] else 1)
        if 1000 <= amount <= 1_000_000:
            found["selected_lift"] = amount
            break
    if match := re.search(r"\b(20\d\d)-(\d{2})\b", lowered):
        month = f"{match[1]}-{match[2]}"
    elif match := re.search(r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b\.?\s*(20\d\d)?", lowered):
        # "may" is only a month when a year follows it ("May 2026", not "may I").
        month = None if match[1] == "may" and not match[2] else f"{match[2] or '2026'}-{MONTHS[match[1][:3]]:02d}"
    else:
        month = None
    if month in periods:
        found["price_period"] = month
    found = {k: v for k, v in found.items() if (k != "selected_cargo" or v in cargoes) and (k != "selected_vessel" or v in vessels)}
    cargo = found.get("selected_cargo") or state.get("selected_cargo")
    if not found or cargo is None:
        return None
    lift = found.get("selected_lift") or state.get("selected_lift")
    if cargo != state.get("selected_cargo") and "selected_lift" not in found:
        lift = float(cargoes[cargo]["nominal_quantity_tonnes"])  # the contract quantity, not a guess
    if lift and "selected_vessel" not in found:
        rows = compare_vessels(cargo, lift, found.get("price_period") or state.get("price_period"))["rows"]
        found["selected_vessel"] = rows[0]["vessel_id"]
    return {**found, "selected_cargo": cargo, "selected_lift": lift}


def selection_label():
    state = st.session_state
    lift = state.get("selected_lift")
    parts = [state.get("selected_vessel"), state.get("selected_cargo"),
             f"{lift:,.0f} t" if lift else None, state.get("price_period")]
    chosen = [p for p in parts if p]
    return "Voyage inputs" + (": " + ", ".join(chosen) if chosen else "")


def ask(text):
    """Queue a question and point the selection at any voyage it names."""
    st.session_state.pending = text
    typed = selection_from_prompt(text, st.session_state)
    if typed:
        st.session_state.selection_from_chat = typed
    st.session_state.close_voyage_selectors = True
    st.session_state.chat_error = None
    st.session_state.force_comparison = False


def plan_edit_reply(edits):
    from voyage.plan_session import apply_plan_actions
    try:
        result = apply_plan_actions(edits)
    except ValueError as exc:
        return f"Plan unchanged. {exc}"
    return (f'{result["message"]} Overview covers {result["covered"]} of {result["commitments"]} '
            f'committed cargoes. Portfolio contribution after hire is \\${result["contribution"]:,.0f}.')


def replacement_reply(cargo_id, min_slack_days):
    """Vessels that can take a cargo over in the current plan, answered by the engine directly."""
    from voyage.tools import plan_replacements
    result = plan_replacements(cargo_id, min_slack_days)
    held = f" from {result['current_vessel']}" if result["current_vessel"] else ""
    buffer = f" with at least {min_slack_days:g} days of laycan slack" if min_slack_days is not None else ""
    if not result["replacements"]:
        reply = (f"No vessel can take {cargo_id}{held}{buffer} without leaving a covered committed cargo "
                 "uncovered. The plan is unchanged.")
    else:
        reply = (f"Vessels that can take {cargo_id}{held}{buffer}, best for the plan first. Each option "
                 "re-plans the rest of the fleet, so a busy vessel is listed only when its cargo stays covered.")
    return {"reply": reply, "evidence": [{"tool": "plan_replacements", "result": result}]}


def shortcut(text):
    """Run a /shortcut on the engine and record it in the conversation. False when text is a normal question."""
    from voyage.commands import run_command
    from voyage.market import all_cargoes
    from voyage.plan_requests import parse_plan_request, parse_replacement_request
    edit = parse_plan_request(text)
    replacement = None if edit else parse_replacement_request(text)
    if edit:
        result = {"reply": plan_edit_reply([edit])}
    elif replacement and replacement[0] in all_cargoes():
        result = replacement_reply(*replacement)
    else:
        result = run_command(text, st.session_state)
    if result is None:
        return False
    st.session_state.messages.extend([{"role": "user", "content": text},
                                      {"role": "assistant", "content": result["reply"], "evidence": result.get("evidence", [])}])
    if result.get("selection"):
        st.session_state.selection_from_chat = result["selection"]
    if result.get("page"):
        st.session_state.goto_page = result["page"]  # applied before the navigation widget is drawn
    st.session_state.close_voyage_selectors = True
    st.session_state.chat_error = None
    return True


def _question_label(text, number):
    """Make a short, single-line navigation label for a user question."""
    snippet = " ".join(text.split())
    if len(snippet) > 72:
        snippet = snippet[:71].rstrip() + "…"
    return f"{number}. {snippet}" if snippet else f"Question {number}"


def render_chat(controls=None, suggestions=(), compact=False, missing_month=False):
    from voyage.chat import chat_reply

    for key, value in {"messages": [], "pending": None, "chat_error": None}.items():
        if key not in st.session_state:
            st.session_state[key] = value
    generation = st.session_state.get('chat_generation', 0)
    messages = st.session_state.messages
    pending = st.session_state.pending
    rail_key = f"shippy-{'drawer' if compact else 'full'}-{generation}"
    questions = [(index, message["content"]) for index, message in enumerate(messages)
                 if message["role"] == "user"]
    if pending:
        questions.append((len(messages), pending))
    entries = {index: (f"{rail_key}-{index}", _question_label(text, number))
               for number, (index, text) in enumerate(questions, start=1)} if len(questions) >= 4 else {}
    # Remount the scrolling panel as well as the composer on New chat.
    # Streamlit's stick-to-bottom autoscroll fights the first upward scroll (a rubber-band), so it is
    # off; the page script scrolls to the newest message only when a message is added.
    with st.container(height=400, border=False, key=f"chat_scroll_{generation}", autoscroll=False):
        if not messages and not pending:
            name = escape(st.session_state.get('profile_name', 'Yi Heng'))
            st.html(f'<div class="chat-welcome"><h2>Hello, {name}.</h2><p>Ask about a voyage, cargo or fuel plan</p></div>')
        for message_index, message in enumerate(messages):
            if message_index in entries:
                jump_anchor(entries[message_index][0])
            with st.chat_message(message["role"]):
                st.markdown(message["content"])
                if message.get("notice"):
                    st.caption(message["notice"])
                if message.get("truncated"):
                    st.warning("The answer reached its response limit and may be incomplete.")
                render_evidence(message.get("evidence", []), key_prefix=f"reply_{message_index}", compact=compact)
        retry = False
        if pending:
            if len(messages) in entries:
                jump_anchor(entries[len(messages)][0])
            with st.chat_message("user"):
                st.markdown(pending)
            if st.session_state.chat_error:
                st.error(st.session_state.chat_error)
                retry = st.button("Retry question")
                if st.button("Discard question"):
                    st.session_state.pending = None
                    st.session_state.chat_error = None
                    st.rerun()
            progress = st.empty()
    if entries:
        jump_rail(list(entries.values()), label="Jump to a question", key=rail_key)
    with st.container(key="composer"):
        if missing_month:
            unavailable_message()
        if controls:
            # Collapsed by default and after every question, so answers keep the room.
            with st.expander(selection_label(), icon=":material/tune:", key="voyage_selectors", on_change="rerun"):
                controls()
        if suggestions and not st.session_state.pending:
            with st.container(key="suggestions", horizontal=True, gap="small"):
                for index, question in enumerate(suggestions):
                    st.button(question, key=f"suggest_{index}", on_click=ask, args=(question,), type="tertiary")
        prompt = st.chat_input("Ask about a voyage, or type / for shortcuts", key=f'chat_prompt_{st.session_state.get("chat_generation", 0)}', max_chars=4000, disabled=bool(st.session_state.pending) or missing_month)
    if prompt and prompt.strip():
        if not shortcut(prompt.strip()):
            ask(prompt.strip())
        st.rerun()
    if st.session_state.pending and not missing_month and (not st.session_state.chat_error or retry):
        question = {"role": "user", "content": st.session_state.pending}
        history = [{"role": m["role"], "content": m["content"]} for m in st.session_state.messages]
        # Explicit UI selection, not fabricated tool evidence. The model still runs tools.
        selection = {key: st.session_state.get(key) for key in
                     ('selected_vessel', 'selected_cargo', 'selected_lift', 'price_period')}
        summary = st.session_state.get("plan_context")
        plan_context = (f"Active session fleet plan from the voyage engine: {summary}" if summary else
                        f"Active fleet controls: {controls_summary(active_controls())}.")
        context = {"role": "system", "content": f'Current UI selections: {selection}. None means unselected; no complete voyage is selected unless vessel, cargo and lift are all present. Do not invent missing selections. Answer conceptual voyage and freight questions normally; redirect unrelated questions to KingFish support. Ask for missing inputs unless the user wants to optimise lift within the cargo tolerance. An unset price month uses the laycan opening month. Run tools for numeric answers; UI selections are not calculation results. {plan_context}'}
        try:
            with progress, st.spinner("Shipping…"):
                answer = chat_reply(history + [context, question], force_comparison=st.session_state.get("force_comparison", False))
            if generation == st.session_state.get('chat_generation', 0):
                edits = answer.pop("plan_edits", [])
                if edits:
                    answer["content"] = plan_edit_reply(edits)
                st.session_state.messages.extend([question, {"role": "assistant", **answer}])
                selection = selection_from_evidence(answer.get("evidence", []))
                if selection:
                    st.session_state.selection_from_chat = selection
                st.session_state.pending = None
                st.session_state.chat_error = None
                st.session_state.force_comparison = False
        except ValueError as exc:
            if generation == st.session_state.get('chat_generation', 0):
                st.session_state.chat_error = str(exc)
        st.rerun()
