"""Settings panel for overriding market hire and freight (Cargill clarifications, answers 9 and 11).

Nothing applies until Save. Save and Reset write data/rate_overrides.json through voyage.market,
which clears every cached result so all pages recompute with the new rates.
"""
import streamlit as st

from voyage.dashboard import e, heading
from voyage.market import clear_overrides, market_rates, save_overrides

COLUMNS = [1.7, 1, 1.1, 1.8]
SECTIONS = (
    ("hire", "Market hire by vessel", "USD/day", "offers", "hire_usd_per_day", 50.0, "%.0f", ",.0f"),
    ("freight", "Market freight by cargo", "USD/t", "quotes", "rate_usd_per_tonne", 0.05, "%.2f", ",.2f"),
)


def _row_label(key, entry):
    tag = ' <span class="tag warn">Override</span>' if entry["source"] == "override" else ""
    return (f'<div class="rate-id"><b>{e(key)}</b>{tag}</div>'
            f'<div class="rate-basis">{e(entry["basis"])}</div>')


def _header(unit):
    cols = st.columns(COLUMNS, vertical_alignment="bottom")
    for col, text in zip(cols, ("Item and default basis", f"Default ({unit})", f"In use ({unit})", "Quote date / source")):
        col.html(f'<div class="rate-col">{e(text)}</div>')


def _section(kind, title, unit, group, field, step, fmt, shown, version):
    entries = market_rates()[group]
    heading(title, f"{len(entries)} items in {unit}")
    _header(unit)
    proposed = {}
    for key, entry in entries.items():
        label, default, value, note = st.columns(COLUMNS, vertical_alignment="center")
        label.html(_row_label(key, entry))
        default.html(f'<div class="rate-default num">{entry["default_" + field]:{shown}}</div>')
        amount = value.number_input(f"{title}: {key} ({unit})", min_value=0.01, step=step, format=fmt,
                                    value=float(entry[field]), key=f"rate_{kind}_{key}_{version}",
                                    label_visibility="collapsed")
        text = note.text_input(f"Quote date or source for {key}", value=entry["note"], max_chars=120,
                               placeholder="Optional, e.g. broker, 3 Mar 2026" if key == next(iter(entries)) else "Optional", key=f"rate_note_{kind}_{key}_{version}",
                               label_visibility="collapsed")
        proposed[key] = {"value": amount, "note": text}
    return proposed


def rate_overrides_panel():
    state = st.session_state
    version = state.setdefault("rate_form_version", 0)
    with st.container(border=True, key="rate_overrides"):
        heading("Market rate overrides", "Hire and freight used by every page, the assistant and exports")
        st.caption("Each field starts at the rate in use. Defaults come from the data pack's FFA references "
                   "(Documents › Market rate assumptions). Enter a dated broker or trader quote to override one. "
                   "Nothing changes until you save. Saved on this server for all users.")
        with st.form("rate_overrides_form", border=False, enter_to_submit=False):
            proposed = {kind: _section(kind, *rest, version) for kind, *rest in SECTIONS}
            with st.container(key="rate_actions", horizontal=True):
                save = st.form_submit_button("Save", type="primary", icon=":material/save:")
                reset = st.form_submit_button("Reset to defaults", icon=":material/restart_alt:")
        status = state.pop("rate_status", None)
        if status:
            (st.error if status[0] == "error" else st.success)(status[1])
    if save or reset:
        try:
            if reset:
                clear_overrides()
                message = ("success", "Overrides cleared. All pages use the default rates.")
            else:
                stored = save_overrides(proposed["hire"], proposed["freight"])
                count = len(stored["hire_usd_per_day"]) + len(stored["freight_usd_per_tonne"])
                message = ("success", f"Saved. {count} override{'s' if count != 1 else ''} in use." if count
                           else "Saved. No values differ from the defaults.")
        except ValueError as exc:
            state.rate_status = ("error", str(exc))
            st.rerun()
        except OSError:
            state.rate_status = ("error", "Could not write the overrides file on this server.")
            st.rerun()
        state.rate_status = message
        state.rate_form_version = version + 1   # fresh widgets pre-filled with the new values
        st.rerun()
