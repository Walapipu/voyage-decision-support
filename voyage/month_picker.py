"""Shared bunker-price month picker."""
from calendar import month_abbr
from datetime import date

import streamlit as st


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

    def choose(month):
        year = state.get("picker_year") or initial_year
        value = None if month is None else f"{year:04d}-{month:02d}"
        state.price_period = value
        state.price_calendar = False
        state.pop("plan_context", None)
        if value is None or value in periods:
            on_change()

    with st.popover(label, icon=":material/calendar_month:", key="price_calendar",
                    on_change=sync_year, width="stretch"):
        with st.container(key="price_month_panel", gap="small"):
            if "picker_year" not in state:
                state.picker_year = initial_year
            year = st.number_input("Year", min_value=1, max_value=9999, step=1, key="picker_year") or initial_year
            with st.container(key="price_month_grid"):
                for month in range(1, 13):
                    value = f"{year:04d}-{month:02d}"
                    st.button(month_abbr[month], key=f"price_month_{month}", width="stretch",
                              type="primary" if value == period else "secondary", on_click=choose, args=(month,))
            st.button("Use laycan month", key="price_month_auto", width="stretch", on_click=choose, args=(None,))
