"""First-visit product tours: a short, page-specific walkthrough the first time each page opens.

Each step points at an element by CSS selector and is skipped when that
element is not on screen (for example the Voyages search card once a cargo is open). Whether a
page's tour has been seen is kept in the browser's localStorage against an ID made when the server
starts, so a browser refresh keeps tours dismissed but restarting the app shows them all again.
"Replay page tour" clears all saved tour visits and opens the current page's tour if it has one.
Copy stays under 140 characters and says what the user gains, not which button to press.
"""
import json
import uuid

import streamlit as st

MAX_COPY = 140

# (selector, title, body). Selectors are Streamlit keys (.st-key-…) or stable classes from this app.
TOURS = {
    "Overview": [
        (".overview-title h1", "Your recommended plan",
         "See how many commitments the fleet can cover and which plan earns the most at that coverage."),
        (".kpi-grid", "Plan health at a glance",
         "Contribution, TCE against the market and the tightest laycan in one row, so you see risk early"),
        (".st-key-plan_panel", "Every voyage, and why",
         "Each voyage with its earnings and risks. Alternatives shows what each choice is worth against the next best."),
        (".st-key-map_panel", "Routes on the map",
         "Spot long ballast legs before you commit a ship. Select a voyage to see its route, or show the whole plan."),
        (".st-key-timeline_panel_home", "Fleet timeline",
         "Read each ship’s row from ballast to discharge. The laycan window shows how much room it has to arrive for loading."),
        (".st-key-availability_panel", "Next availability",
         "See when and where each managed ship becomes free and when each chartered ship is due for redelivery."),
        (".ask-shippy", "Ask Shippy",
         "Ask why a ship got a cargo or what a fuel spike would do. Answers come from the same engine as the plan."),
    ],
    "Voyages": [
        (".st-key-selected_cargo", "Start with a cargo",
         "Pick one and every ship that could carry it is priced and ranked. Nothing else is required."),
        (".st-key-ranking_objective", "Decide what best means",
         "Rank by profit after hire, daily earnings before hire, or profit that holds up when costs rise"),
        (".st-key-selected_lift", "Cargo size, suggested",
         "We fill in the most profitable lift for each ship. Type tonnes to test one size across the fleet."),
        (".st-key-voyage_search", "Search without IDs",
         "Find a cargo by port, country or commodity, typos included, when you don't have its ID to hand"),
        (".st-key-voyage_guide .vguide, .st-key-voyage_help button", "Quick reference",
         "What every control on this page does, in one place, whenever you need a reminder"),
    ],
    "AI Assistant": [
        ('[data-testid="stChatInput"]', "Ask in plain words",
         "Ask about any ship, cargo or price month. Answers are calculated by the voyage engine, not guessed."),
        (".st-key-voyage_selectors", "Set the context",
         "Choose a vessel, cargo and lift so answers focus on the voyage you are weighing"),
        (".st-key-new_conversation", "Start fresh any time",
         "Open a clean conversation for a new question. Your plan and selections stay as they are."),
    ],
    "Analytics": [
        (".st-key-selection .st-key-selected_vessel", "Choose a vessel",
         "Pick a ship to focus its pairing with the cargo in the next selector."),
        (".st-key-selection .st-key-selected_cargo", "Choose a cargo",
         "Choose the cargo for the vessel ranking and downloadable report."),
        (".st-key-selection .st-key-selected_lift", "Set the lift",
         "Enter tonnes to compare ships at the same lift. Lift basis offers other ways to size each pairing."),
        (".st-key-selection .st-key-price_calendar", "Price the bunkers",
         "Choose a bunker-price month, or use each cargo’s laycan month."),
        (".st-key-an_filters", "Compare what you can use",
         "Choose a ranking objective and lift basis. Select multiple vessels and cargoes, or show only feasible pairings."),
        (".st-key-an_ranking summary", "Rank one cargo",
         "Open the ranking to compare ships for the cargo in the top bar."),
        (".st-key-page_content .kpi-grid", "Fleet KPIs",
         "See how many pairings pass, which earns the most on your objective, and which has the tightest arrival window."),
        (".st-key-an_heat", "Every pairing at once",
         "Compare vessels by row and cargoes by column. Hover a cross to see why a pairing failed."),
        (".st-key-an_tce", "TCE against laycan slack",
         "Higher bubbles earn more per day. Farther right means more time before laycan closes. Select a bubble to focus that pairing."),
        (".st-key-an_costs", "Where the freight revenue goes",
         "Read each bar as shares of freight revenue. Compare hire, bunkers, ports and commission to see what is left as contribution."),
        (".st-key-an_time", "Voyage time by stage",
         "Compare the days spent sailing, waiting and handling cargo. The longest segment shows where the voyage spends the most time."),
        (".st-key-an_months", "Bunker-month sensitivity",
         "Follow a vessel across price months at the same lift. Crossing lines show where the preferred vessel changes."),
        (".st-key-an_lift", "Lift sensitivity",
         "Follow the focused cargo through its contract range. Dotted sections mark lifts that fail a check."),
        (".st-key-an_waterfall", "Revenue to contribution",
         "Follow the focused voyage from freight revenue through each deduction to its contribution after hire."),
        (".st-key-an_report [data-testid='stDownloadButton'] button", "Share the analysis",
         "Choose a cargo in the top bar to download its ranking and voyage report."),
    ],
}

