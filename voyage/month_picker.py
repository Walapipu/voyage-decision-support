"""Shared bunker-price month picker."""
from calendar import month_abbr
from datetime import date
from pathlib import Path

import streamlit as st


_CALENDAR_KEYS = """
<span class="month-picker-key-handler" hidden></span>
<script>
if (!window.kingfishMonthPickerKeys) {
  window.kingfishMonthPickerKeys = true;
  document.addEventListener("keydown", event => {
    const cell = event.target.closest(".st-key-price_month_grid button");
    if (!cell || event.altKey || event.ctrlKey || event.metaKey) return;
    const offsets = {ArrowLeft: -1, ArrowRight: 1, ArrowUp: -4, ArrowDown: 4, PageUp: -12, PageDown: 12};
    const offset = offsets[event.key];
    if (offset === undefined) return;

    const panel = cell.closest(".st-key-price_month_panel");
    const buttons = [...cell.closest(".st-key-price_month_grid").querySelectorAll("button")];
    const next = buttons.indexOf(cell) + offset;
    event.preventDefault();
    if (next >= 0 && next < buttons.length) {
      buttons[next].focus();
      return;
    }

    const yearButton = panel.querySelector(next < 0 ? ".st-key-price_year_previous button" : ".st-key-price_year_next button");
    if (yearButton?.disabled) return;
    yearButton?.click();
    buttons[(next + buttons.length) % buttons.length].focus();
  });
}
</script>
"""


_reka_month_picker = st.components.v2.component(
    "reka_month_picker",
    js=Path(__file__).with_name("month_picker.js").read_text(encoding="utf8"),
    isolate_styles=False,
)


def unavailable_message():
    st.html('<div class="month-unavailable" role="alert"><h2>Oops, we don’t have the data for this month.</h2>'
            '<p>Try another month.</p></div>')


def month_picker(periods, on_change):
    state = st.session_state
    period = state.price_period
    first = period or min(periods, default=str(date.today().year))
    initial_year = int(first[:4])
    label = f"{month_abbr[int(period[5:])]} {period[:4]}" if period else "Laycan month"

    def sync_year():
        if state.price_calendar:
            state.picker_year = initial_year

    def step_year(offset):
        state.picker_year = min(9999, max(1, (state.get("picker_year") or initial_year) + offset))

    def commit(value):
        state.price_period = value
        state.price_calendar = False
        state.pop("plan_context", None)
        if value is None or value in periods:
            on_change()

    def choose(month):
        year = state.get("picker_year") or initial_year
        commit(None if month is None else f"{year:04d}-{month:02d}")

    def choose_from_reka():
        value = state.reka_price_month.month
        if isinstance(value, str):
            try:
                parsed = date.fromisoformat(f"{value}-01")
            except ValueError:
                return
            commit(parsed.isoformat()[:7])

    with st.popover(label, icon=":material/calendar_month:", key="price_calendar",
                    on_change=sync_year, width="stretch", wrap=True):
        with st.container(key="price_month_panel", gap="small"):
            st.html(_CALENDAR_KEYS, unsafe_allow_javascript=True)
            if state.get("price_calendar"):
                _reka_month_picker(
                    key="reka_price_month",
                    data={"period": period, "initialYear": initial_year},
                    on_month_change=choose_from_reka,
                )
            if "picker_year" not in state:
                state.picker_year = initial_year
            with st.container(key="price_month_fallback", gap="small"):
                with st.container(key="price_month_header", horizontal=True, vertical_alignment="center", gap="small"):
                    year = state.get("picker_year") or initial_year
                    st.button("Previous year", icon=":material/chevron_left:", key="price_year_previous",
                              on_click=step_year, args=(-1,), disabled=year <= 1)
                    year = st.number_input("Year", min_value=1, max_value=9999, step=1, format="%d",
                                           key="picker_year", label_visibility="collapsed") or initial_year
                    st.button("Next year", icon=":material/chevron_right:", key="price_year_next",
                              on_click=step_year, args=(1,), disabled=year >= 9999)
                with st.container(key="price_month_grid"):
                    for month in range(1, 13):
                        value = f"{year:04d}-{month:02d}"
                        st.button(month_abbr[month], key=f"price_month_{month}", width="stretch",
                                  type="primary" if value == period else "secondary", on_click=choose, args=(month,))
            st.button("Use laycan month", key="price_month_auto", width="stretch", on_click=choose, args=(None,), type="tertiary")
