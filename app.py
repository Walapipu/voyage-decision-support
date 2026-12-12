"""KingFish dashboard. Run: python -m streamlit run app.py"""
import json
from pathlib import Path
import pandas as pd
import streamlit as st

from voyage.assets import brand_logo_uri
from voyage.data import load_tables, index
from voyage.market import offer_table, quote_table, inputs_csv
from voyage.rates_view import rate_overrides_panel
from voyage.dashboard_data import dashboard_case, candidates_case, suggested_lift
from voyage.voyages_view import voyages_page, apply_suggested_lift, lift_edited, ranking_basis_changed
from voyage.dashboard import apply_theme, help_icon, page_heading, comparison_table, result_frame
from voyage import tce_display
from voyage.plan import DEFAULT_CONTROLS, build_plan
from voyage.plan_insight import assistant_context
from voyage.plan_session import active_conditions, active_controls, apply_plan_action
from voyage import overview, patch_notes
from voyage.chat_view import render_chat, start_new_chat
from voyage.commands import COMMANDS
from voyage.policy import load_policy, conventions
from voyage.openrouter import load_settings
from voyage.report import analytics_report
from voyage.ui import render_evidence
from voyage.analytics_data import periods, ranking_lift
from voyage.analytics_view import FEASIBLE_ONLY, analytics_page
from voyage.month_picker import month_picker, unavailable_message, what_if_tag
from voyage.profile import toggle_theme, profile_menu
from voyage.tour import tour

st.set_page_config(page_title="KingFish: Voyage Decision Support", page_icon=str(Path(__file__).resolve().parent / "assets/oceanflow-crown.png"), layout="wide", initial_sidebar_state="auto")
if st.session_state.get("logged_out"):
    st.title("Session ended")
    st.write("Your profile and conversation were cleared for this session.")
    if st.button("Start new session"):
        st.session_state.logged_out = False
        st.rerun()
    st.stop()
NAV_PAGES = ["Overview", "AI Assistant", "Voyages", "Analytics", "Dataset", "Reports", "Documents", "Settings"]
DATASET_VIEWS = ["Fleet", "Freight", "Ports"]
SELECTION_DEFAULTS = dict.fromkeys(("selected_vessel", "selected_cargo", "selected_lift", "price_period"))
for key, value in {**SELECTION_DEFAULTS, "dark_mode":True, "map_view":"Selected",
                   "ranking_objective":"contribution", "laycan_unit":"Days", "tce_average":"Simple mean", "an_show":FEASIBLE_ONLY,
                   "dataset_view":"Fleet"}.items():
    if key not in st.session_state:
        st.session_state[key] = value
# The Overview has no vessel, cargo or lift widgets; re-assigning keeps these values when
# their widgets are not drawn on a run instead of letting Streamlit discard them.
for key in ("selected_vessel", "selected_cargo", "selected_lift", "price_period", "map_view", "ranking_objective", "laycan_unit", "tce_average", "an_show", "dataset_view"):
    st.session_state[key] = st.session_state[key]

# Apply chat results before Streamlit instantiates the bound selector widgets.
selection_from_chat = st.session_state.pop("selection_from_chat", None)
if selection_from_chat:
    st.session_state.update(selection_from_chat)
    if selection_from_chat.get("selected_lift"):
        st.session_state.lift_is_suggested = False
    st.session_state.voyage_port = st.session_state.voyage_query = st.session_state.voyage_globe_focus = None
    st.session_state.voyage_globe_trail = []
    st.session_state.voyage_globe_resume = st.session_state.voyage_globe_stage = None
# A chat shortcut such as /voyages switches page; this must happen before the navigation radio exists.
if goto_page := st.session_state.pop("goto_page", None):
    st.session_state.page = goto_page
# Fleet, Freight and Ports are views inside the Dataset page; an old page name opens that view.
if st.session_state.get("page") in DATASET_VIEWS:
    st.session_state.dataset_view = st.session_state.page
    st.session_state.page = "Dataset"
if st.session_state.pop("close_voyage_selectors", False):
    st.session_state.voyage_selectors = False


def reset_lift():
    # A new cargo starts at the ranking's suggested lift; the lift box stays editable.
    apply_suggested_lift()
    if st.session_state.get("page") == "Analytics":
        st.session_state.an_basis = "selected" if st.session_state.selected_lift else "best"
    # A cargo picked in the top bar ends any Voyages search in progress.
    st.session_state.voyage_port = st.session_state.voyage_query = st.session_state.voyage_globe_focus = None
    st.session_state.voyage_globe_trail = []
    st.session_state.voyage_globe_resume = st.session_state.voyage_globe_stage = None

with st.sidebar:
    st.html(f'<div class="brand"><img class="brandmark" src="{brand_logo_uri()}" alt="KingFish crown"/><div><b>KingFish</b><small>Voyage planner</small></div></div>')
    page = st.radio("Navigation", NAV_PAGES, label_visibility="collapsed", key="page")
    with st.container(key="sidebar_foot"):
        user_col, theme_col = st.columns([1, .22], vertical_alignment="center", gap="small")
        with user_col:
            profile_menu()
        with theme_col:
            st.button("", icon=":material/dark_mode:", key="theme_button", on_click=toggle_theme)

