// Overview selection: a fleet timeline row selects its voyage like a plan row does (a second click
// clears it), and Up / Down move the selection to the previous / next planned voyage.
// Mounted with the fleet timeline, so the listeners exist only while the Overview is shown.
let pending = null;  // the vessel a key press asked for, until the rerun shows it as picked
let previous = null;  // listeners from the last render, replaced so a rerun never doubles them

export default function render({ data, parentElement, setTriggerValue }) {
  parentElement.closest('[data-testid="stElementContainer"]')?.classList.add("overview-keys-mount");
  previous?.abort();
  const controller = new AbortController();
  previous = controller;
  const on = (target, event, handler) => target.addEventListener(event, handler, { signal: controller.signal });
  const rows = data.rows || [];
  const byVessel = new Map(rows.map(row => [row.vessel_id, row]));

  if (pending && pending.vessel === data.picked) {
    const { returnFocus } = pending;
    pending = null;
    showPicked(returnFocus);
  } else if (pending && performance.now() - pending.at > 4000) {
    pending = null;
  }

  function showPicked(returnFocus, tries = 0) {
    // The rows are separate Streamlit elements and may arrive a frame after this component.
    const row = document.querySelector(`.tl-row.picked[data-tl-vessel="${CSS.escape(data.picked || "")}"]`);
    if (!row) {
      if (tries < 30) requestAnimationFrame(() => showPicked(returnFocus, tries + 1));
      return;
    }
    row.scrollIntoView({ block: "nearest" });
    const planRow = document.querySelector(`.plan-row.picked[data-plan-vessel="${CSS.escape(data.picked)}"]`);
    planRow?.scrollIntoView({ block: "nearest" });
    if (returnFocus === "timeline") row.focus({ preventScroll: true });
    else if (returnFocus === "plan") {
      document.querySelector(`.st-key-plan_pick_${CSS.escape(data.picked)} button`)?.focus({ preventScroll: true });
    }
  }

  function pick(vessel, mode, returnFocus) {
    const row = byVessel.get(vessel);
    if (!row) return;
    if (mode === "select") pending = { vessel, returnFocus, at: performance.now() };
    setTriggerValue("pick", { vessel_id: row.vessel_id, cargo_id: row.cargo_id, mode });
  }

  on(document, "click", event => {
    const row = event.target.closest?.(".tl-row[data-tl-vessel]");
    if (!row || String(getSelection())) return;
    pick(row.dataset.tlVessel, "toggle");
  });

  const blocked = () => {
    const active = document.activeElement;
    if (active && (active.isContentEditable || active.closest("input, textarea, select, [contenteditable]:not([contenteditable='false'])")))
      return true;
    if (active?.closest('[role="radiogroup"], [role="listbox"], [role="menu"], [role="slider"], [role="tablist"], [role="combobox"]'))
      return true;
    if (document.querySelector('dialog[open], [data-testid="stDialog"], [role="dialog"][aria-modal="true"]')) return true;
    if (document.body.classList.contains("shippy-open")) return true;
    // Any open popover except the shared tooltip: the plan row menu, the drawer, a picker.
    return [...document.querySelectorAll("[popover]")].some(node => !node.classList.contains("kf-tip") && node.matches(":popover-open"));
  };

  on(document, "keydown", event => {
    const active = document.activeElement;
    if ((event.key === "Enter" || event.key === " ") && active?.matches?.(".tl-row[data-tl-vessel]")) {
      event.preventDefault();
      pick(active.dataset.tlVessel, "toggle");
      return;
    }
    if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
    if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    if (!rows.length || blocked()) return;
    event.preventDefault();
    const from = pending ? pending.vessel : data.picked;
    const index = rows.findIndex(row => row.vessel_id === from);
    const step = event.key === "ArrowDown" ? 1 : -1;
    const next = index < 0 ? (step > 0 ? 0 : rows.length - 1) : index + step;
    if (next < 0 || next >= rows.length || rows[next].vessel_id === from) return;
    const returnFocus = active?.matches?.(".tl-row") ? "timeline"
      : active?.closest?.('[class*="st-key-plan_pick_"]') ? "plan" : null;
    pick(rows[next].vessel_id, "select", returnFocus);
  });

  return () => controller.abort();
}