_ENGINE = """
(() => {
  if (window.kfTour?.replay) return;
  window.kfTour?.close();
  const KEY = page => 'kingfish.tour.' + page;
  const seen = (page, boot) => { try { return localStorage.getItem(KEY(page)) === boot; } catch (e) { return false; } };
  const remember = (page, boot) => { try { localStorage.setItem(KEY(page), boot); } catch (e) {} };
  const visible = el => { if (!el) return false; const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const target = step => [...document.querySelectorAll(step.selector)].find(el => visible(el) && !el.closest('[data-stale="true"]'));
  const viewport = el => {
    const box = el.closest('.st-key-page_content, .st-key-home')?.getBoundingClientRect();
    return {top: Math.max(0, box?.top ?? 0), bottom: Math.min(innerHeight, box?.bottom ?? innerHeight)};
  };
  let state = null;

  const close = () => {
    if (!state) return;
    cancelAnimationFrame(state.frame); clearTimeout(state.wait);
    const {ring, tip} = state;
    // close() and hidden start the CSS exit transitions; the nodes go once they have played.
    if (tip.open) tip.close();
    ring.hidden = true;
    setTimeout(() => { ring.remove(); tip.remove(); }, 200);
    document.removeEventListener('keydown', state.keys, true);
    state = null;
  };

  const place = () => {
    if (!state) return;
    const el = target(state.steps[state.index]);
    if (!el) { next(); return; }
    const box = el.getBoundingClientRect(), clip = viewport(el), pad = 6, gap = 12, margin = 12;
    const r = {left: box.left, right: box.right, width: box.width,
               top: Math.max(clip.top, box.top), bottom: Math.min(clip.bottom, box.bottom)};
    Object.assign(state.ring.style, {left: (r.left - pad) + 'px', top: (r.top - pad) + 'px',
                                     width: (r.width + 2 * pad) + 'px', height: (Math.max(0, r.bottom - r.top) + 2 * pad) + 'px'});
    const tip = state.tip, w = tip.offsetWidth, h = tip.offsetHeight, W = innerWidth, H = innerHeight;
    // Below the element if it fits, else above, else beside it, else pinned inside the viewport.
    let top, left = Math.min(Math.max(r.left, margin), W - w - margin), side = 'below';
    if (r.bottom + pad + gap + h <= H - margin) top = r.bottom + pad + gap;
    else if (r.top - pad - gap - h >= margin) { top = r.top - pad - gap - h; side = 'above'; }
    else if (r.right + pad + gap + w <= W - margin) { left = r.right + pad + gap; top = Math.min(Math.max(r.top, margin), H - h - margin); side = 'right'; }
    else if (r.left - pad - gap - w >= margin) { left = r.left - pad - gap - w; top = Math.min(Math.max(r.top, margin), H - h - margin); side = 'left'; }
    else { top = H - h - margin; side = 'inside'; }
    tip.style.left = left + 'px'; tip.style.top = top + 'px'; tip.dataset.side = side;
    state.frame = requestAnimationFrame(place);
  };

  const show = index => {
    const steps = state.steps;
    while (index < steps.length && !target(steps[index])) index++;
    if (index >= steps.length) { close(); return; }
    state.index = index;
    // Count against the steps found when the tour opened, plus any that appeared since, in tour order.
    const step = steps[index], shown = steps.filter(s => state.found.has(s) || target(s)), position = shown.indexOf(step) + 1;
    const el = target(step);
    if (el.closest('.st-key-selection')) document.querySelector('.st-key-page_content')?.scrollTo({top: 0, behavior: 'instant'});
    const r = el.getBoundingClientRect(), clip = viewport(el);
    if (r.top < clip.top || r.bottom > clip.bottom) {
      el.scrollIntoView({block: r.height > clip.bottom - clip.top ? 'start' : 'center', inline: 'nearest', behavior: 'instant'});
    }
    const tip = state.tip;
    tip.querySelector('.kf-tour-count').textContent = position + ' of ' + shown.length;
    tip.querySelector('h4').textContent = step.title;
    tip.querySelector('p').textContent = step.body;
    const last = position === shown.length;
    tip.querySelector('[data-next]').textContent = last ? 'Done' : 'Next';
    tip.querySelector('[data-skip]').hidden = last;
    if (!tip.open) tip.show();  // non-modal, so the page behind stays usable
    state.ring.hidden = false;
    cancelAnimationFrame(state.frame); place();
    tip.querySelector('[data-next]').focus({preventScroll: true});
  };
  const next = () => state && show(state.index + 1);

  const start = (page, steps, boot, force = false) => {
    if (state && state.page === page && !force) return;
    close();
    if (!steps.length || (!force && seen(page, boot))) return;
    const ring = document.createElement('div'); ring.className = 'kf-tour-ring'; ring.hidden = true;
    const tip = document.createElement('dialog'); tip.className = 'kf-tour';
    tip.setAttribute('aria-live', 'polite'); tip.setAttribute('aria-label', page + ' tour');
    // Built with DOM calls: markup inside this script's strings would be stripped by the HTML sanitiser.
    const make = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text) n.textContent = text; return n; };
    const actions = make('div', 'kf-tour-actions'), skip = make('button', 'kf-tour-skip', 'Skip tour'), go = make('button', 'kf-tour-next', 'Next');
    skip.type = go.type = 'button'; skip.dataset.skip = ''; go.dataset.next = '';
    actions.append(skip, go);
    tip.append(make('span', 'kf-tour-count'), make('h4'), make('p'), actions);
    tip.addEventListener('click', event => {
      if (event.target.closest('[data-next]')) next();
      else if (event.target.closest('[data-skip]')) close();
    });
    const keys = event => { if (event.key === 'Escape' && state) { event.stopPropagation(); close(); } };
    document.addEventListener('keydown', keys, true);
    document.body.append(ring, tip);
    state = {page, steps, ring, tip, keys, index: 0, frame: 0, wait: 0, found: new Set()};
    // The first step opens on page load, once every target has rendered or the page has settled
    // (1.2 s after the first target appears). The tour counts as seen from then on.
    const began = performance.now();
    let first = 0;
    const ready = () => {
      if (!state || state.page !== page) return;
      const present = steps.filter(target), now = performance.now();
      if (present.length && !first) first = now;
      if (present.length === steps.length || (first && now - first > 1200)) {
        present.forEach(s => state.found.add(s)); remember(page, boot); show(0); return;
      }
      if (now - began < 8000) state.wait = setTimeout(ready, 150); else close();
    };
    ready();
  };
  const replay = (page, steps, boot, pages) => {
    try { pages.forEach(resetPage => localStorage.removeItem(KEY(resetPage))); } catch (e) {}
    start(page, steps, boot, true);
  };
  window.kfTour = {start, close, replay};
})();
"""


@st.cache_resource
def _server_boot():
    """An ID for this server run: tours seen before the app restarted show again afterwards."""
    return uuid.uuid4().hex


def tour(page, replay=False):
    """Start this page's tour on first visit. Replay first resets all page tours."""
    steps = [{"selector": s, "title": t, "body": b} for s, t, b in TOURS.get(page, [])]
    args = [page, steps, _server_boot()]
    if replay:
        args.append(list(TOURS))
    method = "replay" if replay else "start"
    st.html(f"<script>{_ENGINE}window.kfTour.{method}({', '.join(map(json.dumps, args))});</script>",
            unsafe_allow_javascript=True)