tables = load_tables()
apply_theme(st.session_state.dark_mode)
# The Voyages search accepts free text; Streamlit labels that option "Add: …", which
# reads as creating a record. Relabel it while the search box has focus.
st.html("""<script>(() => {
  if (window.__kingfishSearchLabel) return; window.__kingfishSearchLabel = true;
  const relabel = () => {
    if (!document.activeElement || !document.activeElement.closest('.st-key-voyage_search')) return;
    document.querySelectorAll('[data-testid="stSelectboxVirtualDropdown"] [role="option"]').forEach(option => {
      const walker = document.createTreeWalker(option, NodeFilter.SHOW_TEXT);
      for (let node = walker.nextNode(); node; node = walker.nextNode())
        if (node.nodeValue.startsWith('Add: ')) node.nodeValue = 'Search all: ' + node.nodeValue.slice(5);
    });
  };
  // No hover tooltips anywhere: drop native title attributes as elements appear.
  const untitle = () => document.querySelectorAll('[title]').forEach(el => el.removeAttribute('title'));
  // Ask Shippy drawer. Opening and closing stay in the browser, so the drawer remains mounted
  // and the conversation and any unsent draft survive while it is closed.
  // Where supported it is a manual popover: the browser puts it in the top layer with its own
  // ::backdrop, so no z-index stacking or separate veil elements are needed. It cannot be a
  // dialog element, because Streamlit owns its children and would break if they were moved into one.
  const body = document.body, drawer = () => document.querySelector('.st-key-shippy');
  const canPop = 'showPopover' in HTMLElement.prototype, isOpen = () => body.classList.contains('shippy-open');
  const openShippy = () => {
    body.classList.add('shippy-open');
    setTimeout(() => drawer()?.querySelector('textarea')?.focus(), 160);
  };
  const closeShippy = () => {
    if (!isOpen()) return;
    body.classList.remove('shippy-open');
    document.querySelector('.ask-shippy')?.focus();
  };
  document.addEventListener('click', event => {
    if (event.target.closest('[data-shippy-open]')) openShippy();
    else if (event.target.closest('[data-shippy-close]')) closeShippy();
    else if (isOpen() && drawer()) {
      // A click outside the drawer closes it instead of acting on the page. On the backdrop the
      // target is the drawer itself, at a point outside its box.
      const panel = drawer(), t = event.target, r = panel.getBoundingClientRect();
      // Picking a slash shortcut hides the menu before the button comes up, so its click lands on the
      // page body; that click, and any on the menu or the tooltip, belongs to the drawer.
      if (menuPick || t.closest('.slash-menu, .kf-tip')) { menuPick = false; return; }
      const outside = t === panel ? event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom
                                  : !panel.contains(t);
      if (outside) { event.preventDefault(); event.stopPropagation(); closeShippy(); }
    }
  }, true);
  // Slash shortcuts: typing "/" in a chat box lists them above it; click or Tab fills one in.
  const COMMANDS = __COMMANDS__;
  let menu = null, menuPick = false;
  document.addEventListener('pointerdown', () => { menuPick = false; }, true);
  const menuOpen = () => menu && !menu.hidden;
  const hideMenu = () => {
    if (!menuOpen()) return;
    menu.hidden = true;
    if (canPop && menu.matches(':popover-open')) menu.hidePopover();
  };
  const fill = (box, text) => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(box, text);
    box.dispatchEvent(new Event('input', {bubbles: true}));
    box.focus(); box.setSelectionRange(text.length, text.length);
  };
  const showMenu = box => {
    const word = box.value.slice(1).toLowerCase();
    const typed = box.value[0] === '/' && /^[a-z]*$/.test(word);
    const matches = typed ? COMMANDS.filter(c => c[0].slice(1).startsWith(word)) : [];
    if (!matches.length) return hideMenu();
    if (!menu) {
      menu = document.createElement('div'); menu.className = 'slash-menu'; menu.setAttribute('role', 'listbox');
      if (canPop) menu.popover = 'manual';  // top layer too, so it shows above the open drawer
      menu.addEventListener('mousedown', event => {
        const item = event.target.closest('[data-cmd]');
        if (item) { event.preventDefault(); menuPick = true; fill(menu.box, item.dataset.cmd + ' '); }
      });
      document.body.append(menu);
    }
    menu.box = box;
    menu.replaceChildren(...matches.map(([name, example, what]) => {
      const row = document.createElement('div'), b = document.createElement('b'), s = document.createElement('span'), ex = document.createElement('small');
      row.className = 'slash-item'; row.dataset.cmd = name; row.setAttribute('role', 'option');
      b.textContent = name; s.textContent = what; ex.textContent = example; row.append(b, s, ex); return row;
    }));
    const r = box.closest('[data-testid="stChatInput"]').getBoundingClientRect();
    Object.assign(menu.style, {left: r.left + 'px', width: r.width + 'px', bottom: (innerHeight - r.top + 6) + 'px'});
    menu.hidden = false;
    if (canPop && !menu.matches(':popover-open')) menu.showPopover();
  };
  const chatBox = el => el instanceof HTMLTextAreaElement && el.closest('[data-testid="stChatInput"]') ? el : null;
  document.addEventListener('input', event => { const box = chatBox(event.target); if (box) showMenu(box); });
  document.addEventListener('focusout', event => { if (chatBox(event.target)) hideMenu(); });
  document.addEventListener('keydown', event => {
    if (menuOpen() && event.key === 'Tab' && chatBox(event.target)) {
      event.preventDefault(); fill(event.target, menu.firstChild.dataset.cmd + ' '); return;
    }
    if (event.key === 'Escape' && !event.target.closest?.('.kf-jump-open')) {
      if (menuOpen()) { hideMenu(); return; }
      closeShippy();
    }
  }, true);
  const syncDrawer = () => {
    const panel = drawer();
    // Guarded: classList.remove rewrites the class attribute even when the class is absent, which
    // re-fires the class observer below and loops forever once the drawer has left the page.
    if (!panel) { if (body.classList.contains('shippy-open')) body.classList.remove('shippy-open'); return; }
    panel.setAttribute('role', 'dialog');
    panel.setAttribute('aria-labelledby', 'shippy-title');
    if (!canPop) { panel.toggleAttribute('inert', !isOpen()); return; }
    if (panel.getAttribute('popover') !== 'manual') panel.setAttribute('popover', 'manual');
    const shown = panel.matches(':popover-open');
    if (isOpen() && !shown) panel.showPopover();
    else if (!isOpen() && shown) panel.hidePopover();
  };
  // Chat panels: jump to the newest message when one is added, and otherwise leave the scroll alone.
  // Charts in an answer draw a moment later, so the jump repeats briefly unless the user scrolls first.
  const seen = new WeakMap(), touched = new WeakMap();
  const followChat = () => document.querySelectorAll('[class*="st-key-chat_scroll_"]').forEach(box => {
    const count = box.querySelectorAll('[data-testid="stChatMessage"]').length;
    if (count === seen.get(box)) return;
    if (!seen.has(box)) ['wheel', 'touchstart', 'pointerdown', 'keydown', 'kf-jump'].forEach(type =>
      box.addEventListener(type, () => touched.set(box, performance.now()), {passive: true}));
    seen.set(box, count);
    if (!count) return;
    const asked = performance.now();
    [0, 150, 500, 1000].forEach(delay => setTimeout(() => {
      if ((touched.get(box) || 0) < asked) box.scrollTop = box.scrollHeight;
    }, delay));
  });
  // Overview plan lists: a selection reruns the page and redraws the list. Chrome's scroll anchoring
  // keeps the list where it was, but Safari has none, so the redraw clamped the list upward and the
  // selected row scrolled away. Each list remembers where the user last scrolled it, and any scroll
  // the user did not make (a redraw clamping it) is put back. User scrolls are wheel, touch, scroll
  // keys and dragging the scrollbar; a click on a row is not one.
  const HELD_LISTS = ['plan_scroll', 'alt_scroll', 'alt_scroll_whole', 'unassigned_scroll'];
  const heldTop = new Map(), heldBound = new WeakSet();
  let userScrollAt = 0, draggingBar = false;
  const SCROLL_KEYS = new Set(['ArrowUp', 'ArrowDown', 'PageUp', 'PageDown', 'Home', 'End', ' ']);
  const userScrolled = () => draggingBar || performance.now() - userScrollAt < 700;
  const holdLists = () => HELD_LISTS.forEach(key => {
    const box = document.querySelector('.st-key-' + key);
    if (!box) return;
    if (!heldBound.has(box)) {
      heldBound.add(box);
      const mark = () => { userScrollAt = performance.now(); };
      box.addEventListener('wheel', mark, {passive: true});
      box.addEventListener('touchmove', mark, {passive: true});
      box.addEventListener('pointerdown', event => {
        // Only a press on the scrollbar itself, right of the content box, drags the list.
        if (event.clientX > box.getBoundingClientRect().left + box.clientWidth) draggingBar = true;
      });
      box.addEventListener('scroll', () => {
        if (userScrolled() || !heldTop.has(key)) heldTop.set(key, box.scrollTop);
        else if (Math.abs(box.scrollTop - heldTop.get(key)) > 1) requestAnimationFrame(holdLists);
      }, {passive: true});
      if (!heldTop.has(key)) heldTop.set(key, box.scrollTop);
    }
    const top = heldTop.get(key);
    if (!userScrolled() && Math.abs(box.scrollTop - top) > 1 && box.scrollHeight - box.clientHeight >= top - 1) box.scrollTop = top;
  });
  document.addEventListener('pointerup', () => { if (draggingBar) { draggingBar = false; userScrollAt = performance.now(); } }, true);
  // Scroll keys count wherever focus is: the Overview's arrow-key row stepping scrolls the list into view.
  document.addEventListener('keydown', event => { if (SCROLL_KEYS.has(event.key)) userScrollAt = performance.now(); }, true);
  // Voyages: clicking a candidate card or a specifications-table row selects that vessel through its
  // hidden per-vessel button, so the selection runs the same Streamlit callback. A drag that selected
  // text is left alone.
  document.addEventListener('click', event => {
    const t = event.target;
    if (!t.closest || String(getSelection()) || t.closest('[data-tip]')) return;
    const host = t.closest('[data-pick], [class*="st-key-cand_"]');
    const link = host && (host.dataset.pick ? host : host.querySelector('[data-pick]'));
    if (!link) return;
    const pick = document.querySelector('.st-key-pick_' + CSS.escape(link.dataset.pick) + ' button');
    if (pick) pick.click();
  });
  // Tooltips: any element with data-tip shows it in one fixed box on hover or keyboard focus.
  // Fixed positioning keeps it clear of the scrolling table that holds the check dots.
  // Where supported it is a manual popover, re-shown each time so it sits above any open menu,
  // dialog or drawer in the top layer (the plan row menu explains its unavailable items this way).
  let tip = null;
  const showTip = el => {
    if (!tip) {
      tip = document.createElement('div'); tip.className = 'kf-tip'; tip.setAttribute('role', 'tooltip');
      if (canPop) tip.popover = 'manual';
      body.append(tip);
    }
    // data-tip-bold: figures wrapped in ** show in bold. Built as text nodes, so the tip never parses HTML.
    if (el.hasAttribute('data-tip-bold')) tip.replaceChildren(...el.dataset.tip.split('**').map((part, i) => {
      if (!(i % 2)) return document.createTextNode(part);
      const b = document.createElement('b'); b.textContent = part; return b;
    }));
    else tip.textContent = el.dataset.tip;
    tip.hidden = false;
    if (canPop) { if (tip.matches(':popover-open')) tip.hidePopover(); tip.showPopover(); }
    const r = el.getBoundingClientRect(), w = tip.offsetWidth, h = tip.offsetHeight;
    const left = Math.max(8, Math.min(r.right - w, innerWidth - w - 8));
    const top = r.bottom + 6 + h > innerHeight - 8 ? Math.max(8, r.top - h - 6) : r.bottom + 6;
    Object.assign(tip.style, {left: left + 'px', top: top + 'px'});
  };
  const hideTip = () => {
    if (!tip) return;
    tip.hidden = true;
    if (canPop && tip.matches(':popover-open')) tip.hidePopover();
  };
  // Plan switch orbs: the dot shows or hides its chip; a click elsewhere or Escape closes it.
  const orbChip = orb => document.getElementById(orb.getAttribute('aria-controls'));
  const setOrb = (orb, open) => {
    orb.setAttribute('aria-expanded', String(open));
    const chip = orbChip(orb); if (chip) chip.hidden = !open;
  };
  const openOrbs = () => [...document.querySelectorAll('.plan-switch-orb[aria-expanded="true"]')];
  document.addEventListener('click', event => {
    const orb = event.target.closest && event.target.closest('.plan-switch-orb');
    openOrbs().forEach(open => { if (open !== orb && !orbChip(open)?.contains(event.target)) setOrb(open, false); });
    if (orb) setOrb(orb, orb.getAttribute('aria-expanded') !== 'true');
  });
  document.addEventListener('keydown', event => {
    if (event.key !== 'Escape') return;
    openOrbs().forEach(orb => {
      const inside = orb === document.activeElement || orbChip(orb)?.contains(document.activeElement);
      setOrb(orb, false);
      if (inside) orb.focus();
    });
  });
  // A row whose full-size select button covers it (Overview alternatives) takes the row's tip.
  // Icon-only buttons (Scenarios view) show their visually hidden label as the tip.
  const iconTip = t => {
    const button = t.closest('[class*="st-key-scn_act_"] button');
    if (button && !button.dataset.tip) button.dataset.tip = (button.querySelector('[data-testid="stMarkdownContainer"]')?.textContent || '').trim();
    return button;
  };
  const tipOf = t => t.closest && (t.closest('[data-tip]')
    || t.closest('[class*="st-key-plan_row_alt_"]')?.querySelector('[data-tip]') || iconTip(t));
  document.addEventListener('pointerover', event => { const el = tipOf(event.target); if (el) showTip(el); });
  document.addEventListener('pointerout', event => { if (tipOf(event.target)) hideTip(); });
  document.addEventListener('focusin', event => { const el = tipOf(event.target); if (el) showTip(el); else hideTip(); });
  document.addEventListener('focusout', event => { if (tipOf(event.target)) hideTip(); });
  document.addEventListener('keydown', event => { if (event.key === 'Escape') hideTip(); });
  // A scroll hides a hover tip, but a keyboard-focused row (scrolled into view by Tab) keeps its tip.
  document.addEventListener('scroll', () => {
    const el = document.activeElement && tipOf(document.activeElement);
    if (el && tip && !tip.hidden && document.activeElement.matches(':focus-visible')) showTip(el); else hideTip();
  }, true);
  // Voyages layout: the grid fills the view under the top bar, or grows so the first candidate card
  // shows in full; the table shows its header and the top three rows. Measured here because both
  // depend on rendered content. Batched to one measurement per frame.
  const root = document.documentElement;
  const setVar = (name, px) => { if (root.style.getPropertyValue(name) !== px + 'px') root.style.setProperty(name, px + 'px'); };
  let sizing = 0;
  const sizeVoyages = () => {
    sizing = 0;
    const grid = document.querySelector('.st-key-voyages_grid'), page = document.querySelector('.st-key-page_content');
    if (!grid || !page) return;
    const pageBox = page.getBoundingClientRect(), gridTop = grid.getBoundingClientRect().top;
    let height = page.clientHeight - (gridTop - pageBox.top + page.scrollTop) - 16;
    const list = grid.querySelector('.st-key-candidates_scroll'), first = list && list.querySelector('[class*="st-key-cand_"]');
    if (first) height = Math.max(height, list.getBoundingClientRect().top - gridTop + first.offsetHeight + 16);
    setVar('--voyage-grid-h', Math.round(height));
    const wrap = grid.querySelector('.matrix-wrap');
    if (wrap) {
      const head = wrap.querySelector('thead');
      let rows = (head ? head.offsetHeight : 0) + wrap.offsetHeight - wrap.clientHeight;
      [...wrap.querySelectorAll('tbody tr')].slice(0, 3).forEach(row => { rows += row.offsetHeight; });
      setVar('--voyage-matrix-h', Math.ceil(rows));
    }
  };
  const queueSize = () => { if (!sizing) sizing = requestAnimationFrame(sizeVoyages); };
  addEventListener('resize', queueSize);
  // Overview KPIs: a value counts up to its figure when it first shows or changes. Only the first
  // number moves ("5 of 7" counts the 5); a change of unit, such as $ to $M, counts up from zero.
  const kpiLast = new Map(), still = matchMedia('(prefers-reduced-motion: reduce)'), NUM = /-?[0-9][0-9,]*([.][0-9]+)?/;
  // Leaving Overview forgets the figures, so coming back to it counts them up from zero again.
  const countKpis = () => {
    const tiles = document.querySelectorAll('.kpi strong');
    if (!tiles.length) { kpiLast.clear(); return; }
    tiles.forEach(countKpi);
  };
  const countKpi = el => {
    const text = el.textContent;
    if (el.dataset.kfShown === text) return;
    const label = el.closest('.kpi')?.querySelector('h4')?.textContent || '';
    const from = kpiLast.get(label), m = text.match(NUM);
    kpiLast.set(label, text); el.dataset.kfShown = text;
    if (!m || still.matches) return;
    const end = parseFloat(m[0].replace(/,/g, '')), prev = from && from.match(NUM);
    const start = prev && from.replace(prev[0], '#') === text.replace(m[0], '#') ? parseFloat(prev[0].replace(/,/g, '')) : 0;
    if (start === end) return;
    const places = m[1] ? m[1].length - 1 : 0, head = text.slice(0, m.index), tail = text.slice(m.index + m[0].length);
    const fmt = new Intl.NumberFormat('en-US', {minimumFractionDigits: places, maximumFractionDigits: places, useGrouping: m[0].includes(',')});
    const t0 = performance.now(), ms = 700;
    const step = now => {
      const k = Math.min(1, (now - t0) / ms), eased = 1 - Math.pow(1 - k, 3);
      const shown = k === 1 ? text : head + fmt.format(start + (end - start) * eased) + tail;
      el.dataset.kfShown = shown; el.textContent = shown;
      if (k !== 1) requestAnimationFrame(step);
    };
    el.dataset.kfShown = head + fmt.format(start) + tail; el.textContent = el.dataset.kfShown;
    requestAnimationFrame(step);
  };
  new MutationObserver(() => { relabel(); untitle(); syncDrawer(); followChat(); holdLists(); countKpis(); queueSize(); }).observe(body, {childList: true, subtree: true, characterData: true});
  new MutationObserver(syncDrawer).observe(body, {attributes: true, attributeFilter: ['class']});
  untitle(); syncDrawer(); countKpis();
})();
(() => {
  // Analytics chart motion: bars grow, lines draw in and the waterfall rises. A chart animates when it
  // comes into view on each visit to Analytics and again whenever its data changes (a Replace, a filter),
  // but not on a hover or a theme change. State lives on the layer elements, so Plotly rewriting a
  // layer's class or reusing a layer cannot switch the motion off.
  if (window.__kingfishChartMotion) return; window.__kingfishChartMotion = true;
  const still = matchMedia('(prefers-reduced-motion: reduce)');
  const chartLayers = [
    ':is(.st-key-an_costs,.st-key-an_time) .barlayer2',
    ':is(.st-key-an_months,.st-key-an_lift) :is(.scatterlayer,.scatterlayer2)',
    '.st-key-an_focus .waterfalllayer'
  ].join(',');
  const shapes = '.point path, .js-line, .js-fill';
  const signature = layer => [...layer.querySelectorAll(shapes)].map(el => el.getAttribute('d')).join('|');
  // The shapes each chart animates, and the keyframes that hold them at their starting point.
  const parts = target => {
    if (target.matches('.scatterlayer,.scatterlayer2')) return [[target, {clipPath:'inset(0 100% 0 0) fill-box'}]];
    if (target.matches('.waterfalllayer')) {
      return [...target.querySelectorAll('.point path')].map(bar => {
        const point = bar.closest('.point').__data__;
        const down = point?.dir === 'decreasing' || (point?.isSum && point.s < 0);
        bar.style.transformOrigin = down ? 'center top' : 'center bottom';
        return [bar, {transform:'scaleY(0)'}];
      });
    }
    return [...target.querySelectorAll('.trace.bars')]
      .filter(group => group.__data__?.[0]?.trace?.meta?.grow_on_view)
      .flatMap(group => [...group.querySelectorAll('.point path')].map(bar => [bar, {transform:'scaleX(0)'}]));
  };
  // While a chart waits off screen, each shape is held at its start by an animation of its own (no
  // stylesheet), so the finished chart never flashes before it plays and nothing outlives the shape.
  const hold = target => {
    target.__kfHolds = parts(target).map(([el, start]) => el.animate([start, start], {duration: 1e9}));
  };
  const release = target => { (target.__kfHolds || []).forEach(a => a.cancel()); target.__kfHolds = null; };
  const play = target => {
    target.__kfPending = false;
    target.__kfPlayed = performance.now();
    release(target);
    if (still.matches) return;
    if (target.matches('.scatterlayer,.scatterlayer2')) {
      target.animate([{clipPath:'inset(0 100% 0 0) fill-box'}, {clipPath:'inset(0 0 0 0) fill-box'}],
                     {duration:750, easing:'ease-out'});
    } else if (target.matches('.waterfalllayer')) {
      for (const [bar, start] of parts(target)) {
        const point = bar.closest('.point').__data__;
        bar.animate([start, {transform:'scaleY(1)'}],
                    {duration:480, delay:(point?.i || 0) * 45, fill:'backwards', easing:'ease-out'});
      }
    } else {
      const segments = [];
      for (const [bar] of parts(target)) {
        const {x, width} = bar.getBBox();
        if (width) segments.push({bar, x, width});
      }
      if (!segments.length) return;
      const first = Math.min(...segments.map(({x}) => x));
      const last = Math.max(...segments.map(({x, width}) => x + width));
      const msPerPixel = 740 / Math.max(last - first, 1);
      for (const {bar, x, width} of segments) {
        bar.animate([{transform:'scaleX(0)'}, {transform:'scaleX(1)'}],
                    {delay:(x - first) * msPerPixel, duration:width * msPerPixel, fill:'backwards'});
      }
    }
  };
  const start = target => { try { play(target); } catch (err) { release(target); } };
  // Visibility is judged on the whole chart, not the layer: a held layer has shrunk to its starting
  // shape, so its own box is tiny and would only count as on screen once scrolled deep into view.
  const frame = layer => layer.closest('.js-plotly-plot') || layer;
  const revealAt = 0.15;
  const inView = el => {
    const r = frame(el).getBoundingClientRect();
    if (!r.width || !r.height || r.right <= 0 || r.left >= innerWidth) return false;
    const shown = Math.min(r.bottom, innerHeight) - Math.max(r.top, 0);
    return shown >= Math.min(r.height, innerHeight) * revealAt;
  };
  const startPending = box => box.querySelectorAll(chartLayers).forEach(layer => {
    if (layer.__kfPending) start(layer);
  });
  const chartObserver = new IntersectionObserver(entries => {
    for (const {target, isIntersecting} of entries) {
      if (!isIntersecting) continue;
      chartObserver.unobserve(target);
      startPending(target);
    }
  }, {threshold: revealAt});
  let visit = 0, onAnalytics = false;
  // Runs from the MutationObserver, which fires before the browser paints Plotly's new shapes, so a
  // chart on screen starts from its first frame and one off screen is held before anyone sees it.
  const watchCharts = () => {
    const here = !!document.querySelector('.st-key-an_costs, .st-key-an_time, .st-key-an_months');
    if (here && !onAnalytics) visit++;
    onAnalytics = here;
    document.querySelectorAll(chartLayers).forEach(layer => {
      if (!layer.querySelector(shapes)) return;
      const sig = signature(layer);
      if (layer.__kfSig === sig && layer.__kfVisit === visit) return;
      const sameVisit = layer.__kfVisit === visit;
      layer.__kfSig = sig; layer.__kfVisit = visit;
      // Plotly often redraws once more right after the first draw (sizing); that is not new data.
      if (sameVisit && (layer.__kfPending || performance.now() - (layer.__kfPlayed || 0) < 1500)) return;
      release(layer);
      layer.__kfPending = true;
      if (inView(layer)) { start(layer); return; }
      try { hold(layer); } catch (err) {}
      chartObserver.unobserve(frame(layer));
      chartObserver.observe(frame(layer));
    });
  };
  new MutationObserver(watchCharts).observe(document.body, {childList: true, subtree: true, attributes: true, attributeFilter: ['d']});
  // Scrolling (Streamlit scrolls an inner panel, not the window) also checks held charts, so one
  // plays as it comes into view even if the observer stays silent; the timer is a last resort.
  const startVisible = () => document.querySelectorAll(chartLayers).forEach(layer => {
    if (layer.__kfPending && inView(layer)) start(layer);
  });
  let scrollQueued = false;
  document.addEventListener('scroll', () => {
    if (scrollQueued) return;
    scrollQueued = true;
    requestAnimationFrame(() => { scrollQueued = false; startVisible(); });
  }, {capture: true, passive: true});
  setInterval(startVisible, 1000);
  watchCharts();
})();
(() => {
  // Page hotkeys, by the order keys go down. Hold Shift and press Tab for the next page; hold Tab
  // and press Shift for the previous one. Both wrap, so from Overview it is Settings. A Tab alone still moves
  // focus as usual. Paused while typing in a text box or while a dialog is open.
  if (window.__kingfishPageKeys) return; window.__kingfishPageKeys = true;
  const held = [];
  let combo = false;  // a combo fired while Tab is down: its key repeats must not move focus
  const typing = el => !!el && (el.isContentEditable || el.matches('textarea, select, input:not([type="checkbox"]):not([type="radio"]):not([type="button"])'));
  const paused = () => typing(document.activeElement) || document.body.classList.contains('shippy-open')
    || !!document.querySelector('[data-testid="stDialog"]');
  const go = step => {
    const options = [...document.querySelectorAll('[data-testid="stSidebar"] [data-testid="stRadioOption"]')];
    if (!options.length) return;
    const at = Math.max(0, options.findIndex(o => o.querySelector('input')?.checked));
    options[(at + step + options.length) % options.length].click();
  };
  const release = key => { const i = held.indexOf(key); if (i >= 0) held.splice(i, 1); if (key === 'Tab') combo = false; };
  document.addEventListener('keydown', event => {
    const key = event.key;
    if (key !== 'Tab' && key !== 'Shift') return;
    if (event.repeat) { if (key === 'Tab' && combo) event.preventDefault(); return; }
    if (!held.includes(key)) held.push(key);
    if (event.ctrlKey || event.altKey || event.metaKey || paused()) return;
    if (key === 'Tab' && held[0] === 'Shift') {
      event.preventDefault(); combo = true; go(1);
    } else if (key === 'Shift' && held[0] === 'Tab') {
      event.preventDefault(); combo = true; go(-1);
    }
  }, true);
  document.addEventListener('keyup', event => release(event.key), true);
  addEventListener('blur', () => { held.length = 0; combo = false; });
})();
(() => {
  // Voyages ticker board. A CSS transform animation runs ahead of the page on the compositor, so
  // pausing it on hover snapped it back a few pixels. Moving it here, frame by frame, makes hover
  // stop it exactly where it is. It keeps its place through a rerun while the text is the same.
  if (window.__kingfishTicker) return; window.__kingfishTicker = true;
  const still = matchMedia('(prefers-reduced-motion: reduce)');
  const secondsPerLoop = 60;
  let offset = 0, text = '', last = 0, running = false;
  const frame = now => {
    const board = document.querySelector('.ticker');
    const track = board?.querySelector('.ticker-track');
    if (!track || still.matches) { running = false; last = 0; return; }
    if (!track.__kfDriven) {
      track.__kfDriven = true;
      track.style.animation = 'none';
      if (board.textContent !== text) { text = board.textContent; offset = 0; }
    }
    const loop = track.scrollWidth / 2;
    if (last && loop > 0 && !board.matches(':hover')) {
      offset = (offset + Math.min(now - last, 100) / 1000 * loop / secondsPerLoop) % loop;
    }
    last = now;
    track.style.transform = `translate3d(${-offset}px,0,0)`;
    requestAnimationFrame(frame);
  };
  const wake = () => {
    if (running || still.matches || !document.querySelector('.ticker-track')) return;
    running = true;
    requestAnimationFrame(frame);
  };
  new MutationObserver(wake).observe(document.body, {childList: true, subtree: true});
  wake();
})();</script>""".replace("__COMMANDS__", json.dumps(COMMANDS)), unsafe_allow_javascript=True)


