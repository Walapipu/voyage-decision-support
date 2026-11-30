"""Laycan slack display. The engine and the planning threshold always use days."""
import streamlit as st

from voyage.plan import TIGHT_SLACK_DAYS


def unit():
    return st.session_state.get("laycan_unit", "Days").lower()


def amount(days):
    return days * 24 if unit() == "hours" else days


def format_slack(days, *, places=1, signed=False):
    return f"{amount(days):{'+' if signed else ''}.{places}f} {unit()}"


def kpi(days):
    threshold = TIGHT_SLACK_DAYS
    tone = "slack-low" if days < threshold else "slack-high" if days > threshold else "slack-at"
    prefix = ""
    if days != threshold and round(amount(days), 1) == amount(threshold):
        prefix = "<" if days < threshold else ">"
    return prefix + format_slack(days), tone
