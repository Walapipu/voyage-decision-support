"""How the Overview's Avg TCE is averaged across the plan's voyages (Settings).

Cargill defines TCE per voyage only (voyage cashflow before hire ÷ voyage days) and ranks plans by
total contribution, so the fleet average is a display choice. The default is the simple mean.
"""
import streamlit as st

SIMPLE, WEIGHTED = "Simple mean", "Days-weighted"
BASES = (SIMPLE, WEIGHTED)
VOYAGE_TCE = "Voyage TCE = (freight revenue − commission − bunker cost − port costs) ÷ voyage days"
TIPS = {
    SIMPLE: ["Avg TCE = Σ voyage TCE ÷ number of voyages", VOYAGE_TCE,
             "Each voyage counts equally, whatever its length", "Switch to days-weighted in Settings"],
    WEIGHTED: ["Avg TCE = Σ cashflow before hire ÷ Σ voyage days",
               "Cashflow before hire = freight revenue − commission − bunker cost − port costs",
               "Longer voyages count for more", "Switch to the simple mean in Settings"],
}


def basis():
    value = st.session_state.get("tce_average", SIMPLE)
    return value if value in BASES else SIMPLE


def average(plan):
    """The plan's Avg TCE on the chosen basis, or None without voyages."""
    return plan["fleet_tce"] if basis() == WEIGHTED else plan["avg_tce"]


def tip():
    return "\n".join(TIPS[basis()])