price_periods = periods()
missing_month = st.session_state.price_period is not None and st.session_state.price_period not in price_periods


def reset_price_month():
    st.session_state.update(price_period=None, price_calendar=False)
    st.session_state.pop("plan_context", None)
    ranking_basis_changed()


def pricing_control():
    # On the Overview the only selection is the month, so its reset sits in the month card itself,
    # beside the month. Elsewhere the icon beside the strip resets vessel, cargo, lift and month.
    on_overview_page = page == "Overview"
    with st.container(key="pricing_controls", horizontal=True, vertical_alignment="center", gap="small"):
        month_picker(price_periods, ranking_basis_changed, laycan_inside=not on_overview_page)
        if st.session_state.price_period:
            what_if_tag()
        if on_overview_page:
            st.button("Reset to laycan month", icon=":material/replay:", key="price_month_reset", type="tertiary",
                      help="Reset to laycan month", on_click=reset_price_month,
                      disabled=st.session_state.price_period is None)
        else:
            st.button("Reset page selections", icon=":material/replay:", key="reset_page",
                      help="Reset page selections", type="tertiary", on_click=reset_page_selections, args=(page,))


def reset_page_selections(active_page):
    state = st.session_state
    state.update(SELECTION_DEFAULTS, price_calendar=False, lift_is_suggested=False)
    # The shared cargo selection and the Voyages globe may have been set together.
    for key in ("picker_year", "plan_context", "voyage_search", "voyage_port", "voyage_query",
                "voyage_globe_focus", "voyage_globe_trail", "voyage_globe_resume", "voyage_globe_stage"):
        state.pop(key, None)
    if active_page == "Overview":
        state.map_view = "Selected"
        for key in ("plan_focus", "plan_whole", "plan_view"):
            state.pop(key, None)
    if active_page in ("Voyages", "Analytics"):
        state.ranking_objective = "contribution"
    if active_page == "Voyages":
        state.pop("voyage_filter", None)
    if active_page == "Analytics":
        state.an_show = FEASIBLE_ONLY
        for key in ("an_basis", "an_vessels", "an_cargoes", "analytics_focus"):
            state.pop(key, None)


