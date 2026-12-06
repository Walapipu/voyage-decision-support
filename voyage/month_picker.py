"""Shared bunker-price month picker."""
from calendar import month_abbr
from datetime import date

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
      if (!buttons[next].disabled) buttons[next].focus();  // months without prices are skipped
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


def unavailable_message():
    st.html('<div class="month-unavailable" role="alert"><h2>Oops, we don’t have the data for this month.</h2>'
            '<p>Try another month.</p></div>')


def month_picker(periods, on_change, *, reset_inside=False):
    """Bunker-price month popover. Only months with prices in the data can be picked; the rest
    are shown disabled, and the year arrows stop at the first and last years that have data, so
    newly ingested months become pickable on their own. reset_inside puts the return to laycan
    months in the popover with the reset icon (the Overview), so it reads as a month reset."""
    state = st.session_state
    period = state.price_period
    available = set(periods)
    years = sorted({int(p[:4]) for p in available}) or [date.today().year]
    first = period or (min(available) if available else str(years[0]))
    initial_year = min(max(int(first[:4]), years[0]), years[-1])
    label = f"{month_abbr[int(period[5:])]} {period[:4]}" if period else "Laycan month"

    def sync_year():
        if state.price_calendar:
            state.picker_year = initial_year

    def step_year(offset):
        year = (state.get("picker_year") or initial_year) + offset
        state.picker_year = min(years[-1], max(years[0], year))

    def commit(value):
        state.price_period = value
        state.price_calendar = False
        state.pop("plan_context", None)
        if value is None or value in available:
            on_change()

    def choose(month):
        year = state.get("picker_year") or initial_year
        commit(None if month is None else f"{year:04d}-{month:02d}")

    with st.popover(label, icon=":material/calendar_month:", key="price_calendar",
                    on_change=sync_year, width="stretch", wrap=True):
        with st.container(key="price_month_panel", gap="small"):
            st.html(_CALENDAR_KEYS, unsafe_allow_javascript=True)
            if state.get("picker_year") not in years:
                state.picker_year = initial_year
            year = state.picker_year
            with st.container(key="price_month_header", horizontal=True, vertical_alignment="center", gap="small"):
                st.button("Previous year", icon=":material/chevron_left:", key="price_year_previous",
                          on_click=step_year, args=(-1,), disabled=year <= years[0])
                st.html(f'<p class="price-year">{year}</p>')
                st.button("Next year", icon=":material/chevron_right:", key="price_year_next",
                          on_click=step_year, args=(1,), disabled=year >= years[-1])
            with st.container(key="price_month_grid"):
                for month in range(1, 13):
                    value = f"{year:04d}-{month:02d}"
                    st.button(month_abbr[month], key=f"price_month_{month}", width="stretch",
                              type="primary" if value == period else "secondary", on_click=choose, args=(month,),
                              disabled=value not in available,
                              help=None if value in available else "No bunker prices for this month in the data")
            st.button("Reset to laycan month" if reset_inside else "Use laycan month", key="price_month_auto",
                      width="stretch", on_click=choose, args=(None,), type="tertiary",
                      icon=":material/replay:" if reset_inside else None, disabled=reset_inside and period is None)
