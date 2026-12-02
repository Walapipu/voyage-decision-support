export default function render({parentElement, data, setTriggerValue}) {
    const root = parentElement.querySelector(".port-globe");
    const canvas = root.querySelector("canvas");
    const pins = root.querySelector(".pins");
    const tip = root.querySelector(".port-tip");
    const controller = new AbortController();
    const listen = (el, type, fn, options = {}) =>
        el.addEventListener(type, fn, {...options, signal: controller.signal});
    const surface = createGlobeSurface(canvas, data.countries);
    const radians = Math.PI / 180;
    const pinRadius = 1.009;
    const horizonOffset = .66;
    const centreAngle = Math.asin(horizonOffset / pinRadius);
    let longitude = 82 * radians, latitude = 12 * radians - centreAngle, zoom = 1;
    let width, height, radius, hot, gesture, animation;
    let selected = data.selected;
    const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
    const ports = data.ports.map(port => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "pin";
        button.setAttribute("aria-label", port.name + ", " + port.country + " (" + port.code + ")");
        const dot = {...port, lon: port.position[0] * radians, lat: port.position[1] * radians, button};
        listen(button, "focus", () => highlight(dot));
        listen(button, "blur", () => highlight(null));
        listen(button, "click", e => { if (e.detail === 0) choose(dot); });
        return dot;
    });
    pins.replaceChildren(...ports.map(port => port.button));

    function highlight(port) {
        if (hot !== port) {
            hot?.button.classList.remove("is-hot");
            port?.button.classList.add("is-hot");
            hot = port;
        }
        tip.hidden = !port || !port.visible;
        if (tip.hidden) return;
        tip.textContent = port.button.getAttribute("aria-label");
        tip.style.left = clamp(port.x - tip.offsetWidth / 2, 4, width - tip.offsetWidth - 4) + "px";
        tip.style.top = (port.y > tip.offsetHeight + 20 ? port.y - tip.offsetHeight - 16 : port.y + 16) + "px";
    }

    function draw() {
        width = root.clientWidth;
        height = root.clientHeight;
        if (!width || !height) return;
        radius = Math.max(width * .56, height * .7) * zoom;
        const offset = radius * horizonOffset;
        surface.draw({width, height, radius, longitude, latitude, offset});
        for (const port of ports) {
            const forward = Math.cos(port.lat) * Math.cos(port.lon - longitude);
            const north = Math.sin(port.lat);
            port.x = width / 2 + radius * pinRadius * Math.cos(port.lat) * Math.sin(port.lon - longitude);
            port.y = height / 2 + offset - radius * pinRadius * (north * Math.cos(latitude) - forward * Math.sin(latitude));
            port.visible = north * Math.sin(latitude) + forward * Math.cos(latitude) > 0 &&
                port.x >= 0 && port.x <= width && port.y >= 0 && port.y <= height;
            port.button.hidden = !port.visible;
            if (port.visible) {
                port.button.style.left = port.x + "px";
                port.button.style.top = port.y + "px";
            }
            port.button.setAttribute("aria-pressed", String(port.code === selected));
        }
        highlight(hot);
    }

    function nearest(e) {
        const rect = root.getBoundingClientRect();
        let best = null, distance = e.pointerType === "touch" ? 25 : 20;
        for (const port of ports) {
            if (!port.visible) continue;
            const d = Math.hypot(port.x - (e.clientX - rect.left), port.y - (e.clientY - rect.top));
            if (d < distance) { distance = d; best = port; }
        }
        return best;
    }

    function stop() {
        cancelAnimationFrame(animation);
        animation = undefined;
    }
    function choose(port) {
        stop();
        selected = port.code;
        highlight(port);
        const startLon = longitude, startLat = latitude, start = performance.now();
        const arc = Math.atan2(Math.sin(port.lon - startLon), Math.cos(port.lon - startLon));
        const deltaLat = port.lat - centreAngle - startLat;
        const duration = matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 420;
        function step(now) {
            const t = duration ? clamp((now - start) / duration, 0, 1) : 1;
            const fraction = 1 - (1 - t) ** 3;
            longitude = startLon + arc * fraction;
            latitude = startLat + deltaLat * fraction;
            draw();
            if (t < 1) animation = requestAnimationFrame(step);
            else { animation = undefined; setTriggerValue("port", port.code); }
        }
        step(start);
    }
    function magnify(factor) { zoom = clamp(zoom * factor, .65, 14); draw(); }
    listen(root, "wheel", e => {
        e.preventDefault();
        magnify(Math.exp(-clamp(e.deltaY, -180, 180) * .002));
    }, {passive: false});
    for (const button of root.querySelectorAll("[data-zoom]")) {
        listen(button, "click", () => magnify(Number(button.dataset.zoom)));
    }
    listen(root, "pointerdown", e => {
        if (!e.isPrimary || e.button !== 0 || e.target.closest("[data-zoom]")) return;
        gesture = {id: e.pointerId, x: e.clientX, y: e.clientY, lon: longitude, lat: latitude, dragged: false};
        root.setPointerCapture(e.pointerId);
    });
    listen(root, "pointermove", e => {
        if (!e.isPrimary) return;
        if (!gesture) { highlight(e.target.closest("[data-zoom]") ? null : nearest(e)); return; }
        if (e.pointerId !== gesture.id) return;
        const dx = e.clientX - gesture.x, dy = e.clientY - gesture.y;
        if (!gesture.dragged && Math.hypot(dx, dy) < 4) return;
        stop();
        gesture.dragged = true;
        root.classList.add("dragging");
        highlight(null);
        longitude = gesture.lon - dx / radius;
        latitude = clamp(gesture.lat + dy / radius, -Math.PI / 2, Math.PI / 2);
        draw();
    });
    function endGesture(e) {
        if (!gesture || gesture.id !== e.pointerId) return;
        const clicked = !gesture.dragged && e.type === "pointerup";
        gesture = null;
        root.classList.remove("dragging");
        if (root.hasPointerCapture(e.pointerId)) root.releasePointerCapture(e.pointerId);
        const port = clicked && nearest(e);
        if (port) choose(port);
    }
    listen(root, "pointerup", endGesture);
    listen(root, "pointercancel", endGesture);
    listen(root, "lostpointercapture", endGesture);
    listen(root, "pointerleave", () => { if (!gesture && !animation) highlight(null); });

    const initial = ports.find(port => port.code === selected);
    if (initial) { longitude = initial.lon; latitude = initial.lat - centreAngle; }
    draw();
    const observer = new ResizeObserver(draw);
    observer.observe(root);
    return () => { stop(); observer.disconnect(); controller.abort(); surface.destroy(); };
}
