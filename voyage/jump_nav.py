"""In-panel navigation for voyage sections and long assistant conversations."""
from html import escape
from pathlib import Path

import streamlit as st


_rail = st.components.v2.component(
    "kingfish_jump_rail",
    js=Path(__file__).with_name("jump_nav.js").read_text(encoding="utf-8"),
    isolate_styles=False,
)


def jump_anchor(key):
    """Mark the next Streamlit element as a navigation destination."""
    st.html(f'<span hidden class="kf-jump-anchor" data-jump-id="{escape(key, quote=True)}"></span>')


def jump_rail(entries, *, label, key):
    _rail(key=key, data={"entries": entries, "label": label}, width="stretch")
