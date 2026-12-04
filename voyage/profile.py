"""Local prototype profile state, explicitly not an authentication system."""
import streamlit as st


def toggle_theme():
    st.session_state.dark_mode = not st.session_state.get("dark_mode", True)


def logout():
    for key in list(st.session_state):
        del st.session_state[key]
    st.session_state.logged_out = True


def replay_tour():
    st.session_state.profile_menu = False
    st.session_state.tour_replay = True


def close_profile():
    st.session_state.edit_profile = False


@st.dialog("Profile settings", on_dismiss=close_profile)
def profile_settings():
    st.caption("Set the name and role shown in your workspace for this session.")
    with st.form("profile_form"):
        name = st.text_input("Display name", value=st.session_state.get("profile_name", "Yi Heng"), max_chars=60)
        role = st.text_input("Role", value=st.session_state.get("profile_role", "Freight planner"), max_chars=80)
        save = st.form_submit_button("Save profile", type="primary")
    if save:
        if not name.strip():
            st.error("Enter a display name.")
        else:
            st.session_state.profile_name = name.strip()
            st.session_state.profile_role = role.strip()
            st.session_state.edit_profile = False
            st.rerun()


def open_hotkeys():
    st.session_state.profile_menu = False
    st.session_state.show_hotkeys = True


def close_hotkeys():
    st.session_state.show_hotkeys = False


def _keys(*names, joiner="then"):
    caps = f' <span class="hk-join">{joiner}</span> '.join(f"<kbd>{name}</kbd>" for name in names)
    return f'<span class="hk-keys">{caps}</span>'


# (page, [(keys html, what it does)]). Keycaps show the keys in the order they are pressed.
HOTKEYS = [
    ("Anywhere", [
        (_keys("Shift", "Tab"), "Next tab. Hold Shift, then press Tab"),
        (_keys("Tab", "Shift"), "Previous tab. Hold Tab, then press Shift. From Overview this opens the profile menu"),
    ]),
    ("Overview", [
        (_keys("↑", "↓", joiner="or"), "Previous or next vessel in the plan card"),
    ]),
    ("Voyages", [
        (_keys("←", "→", joiner="or"), "Press the left or right arrow button"),
        (_keys("Space"), "Select"),
        (_keys("↓"), "Focus the search box. Press Space to start typing"),
        (_keys("↓", "↓"), "Ranking method menu. Press Space to open it"),
    ]),
]


def hotkeys_html():
    groups = "".join(
        f'<section class="hk-group"><h4>{page}</h4><dl>'
        + "".join(f"<dt>{keys}</dt><dd>{what}</dd>" for keys, what in rows)
        + "</dl></section>"
        for page, rows in HOTKEYS)
    return f'<div class="hk-sheet">{groups}</div>'


@st.dialog("Keyboard shortcuts", on_dismiss=close_hotkeys)
def hotkeys_dialog():
    st.caption("Shortcuts pause while you type in a text box.")
    st.html(hotkeys_html())


def profile_menu():
    with st.popover(st.session_state.get("profile_name", "Yi Heng"), icon=":material/account_circle:",
                    key="profile_menu", width="stretch", on_change="rerun"):
        with st.container(key="profile_actions"):
            st.write(st.session_state.get("profile_role", "Freight planner"))
            if st.button("Profile settings", icon=":material/manage_accounts:", width="stretch"):
                st.session_state.edit_profile = True
            st.button("Replay page tour", icon=":material/tour:", on_click=replay_tour, width="stretch", key="replay_tour")
            st.button("Help", icon=":material/keyboard:", on_click=open_hotkeys, width="stretch", key="hotkeys_help")
            st.button("Log out", icon=":material/logout:", on_click=logout, width="stretch")
            st.caption("Ends this session and clears its conversation.")
    if st.session_state.get("edit_profile"):
        profile_settings()
    elif st.session_state.get("show_hotkeys"):
        hotkeys_dialog()