def selection_controls(*, with_report=False):
    """Vessel, cargo, lift and price-month pickers. Shown in the assistant composer and on result pages."""
    with st.container(key="selection"):
        cols = st.columns(5 if with_report else 4, vertical_alignment="center", gap="small")
        vessel_col, cargo_col, lift_col, period_col = cols[:4]
        with vessel_col:
            st.selectbox("Selected vessel", [None] + [v["vessel_id"] for v in tables["managed_vessels"] + tables["market_vessels"]], format_func=lambda v: v or "Vessel", key="selected_vessel", label_visibility="collapsed", placeholder="Vessel")
        with cargo_col:
            st.selectbox("Cargo", [None] + [c["cargo_id"] for c in tables["committed_cargoes"] + tables["market_cargoes"]], format_func=lambda c: c or "Cargo", key="selected_cargo", on_change=reset_lift, label_visibility="collapsed", placeholder="Cargo")
        with lift_col:
            st.number_input("Selected lift (tonnes)", min_value=0.0, max_value=1000000.0, value=None, step=500.0, format="%.12g", key="selected_lift", on_change=lift_edited, label_visibility="collapsed", placeholder="Lift, tonnes")
        with period_col:
            pricing_control()
        if with_report:
            return cols[4].container(key="an_report", horizontal=True, horizontal_alignment="right")


