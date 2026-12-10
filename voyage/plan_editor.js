// A rerun can render again without first calling the returned cleanup; the previous render's
// listeners would then act on a menu that is no longer in the page.
let previousCleanup = null;

export default function render({ data, parentElement, setTriggerValue }) {
  previousCleanup?.();
  previousCleanup = null;
  const view = document.createElement("div");
  view.className = "plan-editor-ui";
  view.innerHTML = `
    <div class="plan-action-menu" popover="auto" role="group" aria-label="Plan row actions">
      <button type="button" data-replace>Replace…</button>
      <button type="button" data-note>Record reason…</button>
      <div class="plan-impose">
        <button type="button" data-impose aria-expanded="false">Impose <span aria-hidden="true">›</span></button>
        <div class="plan-impose-menu" hidden></div>
      </div>
      <div class="plan-extra-actions"></div>
    </div>
    <dialog class="plan-edit-dialog" aria-labelledby="plan-editor-title">
      <header><h2 id="plan-editor-title">Replace vessel</h2>
        <button type="button" data-close aria-label="Close assignment editor">×</button>
      </header>
      <p>Select a cargo, then the vessel to carry it, or drag a vessel onto a cargo. Vessels that can take the cargo come first.</p>
      <div class="plan-diagram-head"><strong>Cargo</strong><strong>Vessels</strong></div>
      <div class="plan-diagram-scroll">
        <div class="plan-diagram">
          <canvas aria-hidden="true"></canvas>
          <div class="plan-diagram-cargoes" aria-label="Cargo"></div>
          <div class="plan-diagram-vessels" aria-label="Vessels"></div>
        </div>
      </div>
      <footer>
        <p class="plan-edit-preview" role="status"></p>
        <div class="plan-edit-footer-actions">
          <button type="button" data-more-rules aria-expanded="false">Vessel actions…</button>
          <button type="button" data-apply disabled>Apply change</button>
        </div>
      </footer>
    </dialog>
    <dialog class="plan-edit-dialog plan-note-dialog" aria-labelledby="plan-note-title">
      <header><h2 id="plan-note-title">Record reason</h2>
        <button type="button" data-close aria-label="Close reason editor">×</button>
      </header>
      <p class="plan-note-context"></p>
      <label for="plan-note-text">Why this vessel differs from the recommendation</label>
      <textarea id="plan-note-text" rows="4" maxlength="2000"
        placeholder="For example: better position after discharge, or a customer commitment"></textarea>
      <footer>
        <p>Saving an empty reason clears it.</p>
        <div class="plan-edit-footer-actions">
          <button type="button" data-note-cancel>Cancel</button>
          <button type="button" data-note-save>Save</button>
        </div>
      </footer>
    </dialog>`;
  const find = selector => view.querySelector(selector);
  const menu = find(".plan-action-menu");
  const impose = find(".plan-impose");
  const imposeButton = find("[data-impose]");
  const submenu = find(".plan-impose-menu");
  const extras = find(".plan-extra-actions");
  const dialog = find("dialog");
  const noteDialog = find(".plan-note-dialog");
  const noteItem = find("[data-note]");
  const noteText = find("#plan-note-text");
  const NOTE_UNAVAILABLE = "Available after this vessel's assignment is changed from the recommendation";
  let noteVessel;
  const vesselList = find(".plan-diagram-vessels");
  const cargoList = find(".plan-diagram-cargoes");
  const diagram = find(".plan-diagram");
  const canvas = find("canvas");
  const message = find(".plan-edit-preview");
  const apply = find("[data-apply]");
  const vesselById = new Map(data.vessels.map(vessel => [vessel.id, vessel]));
  const cargoById = new Map(data.vessels.filter(vessel => vessel.cargo).map(vessel => [vessel.cargo, vessel]));
  const vesselNodes = new Map();
  const cargoNodes = new Map();
  let selected;        // the vessel the dialog acts on: the row it opened from, then the vessel picked
  let selectedCargo;   // the cargo whose vessel is being replaced
  let openedFor;       // the vessel whose row opened the dialog; it heads the vessel list
  let pending;
  let menuVessel;
  let opener;
  let menuTrigger;
  let dragged;
  const controller = new AbortController();
  const listen = (target, event, handler) => target.addEventListener(event, handler, { signal: controller.signal });

  function makeButton(label, callback, parent) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = label;
    button.addEventListener("click", callback);
    parent.append(button);
    return button;
  }

  function submit(action) {
    if (menu.matches(":popover-open")) menu.hidePopover();
    if (dialog.open) dialog.close();
    if (noteDialog.open) noteDialog.close();
    setTriggerValue("action", action);
  }

  function showImpose(open) {
    submenu.hidden = !open;
    imposeButton.setAttribute("aria-expanded", String(open));
    if (!open) return;
    if (matchMedia("(max-width: 410px)").matches) {
      const bounds = menu.getBoundingClientRect();
      if (bounds.bottom > innerHeight - 8) menu.style.top = Math.max(8, innerHeight - menu.offsetHeight - 8) + "px";
      return;
    }
    submenu.classList.toggle("plan-impose-left", menu.getBoundingClientRect().right + submenu.offsetWidth > innerWidth - 8);
    submenu.style.marginTop = "";
    const bounds = submenu.getBoundingClientRect();
    if (bounds.bottom > innerHeight - 8) submenu.style.marginTop = Math.min(0, innerHeight - 8 - bounds.bottom) + "px";
  }

  function visibleMenuButtons() {
    return [...menu.querySelectorAll("button")].filter(button => !button.disabled && !button.closest("[hidden]"));
  }

  function openMenu(vesselId, x, y, trigger, fromDialog = false) {
    menuVessel = vesselById.get(vesselId);
    if (!menuVessel) return;
    if (menu.matches(":popover-open")) menu.hidePopover();
    menuTrigger?.setAttribute("aria-expanded", "false");
    menuTrigger = trigger;
    menuTrigger?.setAttribute("aria-expanded", "true");
    find("[data-replace]").hidden = fromDialog;
    // A reason is recorded only for an assignment that differs from the recommendation. The item
    // stays visible and focusable, announced as unavailable, with the condition in its tooltip.
    noteItem.hidden = fromDialog;
    const noteAllowed = Boolean(menuVessel.changed);
    noteItem.setAttribute("aria-disabled", String(!noteAllowed));
    if (noteAllowed) {
      noteItem.removeAttribute("data-tip");
      noteItem.removeAttribute("aria-description");
    } else {
      noteItem.dataset.tip = NOTE_UNAVAILABLE;
      noteItem.setAttribute("aria-description", NOTE_UNAVAILABLE);
    }
    (fromDialog ? dialog : view).append(menu);
    showImpose(false);
    submenu.replaceChildren();
    for (const [rule, label] of Object.entries(data.rules)) {
      const button = makeButton(label, () => submit({ action: "rule", vessel_id: vesselId, rule }), submenu);
      button.setAttribute("aria-current", String(menuVessel.rule === rule));
    }
    const label = document.createElement("strong");
    label.textContent = "All charters";
    submenu.append(label);
    for (const rule of ["any", "committed"]) {
      const button = makeButton(data.rules[rule], () => submit({ action: "charter_rule", vessel_id: vesselId, rule }), submenu);
      button.setAttribute("aria-current", String(data.charterRule === rule));
    }
    extras.replaceChildren();
    if (menuVessel.pinned) makeButton("Clear assignment pin", () => submit({ action: "unpin", vessel_id: vesselId }), extras);
    if (data.charterRule !== "any" || data.vessels.some(vessel => vessel.pinned || vessel.rule !== "any")) {
      makeButton("Reset plan edits", () => submit({ action: "reset" }), extras);
    }
    menu.showPopover();
    menu.style.left = Math.max(8, Math.min(x, innerWidth - menu.offsetWidth - 8)) + "px";
    menu.style.top = Math.max(8, Math.min(y, innerHeight - menu.offsetHeight - 8)) + "px";
    visibleMenuButtons()[0]?.focus();
  }

  function drawConnections() {
    if (!dialog.open) return;
    const bounds = diagram.getBoundingClientRect();
    const ratio = devicePixelRatio || 1;
    canvas.width = bounds.width * ratio;
    canvas.height = bounds.height * ratio;
    const context = canvas.getContext("2d");
    context.scale(ratio, ratio);
    const theme = getComputedStyle(diagram);
    const current = new Map(data.vessels.map(vessel => [vessel.id, vessel.cargo]));
    if (pending) for (const [vessel, cargo] of pending.changes) current.set(vessel, cargo);
    for (const [vessel, cargo] of current) {
      if (!cargo) continue;
      // Cargo on the left, vessels on the right: each line runs from a cargo to its vessel.
      const from = cargoNodes.get(cargo).getBoundingClientRect();
      const to = vesselNodes.get(vessel).getBoundingClientRect();
      const x1 = from.right - bounds.left, x2 = to.left - bounds.left;
      const y1 = from.top + from.height / 2 - bounds.top, y2 = to.top + to.height / 2 - bounds.top;
      const middle = (x1 + x2) / 2;
      const changed = pending?.changes.some(([id]) => id === vessel);
      const strong = changed || cargo === selectedCargo;
      context.beginPath();
      context.moveTo(x1, y1);
      context.bezierCurveTo(middle, y1, middle, y2, x2, y2);
      context.strokeStyle = theme.getPropertyValue(strong ? "--blue" : "--linestrong").trim();
      context.lineWidth = strong ? 2 : 1.4;
      context.stroke();
    }
  }

  // Vessel list for the selected cargo: the row the dialog opened from, then the cargo's current
  // vessel, then every vessel that can take the cargo, then those that cannot.
  function orderVessels() {
    const carrier = selectedCargo ? cargoById.get(selectedCargo)?.id : undefined;
    const head = [...new Set([openedFor, carrier].filter(Boolean))];
    const rest = data.vessels.map(vessel => vessel.id).filter(id => !head.includes(id));
    const blocked = id => Boolean(selectedCargo && moveProblem(id, selectedCargo));
    const order = [...head, ...rest.filter(id => !blocked(id)), ...rest.filter(blocked)];
    for (const id of order) vesselList.append(vesselNodes.get(id));
  }

  function selectCargo(cargoId) {
    selectedCargo = cargoId;
    pending = null;
    const carrier = cargoById.get(cargoId)?.id;
    message.textContent = carrier ? `Select the vessel to carry ${cargoId} instead of ${carrier}.`
      : `Select the vessel to carry ${cargoId}.`;
    orderVessels();
    syncDiagram();
  }

  function syncDiagram() {
    for (const [id, node] of cargoNodes) node.setAttribute("aria-pressed", String(id === selectedCargo));
    const carrier = selectedCargo ? cargoById.get(selectedCargo)?.id : undefined;
    // Blue: the vessel chosen for the cargo (its current vessel until another is picked).
    // Green: vessels that can take it. Grey: vessels that cannot.
    const chosen = pending ? selected : carrier;
    for (const [id, node] of vesselNodes) {
      node.setAttribute("aria-pressed", String(Boolean(selectedCargo) && id === chosen));
      const problem = selectedCargo && id !== carrier ? moveProblem(id, selectedCargo) : "";
      node.classList.toggle("plan-blocked-cargo", Boolean(problem));
      node.classList.toggle("plan-feasible", Boolean(selectedCargo) && !problem);
      if (problem) node.dataset.tip = problem;
      else delete node.dataset.tip;
    }
    apply.disabled = !pending;
    drawConnections();
  }

  function moveProblem(vesselId, cargoId) {
    const destination = vesselById.get(vesselId);
    const origin = cargoById.get(cargoId);
    const incoming = data.blocked[vesselId]?.[cargoId];
    if (incoming) return `${vesselId} cannot carry ${cargoId}. ${incoming}`;
    const outgoing = destination?.cargo && origin && data.blocked[origin.id]?.[destination.cargo];
    if (!outgoing) return "";
    // The swap fails, but the plan may still work with the rest re-planned around the move.
    const replan = replanFor(vesselId, cargoId);
    if (replan) return replan.feasible ? "" : replan.message;
    return `${origin.id} cannot carry ${destination.cargo}. ${outgoing}`;
  }

  function replanFor(vesselId, cargoId) {
    return data.replan?.[vesselId]?.[cargoId];
  }

  function stage(vesselId, cargoId) {
    const destination = vesselById.get(vesselId);
    const origin = cargoById.get(cargoId);
    if (!destination || !cargoNodes.has(cargoId)) return;
    if (selectedCargo !== cargoId) {
      selectedCargo = cargoId;
      orderVessels();
    }
    selected = vesselId;
    pending = null;
    if (origin?.id === vesselId) {
      message.textContent = `${cargoId} is already on ${vesselId}. Choose another vessel.`;
      syncDiagram();
      return;
    }
    const problem = moveProblem(vesselId, cargoId);
    if (problem) {
      message.textContent = problem;
      syncDiagram();
      return;
    }
    const replan = origin && destination.cargo && data.blocked[origin.id]?.[destination.cargo] && replanFor(vesselId, cargoId);
    if (replan) {
      pending = {
        cargo: cargoId, changes: replan.changes,
        action: { action: "replan", vessel_id: vesselId, other_vessel: origin.id, cargo_id: cargoId },
      };
      message.textContent = replan.message;
    } else if (origin) {
      pending = {
        cargo: cargoId, changes: [[vesselId, cargoId], [origin.id, destination.cargo]],
        action: { action: "swap", vessel_id: vesselId, other_vessel: origin.id },
      };
      message.textContent = `${vesselId} takes ${cargoId}. ` +
        (destination.cargo ? `${origin.id} takes ${destination.cargo}.` : `${origin.id} becomes idle.`);
    } else {
      pending = {
        cargo: cargoId, changes: [[vesselId, cargoId]], action: { action: "pin", vessel_id: vesselId, cargo_id: cargoId },
      };
      message.textContent = `${vesselId} takes ${cargoId}. ` +
        (destination.cargo ? `${destination.cargo} returns to the available cargo pool.` : "");
    }
    syncDiagram();
  }

  function openEditor(vesselId) {
    opener = menuTrigger;
    menu.hidePopover();
    dialog.showModal();
    openedFor = selected = vesselId;
    const cargo = vesselById.get(vesselId)?.cargo;
    if (cargo) {
      selectCargo(cargo);
    } else {
      selectedCargo = undefined;
      pending = null;
      message.textContent = `Select a cargo for ${vesselId}, then select ${vesselId}.`;
      orderVessels();
      syncDiagram();
    }
    vesselNodes.get(vesselId)?.focus({ preventScroll: true });
    vesselList.closest(".plan-diagram-scroll").scrollTop = 0;
    drawConnections();
  }

  function metadata(button, label) {
    if (!label) return;
    const small = document.createElement("small");
    small.textContent = label;
    button.append(small);
  }

  // Vessels are picked for a cargo: click a vessel for the selected cargo, or drag a vessel onto a cargo.
  for (const vessel of data.vessels) {
    const node = makeButton(vessel.id, () => {
      if (selectedCargo) {
        stage(vessel.id, selectedCargo);
      } else {
        selected = vessel.id;
        message.textContent = `Select a cargo for ${vessel.id} first.`;
      }
    }, vesselList);
    metadata(node, [vessel.owned ? "Owned" : "Market", vessel.cargo ? `On ${vessel.cargo}` : "Available",
      vessel.rule !== "any" ? data.rules[vessel.rule] : "", vessel.pinned ? "Pinned" : ""].filter(Boolean).join(", "));
    node.draggable = true;
    vesselNodes.set(vessel.id, node);
    listen(node, "dragstart", event => {
      dragged = vessel.id;
      event.dataTransfer.setData("text/plain", vessel.id);
      event.dataTransfer.effectAllowed = "move";
    });
    listen(node, "dragend", () => {
      dragged = null;
      for (const cargo of cargoNodes.values()) cargo.classList.remove("plan-drop-target");
    });
  }

  for (const [cargo, owner] of [...cargoById, ...data.unassigned.map(cargo => [cargo, null])]) {
    const node = makeButton(cargo, () => selectCargo(cargo), cargoList);
    metadata(node, owner ? `On ${owner.id}` : "Unassigned");
    cargoNodes.set(cargo, node);
    listen(node, "dragover", event => {
      if (!dragged) return;
      event.preventDefault();
      event.dataTransfer.dropEffect = "move";
      node.classList.add("plan-drop-target");
    });
    listen(node, "dragleave", () => node.classList.remove("plan-drop-target"));
    listen(node, "drop", event => {
      if (!dragged) return;
      event.preventDefault();
      node.classList.remove("plan-drop-target");
      stage(dragged, cargo);
    });
  }

  listen(impose, "pointerenter", event => { if (event.pointerType === "mouse") showImpose(true); });
  listen(impose, "pointerleave", event => {
    if (event.pointerType === "mouse" && !submenu.contains(document.activeElement)) showImpose(false);
  });
  listen(imposeButton, "click", event => {
    showImpose(event.detail > 0 || submenu.hidden);
    if (event.detail === 0 && !submenu.hidden) submenu.querySelector("button")?.focus();
  });
  listen(menu, "keydown", event => {
    if (event.key === "ArrowRight" && event.target === imposeButton) {
      event.preventDefault();
      showImpose(true);
      submenu.querySelector("button")?.focus();
    } else if (event.key === "ArrowLeft" && submenu.contains(event.target)) {
      event.preventDefault();
      imposeButton.focus();
      showImpose(false);
    } else if (event.key === "ArrowUp" || event.key === "ArrowDown") {
      event.preventDefault();
      const buttons = visibleMenuButtons();
      buttons[(buttons.indexOf(event.target) + (event.key === "ArrowUp" ? -1 : 1) + buttons.length) % buttons.length]?.focus();
    }
  });
  listen(menu, "toggle", () => {
    if (!menu.matches(":popover-open")) menuTrigger?.setAttribute("aria-expanded", "false");
  });
  function openNote(vessel) {
    opener = menuTrigger;
    noteVessel = vessel;
    menu.hidePopover();
    const now = vessel.cargo ? `${vessel.id} carries ${vessel.cargo}` : `${vessel.id} is idle`;
    const was = vessel.original ? `the recommendation gave it ${vessel.original}` : "the recommendation left it idle";
    find("#plan-note-title").textContent = `Record reason for ${vessel.id}`;
    find(".plan-note-context").textContent = `${now}; ${was}.`;
    noteText.value = vessel.note || "";
    noteDialog.showModal();
    noteText.focus();
    noteText.setSelectionRange(noteText.value.length, noteText.value.length);
  }

  function saveNote() {
    if (noteVessel) submit({ action: "note", vessel_id: noteVessel.id, text: noteText.value.trim() });
  }

  listen(find("[data-replace]"), "click", () => openEditor(menuVessel.id));
  listen(noteItem, "click", () => { if (noteItem.getAttribute("aria-disabled") !== "true") openNote(menuVessel); });
  listen(find("[data-note-save]"), "click", saveNote);
  listen(find("[data-note-cancel]"), "click", () => noteDialog.close());
  listen(noteDialog.querySelector("[data-close]"), "click", () => noteDialog.close());
  listen(noteText, "keydown", event => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      saveNote();
    }
  });
  listen(noteDialog, "close", () => {
    noteVessel = null;
    opener?.focus({ preventScroll: true });
  });
  listen(dialog.querySelector("[data-close]"), "click", () => dialog.close());
  listen(apply, "click", () => { if (pending) submit(pending.action); });
  listen(find("[data-more-rules]"), "click", event => {
    const { left, bottom } = event.currentTarget.getBoundingClientRect();
    openMenu(selected, left, bottom + 4, event.currentTarget, true);
  });
  listen(dialog, "close", () => {
    if (menu.matches(":popover-open")) menu.hidePopover();
    view.prepend(menu);
    opener?.focus({ preventScroll: true });
  });

  const panel = parentElement.closest(".st-key-plan_panel");
  if (!panel) return;
  parentElement.replaceChildren(view);
  function actionsFrom(target) {
    const wrapper = target.closest('[class*="st-key-plan_row_"]');
    return target.closest(".plan-row")?.querySelector("[data-plan-actions]") ??
      wrapper?.querySelector("[data-plan-actions]");
  }
  function anchoredMenu(trigger) {
    const { left, bottom } = trigger.getBoundingClientRect();
    openMenu(trigger.dataset.planActions, left, bottom + 3, trigger);
  }
  listen(panel, "click", event => {
    const trigger = event.target.closest("[data-plan-actions]");
    if (trigger) anchoredMenu(trigger);
    // A switch orb's chip applies its suggestion: the challenger takes the cargo and the rest re-plans.
    const switcher = event.target.closest("[data-plan-switch]");
    if (switcher && !switcher.disabled) {
      switcher.disabled = true;
      switcher.setAttribute("aria-busy", "true");
      submit({
        action: "switch", vessel_id: switcher.dataset.planSwitchFrom,
        other_vessel: switcher.dataset.planSwitch, cargo_id: switcher.dataset.planSwitchCargo,
      });
    }
  });
  // Safari (and WebKit generally) sends contextmenu on the press, then light-dismisses the popover
  // when the button is released, so the menu only stayed up while the button was held. Chrome on
  // Windows sends it after the release. While the opening press is still down, the menu waits for
  // its release and opens on the next task, after the browser has handled that release.
  let pressed = false;
  const watch = { capture: true, signal: controller.signal };
  document.addEventListener("pointerdown", event => {
    pressed = event.button === 2 || (event.button === 0 && event.ctrlKey);
  }, watch);
  document.addEventListener("pointerup", () => { pressed = false; }, watch);
  document.addEventListener("pointercancel", () => { pressed = false; }, watch);
  let pendingOpen = null;
  listen(panel, "contextmenu", event => {
    const trigger = actionsFrom(event.target);
    if (!trigger) return;
    event.preventDefault();
    const open = () => openMenu(trigger.dataset.planActions, event.clientX, event.clientY, trigger);
    pendingOpen?.abort();
    if (!pressed) {
      open();
      return;
    }
    const waiting = pendingOpen = new AbortController();
    const release = () => {
      waiting.abort();
      if (pendingOpen === waiting) pendingOpen = null;
      setTimeout(() => { if (!controller.signal.aborted) open(); });
    };
    for (const type of ["pointerup", "mouseup"]) {
      document.addEventListener(type, release, { capture: true, once: true, signal: waiting.signal });
    }
    // A release the page never sees (the pointer left the window) still opens the menu.
    setTimeout(() => { if (!waiting.signal.aborted) release(); }, 1500);
  });
  listen(panel, "keydown", event => {
    if (event.key !== "ContextMenu" && !(event.shiftKey && event.key === "F10")) return;
    const trigger = actionsFrom(event.target);
    if (!trigger) return;
    event.preventDefault();
    anchoredMenu(trigger);
  });

  const enableActions = () => {
    for (const trigger of panel.querySelectorAll("[data-plan-actions]:disabled")) trigger.disabled = false;
  };
  enableActions();
  const rowsObserver = new MutationObserver(enableActions);
  rowsObserver.observe(panel, { childList: true, subtree: true });
  const diagramObserver = new ResizeObserver(drawConnections);
  diagramObserver.observe(diagram);
  const cleanup = () => {
    controller.abort();
    rowsObserver.disconnect();
    diagramObserver.disconnect();
    view.remove();
    if (previousCleanup === cleanup) previousCleanup = null;
  };
  previousCleanup = cleanup;
  return cleanup;
}
