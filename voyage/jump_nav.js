export default function render({data, parentElement}) {
    const scope = parentElement.closest(".st-key-shippy, .st-key-assistant_full, .st-key-page_content");
    const scroller = scope?.matches(".st-key-page_content") ? scope : scope?.querySelector('[class*="st-key-chat_scroll_"]');
    if (!scroller) return;
    const host = scroller.parentElement;
    const mount = parentElement.closest('[data-testid="stElementContainer"]');
    const controller = new AbortController();
    const on = (el, event, handler, options = {}) =>
        el.addEventListener(event, handler, {...options, signal: controller.signal});
    mount?.classList.add("kf-jump-mount");
    host.classList.add("kf-jump-host");
    scroller.classList.add("kf-jump-scroll");
    const nav = document.createElement("nav");
    nav.className = "kf-jump-nav";
    if (scroller === scope) nav.classList.add("kf-voyage-rail");
    nav.setAttribute("aria-label", data.label);
    const list = document.createElement("div");
    list.className = "kf-jump-list";
    nav.append(list);
    host.append(nav);

    let expanded = false, frame = 0, requested = null;
    function expand(open) {
        expanded = open;
        nav.classList.toggle("kf-jump-open", open);
    }
    let press = null, dragged = false;
    on(nav, "pointerenter", e => { if (e.pointerType === "mouse") expand(true); });
    on(nav, "pointerleave", e => { if (!press && e.pointerType === "mouse" && !nav.contains(document.activeElement)) expand(false); });
    on(nav, "focusout", e => { if (!nav.contains(e.relatedTarget)) expand(false); });
    on(document, "pointerdown", e => { if (!nav.contains(e.target)) expand(false); });
    on(nav, "keydown", e => {
        if (e.key === "Escape") {
            e.preventDefault();
            e.stopPropagation();
            expand(false);
        }
    });
    on(nav, "pointerdown", e => {
        if (!e.isPrimary || e.button !== 0) return;
        dragged = false;
        press = {id: e.pointerId, y: e.clientY, top: scroller.scrollTop,
            travel: Math.max(1, list.clientHeight), range: scroller.scrollHeight - scroller.clientHeight};
    });
    on(document, "pointermove", e => {
        if (press?.id !== e.pointerId) return;
        const delta = e.clientY - press.y;
        if (!dragged) {
            if (Math.abs(delta) < 5) return;
            dragged = true;
            nav.setPointerCapture(e.pointerId);
            nav.classList.add("kf-jump-dragging");
            requested = null;
            scroller.dispatchEvent(new Event("kf-jump"));
        }
        scroller.scrollTo({top: press.top + delta * press.range / press.travel, behavior: "instant"});
    });
    function endPress(e) {
        if (press?.id !== e.pointerId) return;
        press = null;
        if (nav.hasPointerCapture(e.pointerId)) nav.releasePointerCapture(e.pointerId);
        nav.classList.remove("kf-jump-dragging");
        if (dragged && !nav.matches(":hover") && !nav.matches(":focus-within")) expand(false);
    }
    on(document, "pointerup", endPress);
    on(document, "pointercancel", endPress);
    on(nav, "lostpointercapture", e => { if (e.target === nav) endPress(e); });
    const items = data.entries.map(([id, title]) => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "kf-jump-item";
        button.setAttribute("aria-label", title);
        const label = document.createElement("span");
        label.textContent = title;
        button.append(label);
        list.append(button);
        const item = {button, id, target: null};
        on(button, "focus", () => expand(true));
        on(button, "click", e => {
            if (dragged && e.detail !== 0) return;
            const target = item.target;
            if (!target?.isConnected) return;
            const expander = target.matches('[data-testid="stExpander"]') ? target : target.querySelector(':scope > [data-testid="stExpander"]');
            const details = expander?.querySelector("details");
            if (details && !details.open) details.querySelector("summary")?.click();
            // Tell Shippy's follow-latest timer the reader has chosen an earlier turn.
            scroller.dispatchEvent(new Event("kf-jump"));
            requested = item;
            const top = target.getBoundingClientRect().top - scroller.getBoundingClientRect().top + scroller.scrollTop - 8;
            scroller.scrollTo({top, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth"});
            expand(false);
            schedule();
        });
        return item;
    });
    function resolveTargets() {
        for (const item of items) {
            const key = CSS.escape(item.id);
            const marker = scroller.querySelector(`[data-jump-id="${key}"]`);
            const block = scroller.querySelector(`.st-key-${key}`);
            item.target = marker?.closest('[data-testid="stElementContainer"]')?.nextElementSibling ||
                block?.closest('[data-testid="stExpander"]') || block;
            item.button.hidden = !item.target;
        }
        schedule();
    }
    function update() {
        frame = 0;
        const targets = items.filter(item => item.target?.isConnected);
        nav.hidden = targets.length < 2 || scroller.scrollHeight <= scroller.clientHeight + 2;
        if (nav.hidden) return;
        const guide = scroller.getBoundingClientRect().top + Math.min(64, scroller.clientHeight * .15);
        const active = requested || (scroller.scrollTop + scroller.clientHeight >= scroller.scrollHeight - 2 ?
            targets.at(-1) : targets.filter(item => item.target.getBoundingClientRect().top <= guide).at(-1) || targets[0]);
        for (const item of targets) {
            if (item === active) item.button.setAttribute("aria-current", "location");
            else item.button.removeAttribute("aria-current");
        }
        if ((!expanded || (press && dragged)) && active) {
            const buttonBox = active.button.getBoundingClientRect(), listBox = list.getBoundingClientRect();
            if (buttonBox.top < listBox.top) list.scrollTop += buttonBox.top - listBox.top;
            else if (buttonBox.bottom > listBox.bottom) list.scrollTop += buttonBox.bottom - listBox.bottom;
        }
    }
    function schedule() {
        if (!frame) frame = requestAnimationFrame(update);
    }
    on(scroller, "scroll", schedule, {passive: true});
    for (const event of ["pointerdown", "wheel", "touchstart", "keydown"]) {
        on(scroller, event, () => { requested = null; schedule(); }, {passive: true});
    }
    const changes = new MutationObserver(records => {
        if (records.some(record => [...record.addedNodes, ...record.removedNodes].some(node => node.nodeType === 1))) resolveTargets();
    });
    changes.observe(scroller, {childList: true, subtree: true});
    const layout = new ResizeObserver(schedule);
    layout.observe(scroller);
    resolveTargets();
    return () => {
        controller.abort();
        changes.disconnect();
        layout.disconnect();
        cancelAnimationFrame(frame);
        nav.remove();
        scroller.classList.remove("kf-jump-scroll");
        host.classList.remove("kf-jump-host");
        mount?.classList.remove("kf-jump-mount");
    };
}