def page_region(key, active):
    # Streamlit reuses children when two flex containers occupy the same delta path.
    # An inactive region must replace its entire subtree before the next page starts streaming.
    return st.container(key=key) if active else st.empty()


on_overview = page == "Overview"
has_workspace = page in ("Voyages", "Analytics", "Reports")
home = page_region("home", on_overview)
drawer = page_region("shippy", on_overview and not missing_month)
workspace = page_region("workspace", has_workspace)
content = page_region("assistant_page" if page == "AI Assistant" else "page_content", not on_overview)

if (page == "Voyages" and not missing_month and st.session_state.selected_cargo and not st.session_state.selected_lift
        and not (st.session_state.get("voyage_port") or st.session_state.get("voyage_query"))):
    apply_suggested_lift()

if has_workspace:
    with workspace:
        report_slot = selection_controls(with_report=page == "Analytics")

lift_selected = (st.session_state.selected_lift or 0) > 0
has_selection = lift_selected and all(st.session_state[k] is not None for k in ("selected_vessel", "selected_cargo"))
case = dashboard_case(st.session_state.selected_cargo, st.session_state.selected_lift, st.session_state.price_period, st.session_state.selected_vessel) if has_selection and not missing_month and page in ("Reports", "Analytics") else None
catalog = {"tables": tables, "ports": index(tables["ports"], "port_code")}

with (home if on_overview else content):
    if missing_month and (on_overview or has_workspace):
        if on_overview:
            overview.header(None, pricing_control)
        elif page != "Voyages":
            page_heading(page)
        unavailable_message()
    elif on_overview:
        try:
            plan = build_plan(st.session_state.price_period, controls=active_controls())
        except ValueError as exc:
            if active_controls() == DEFAULT_CONTROLS:
                raise
            st.error(f"Saved fleet edits are incompatible with the current data. {exc}")
            if st.button("Reset plan edits", key="recover_fleet_plan"):
                apply_plan_action("reset")
                st.rerun()
            st.stop()
        focus, chosen = overview.focus_voyage(plan), overview.focus_voyage(plan, default=False)
        st.session_state.plan_context = assistant_context(plan, active_conditions())
        overview.header(plan, pricing_control)
        overview.kpis(plan)
        with st.container(key="overview_main"):
            left, right = st.columns([1.5, 1], gap="small")
            with left:
                overview.plan_table(plan, focus, chosen)
            with right:
                overview.route_map(plan, focus, catalog["ports"])
        with st.container(key="overview_lower"):
            left, right = st.columns([1.5, 1], gap="small")
            with left:
                overview.fleet_timeline(plan, focus)
            with right:
                overview.next_availability(plan)
        overview.finish_deferred()

    elif page == "AI Assistant":
        with st.container(key="assistant_full"):
            title, new = st.columns([1, .06], vertical_alignment="center")
            with title:
                page_heading("AI voyage assistant", "Commercial analysis")
            with new:
                st.button("New chat", icon=":material/edit_square:", key="new_conversation", on_click=start_new_chat)
            render_chat(controls=selection_controls, missing_month=missing_month)

    elif page == "Voyages":
        cargo_id, lift = st.session_state.selected_cargo, st.session_state.selected_lift
        objective, period = st.session_state.ranking_objective, st.session_state.price_period
        # While the lift box holds the suggestion, each vessel is shown at its own best lift; a typed lift applies to all.
        per_vessel = bool(cargo_id and lift_selected and st.session_state.get("lift_is_suggested")
                          and lift == suggested_lift(cargo_id, period, objective))
        cc = candidates_case(cargo_id, lift, period, objective, per_vessel) if cargo_id is not None and lift_selected else None
        voyages_page(cc)

    elif page == "Analytics":
        cargo_id = st.session_state.selected_cargo
        objective = st.session_state.get("ranking_objective", "contribution")
        basis = st.session_state.get("an_basis") or ("selected" if lift_selected else "best")
        if basis == "selected" and not lift_selected:
            basis = "best"
        lift = ranking_lift(cargo_id, basis, st.session_state.selected_lift) if cargo_id else None
        analytics = case
        if cargo_id and (case is None or lift != st.session_state.selected_lift or objective != "contribution"):
            analytics = dashboard_case(cargo_id, lift, st.session_state.price_period,
                                       st.session_state.selected_vessel, objective=objective)

        with report_slot:
            if analytics:
                month = analytics["row"]["bunker_price_period"]
                st.download_button("Download report", analytics_report(analytics, st.session_state.get("plan_notes")),
                    file_name=f"kingfish_{cargo_id}_{month}_report.html",
                    mime="text/html", icon=":material/download:", key="analytics_report", on_click="ignore")
            else:
                st.download_button("Download report", data="", disabled=True, icon=":material/download:",
                    file_name="kingfish_analytics.html", mime="text/html", key="analytics_report")

        def ranking_panel():
            with st.expander("Rank the selected cargo", expanded=bool(analytics), key="an_ranking"):
                if analytics is None:
                    st.caption("Select a cargo to rank vessels.")
                    return
                render_evidence([{"tool": "compare_vessels", "result": analytics["comparison"]}],
                                key_prefix="cargo_ranking", compact=True)

        analytics_page(ranking_panel, basis, objective, ranking_basis_changed)

    elif page == "Reports" and not case:
        page_heading(page)
        st.info("Select a vessel, cargo and tonnage to view voyage results.")

    elif page == "Dataset":
        view = st.session_state.dataset_view or "Fleet"
        page_heading(view + " data", "Vessels, cargoes and ports")
        st.segmented_control("Dataset view", DATASET_VIEWS, key="dataset_view", required=True, label_visibility="collapsed")
        table_names = {"Fleet":["managed_vessels","market_vessels"], "Freight":["committed_cargoes","market_cargoes"], "Ports":["ports"]}[view]
        if view in ("Fleet", "Freight"):
            st.info("Market hire offers and freight quotes are not in the data pack. The assumed values shown are ours, derived from the pack's FFA references; see Documents › Market rate assumptions."
                    + (" No booking or completion statuses are supplied." if view == "Freight" else ""))
        for name in table_names:
            st.subheader(name.replace("_", " ").title())
            frame = pd.DataFrame(tables[name])
            if name == "market_cargoes":
                quotes = {q["Cargo"]: q["Assumed freight (USD/t)"] for q in quote_table()}
                sources = {q["Cargo"]: "override" if q["Source"] == "Override" else "assumed" for q in quote_table()}
                frame["contract_freight_rate_usd_per_tonne"] = frame["cargo_id"].map(lambda c: f"{quotes[c]} ({sources[c]})")
            if name == "market_vessels":
                offers = {o["Vessel"]: o["Assumed hire (USD/day)"] for o in offer_table()}
                frame.insert(1, "assumed_hire_usd_per_day", frame["vessel_id"].map(offers))
                frame.insert(2, "hire_source", frame["vessel_id"].map({o["Vessel"]: o["Source"] for o in offer_table()}))
            st.html('<div class="table-wrap" style="max-height:550px;overflow:auto">'+frame.to_html(index=False, escape=True, classes="ocean-table", border=0)+'</div>')

    elif page == "Reports":
        page_heading("Export calculated results", "Includes feasibility flags and pricing period")
        comparison_table(case)
        st.download_button("Download voyage comparison CSV", result_frame(case).to_csv(index=False).encode("utf-8"), file_name=f'{st.session_state.selected_cargo}_{case["row"]["bunker_price_period"]}_comparison.csv', mime="text/csv")
        st.download_button("Download inputs CSV", inputs_csv(), file_name="kingfish_inputs.csv", mime="text/csv")
        st.download_button("Download methodology", "\n".join(f'{k}: {v}' for k,v in case['comparison']['conventions'].items()), file_name="voyage_methodology.txt")

    elif page == "Documents" and st.session_state.get("docs_view") == "patch_notes":
        page_heading("Patch notes", "Every pushed change, newest first")
        patch_notes.page()

    elif page == "Documents":
        page_heading("Documentation", "Methodology and references")
        st.button("Patch notes", icon=":material/history:", key="open_patch_notes", on_click=patch_notes.open_patch_notes)
        doc = st.selectbox("Document", ["Modelling assumptions", "Market rate assumptions", "Metric coverage", "Architecture", "Source dictionary", "Image and map credits"])
        paths = {"Modelling assumptions":"docs/assumptions.md", "Market rate assumptions":"docs/market_rates.md", "Metric coverage":"docs/metric_coverage.md", "Architecture":"docs/architecture.md", "Source dictionary":"data/raw/DATA_DICTIONARY.md", "Image and map credits":"docs/asset_credits.md"}
        st.markdown((Path(__file__).resolve().parent / paths[doc]).read_text(encoding="utf-8"))
        if doc == "Market rate assumptions":
            st.subheader("Market vessel hire offers")
            st.html('<div class="table-wrap">' + pd.DataFrame(offer_table()).to_html(index=False, escape=True, classes="ocean-table", border=0) + '</div>')
            st.subheader("Market cargo freight quotes")
            st.html('<div class="table-wrap">' + pd.DataFrame(quote_table()).to_html(index=False, escape=True, classes="ocean-table", border=0) + '</div>')
            st.caption("Calculated from the data pack with the parameters in config/market_rates.toml. Rows marked Override use a value entered in Settings.")
        if doc == 'Modelling assumptions':
            st.write('Active engine policy')
            st.json(conventions(load_policy()))

    elif page == "Settings":
        page_heading("Settings and assumptions")
        # Every toggle in this container shares the themed segmented-control styling (dashboard.css).
        with st.container(key="settings_controls"):
            st.segmented_control("Laycan slack unit", ["Days", "Hours"], key="laycan_unit", required=True)
            st.html('<p class="settings-label">Overview Avg TCE&nbsp;' + help_icon(
                "Simple mean = Σ voyage TCE ÷ number of voyages; each voyage counts equally\n"
                "Days-weighted = Σ cashflow before hire ÷ Σ voyage days; longer voyages count for more") + "</p>")
            st.segmented_control("Overview Avg TCE", tce_display.BASES, key="tce_average", required=True,
                                 label_visibility="collapsed")
        st.write("Use the moon button at the bottom of the sidebar to switch themes. Your selection persists for this browser session. Profile settings and local-session logout are in the name dropdown.")
        try:
            _, model = load_settings()
            st.success("OpenRouter key configured on the server.")
            st.code(model)
        except ValueError as exc:
            st.error(str(exc))
        rate_overrides_panel()
        st.json(conventions(load_policy()))
        st.caption("The API key is excluded from Git and is not exposed by this screen. Market hire and freight are stated assumptions; see Documents.")

if on_overview and not missing_month:
    overview.shippy_drawer(drawer, plan, focus, render_chat, start_new_chat)

# Register the tour after the page has emitted its controls and chart panels.
tour(page, replay=st.session_state.pop("tour_replay", False))
