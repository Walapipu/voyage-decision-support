const globeRadians = Math.PI / 180;
const globeRouteStyles = {
    other: {color: "#506b5b", width: 1.5, dash: []},
    late: {color: "#a64042", width: 1.7, dash: [5, 4]},
    laden: {color: "#966825", width: 3.4, dash: []},
    ballast: {color: "#246678", width: 2.4, dash: []},
};

function globeDot(a, b) {
    return a.reduce((sum, coordinate, index) => sum + coordinate * b[index], 0);
}

function globeUnit(vector) {
    const length = Math.hypot(...vector);
    return length > 1e-10 ? vector.map(coordinate => coordinate / length) : null;
}

function globeVector(longitude, latitude) {
    return [Math.cos(latitude) * Math.cos(longitude), Math.cos(latitude) * Math.sin(longitude), Math.sin(latitude)];
}

function sampleGlobeArc(from, to) {
    const start = globeVector(...from.map(value => value * globeRadians));
    const end = globeVector(...to.map(value => value * globeRadians));
    const dot = Math.min(1, Math.max(-1, globeDot(start, end)));
    const angle = Math.acos(dot);
    if (angle < 1e-8) return [start, end];
    let tangent = globeUnit(end.map((coordinate, index) => coordinate - start[index] * dot));
    if (!tangent) {
        const axis = Math.abs(start[2]) < .9 ? [0, 0, 1] : [1, 0, 0];
        tangent = globeUnit(axis.map((coordinate, index) => coordinate - start[index] * globeDot(start, axis)));
    }
    const steps = Math.ceil(angle / (2 * globeRadians));
    const points = [start];
    for (let step = 1; step < steps; step++) {
        const distance = angle * step / steps;
        points.push(start.map((coordinate, index) => coordinate * Math.cos(distance) + tangent[index] * Math.sin(distance)));
    }
    points.push(end);
    return points;
}

function globeProjection(longitude, latitude) {
    const east = [-Math.sin(longitude), Math.cos(longitude), 0];
    const north = [-Math.sin(latitude) * Math.cos(longitude), -Math.sin(latitude) * Math.sin(longitude), Math.cos(latitude)];
    const forward = globeVector(longitude, latitude);
    return point => [globeDot(point, east), globeDot(point, north), globeDot(point, forward)];
}

function globeRouteView(routes, width, height) {
    const points = routes.flatMap(route => route.points);
    const priority = routes.filter(route => route.kind === "ballast" || route.kind === "laden").flatMap(route => route.points);
    const midpoint = samples => globeUnit(samples.reduce((sum, point) => sum.map((value, index) => value + point[index]), [0, 0, 0]));
    // Test the overall centre and the centre of the highlighted voyage. When
    // the routes span the horizon, keep the highlighted voyage in view.
    const candidates = [midpoint(points), midpoint(priority), ...priority, points[0]].filter(Boolean);
    const facing = candidates.find(center => points.every(point => globeDot(center, point) > 0)) ||
        candidates.find(center => priority.every(point => globeDot(center, point) > 0)) || candidates[0];
    const longitude = Math.atan2(facing[1], facing[0]);
    const latitude = Math.atan2(facing[2], Math.hypot(facing[0], facing[1]));
    const project = globeProjection(longitude, latitude);
    let extentX = 0, extentY = 0;
    for (const point of points) {
        const [x, y, depth] = project(point);
        if (depth < 0) continue;
        extentX = Math.max(extentX, Math.abs(x));
        extentY = Math.max(extentY, Math.abs(y));
    }
    const inset = Math.min(28, width / 8, height / 8);
    const radius = Math.min(width * .85, (width / 2 - inset) / extentX, (height / 2 - inset) / extentY);
    return {longitude, latitude, zoom: radius / (width / 2)};
}

function drawGlobeRoutes(canvas, context, routes, project, width, height, radius, centerY) {
    const ratio = window.devicePixelRatio || 1;
    const bufferWidth = Math.round(width * ratio), bufferHeight = Math.round(height * ratio);
    if (canvas.width !== bufferWidth || canvas.height !== bufferHeight) {
        canvas.width = bufferWidth;
        canvas.height = bufferHeight;
    }
    context.setTransform(bufferWidth / width, 0, 0, bufferHeight / height, 0, 0);
    context.clearRect(0, 0, width, height);
    context.save();
    context.beginPath();
    context.arc(width / 2, centerY, radius, 0, 2 * Math.PI);
    context.clip();
    context.lineCap = "round";
    context.lineJoin = "round";

    for (const [kind, style] of Object.entries(globeRouteStyles)) {
        context.beginPath();
        for (const route of routes) {
            if (route.kind !== kind) continue;
            let previous = project(route.points[0]);
            if (previous[2] >= 0) context.moveTo(width / 2 + radius * previous[0], centerY - radius * previous[1]);
            for (const point of route.points.slice(1)) {
                const current = project(point);
                if ((previous[2] >= 0) !== (current[2] >= 0)) {
                    // Intersect the projected segment with the horizon and
                    // normalize back to the exact silhouette of the globe.
                    const fraction = previous[2] / (previous[2] - current[2]);
                    const x = previous[0] + (current[0] - previous[0]) * fraction;
                    const y = previous[1] + (current[1] - previous[1]) * fraction;
                    const scale = radius / Math.hypot(x, y);
                    if (previous[2] >= 0) context.lineTo(width / 2 + scale * x, centerY - scale * y);
                    else context.moveTo(width / 2 + scale * x, centerY - scale * y);
                }
                if (current[2] >= 0) context.lineTo(width / 2 + radius * current[0], centerY - radius * current[1]);
                previous = current;
            }
        }
        context.setLineDash(style.dash);
        context.lineWidth = style.width + 2;
        context.strokeStyle = "#f6efe1";
        context.stroke();
        context.lineWidth = style.width;
        context.strokeStyle = style.color;
        context.stroke();
    }
    context.restore();
}

export default function render({parentElement, data, setTriggerValue}) {
    const root = parentElement.querySelector(".port-globe");
    const fallbackCanvas = root.querySelector(".clay-fallback");
    const sceneCanvas = root.querySelector(".clay-scene");
    const pins = root.querySelector(".pins");
    const tip = root.querySelector(".port-tip");
    const controller = new AbortController();
    const listen = (el, type, fn, options = {}) =>
        el.addEventListener(type, fn, {...options, signal: controller.signal});
    let terrain = clayTerrain(data.countries);
    let fallback = createClayFallback(fallbackCanvas, terrain);
    let surface = fallback;
    let webgl;
    const routeCanvas = root.querySelector(".routes");
    const routeContext = routeCanvas?.getContext("2d");
    const routes = (data.legs || []).map(({from, to, kind}) => ({kind, points: sampleGlobeArc(from, to)}));
    const routeMode = routes.length > 0;
    const pinRadius = 1.009;
    const zoomOutStep = .8;
    let longitude = 82 * globeRadians, latitude = 12 * globeRadians, zoom = routeMode ? 1 : zoomOutStep, offsetRatio = 0;
    const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
    const layout = JSON.stringify([data.focusVessel, data.legs]);
    const previous = root.clayView;
    let width, height, radius, hot, gesture, animation, pulseFrame, pulseStart;
    let onScreen = true, lastPulse = 0;
    let interacted = false;
    let selected = data.selected;
    let infoPort;
    if (previous?.layout === layout && previous.selected === selected && previous.interacted) {
        ({longitude, latitude, zoom, offsetRatio, interacted} = previous);
    }
    const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
    const ports = data.ports.map((port, index) => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = routeMode && !port.detail ? "pin context-port" : "pin";
        button.style.setProperty("--idle-delay", -index * .43 + "s");
        const name = port.name + ", " + port.country + " (" + port.code + ")";
        button.setAttribute("aria-label", port.detail ? name + " — " + port.detail : name);
        const lon = port.position[0] * globeRadians, lat = port.position[1] * globeRadians;
        const dot = {...port, lon, lat, vector: globeVector(lon, lat), button};
        listen(button, "focus", () => highlight(dot));
        listen(button, "blur", () => highlight(null));
        listen(button, "click", e => { if (e.detail === 0) choose(dot); });
        return dot;
    });
    pins.replaceChildren(...ports.map(port => port.button));
    infoPort = ports.find(port => port.code === previous?.info && port.code === selected);
    const tipName = tip.querySelector("strong");
    const tipLocation = tip.querySelector(".port-location");
    const tipDetails = tip.querySelector(".port-detail");
    let tipPort;

    function highlight(port) {
        if (hot !== port) {
            hot?.button.classList.remove("is-hot");
            port?.button.classList.add("is-hot");
            hot = port;
            pulseStart = performance.now();
            if (webgl && radius) drawPorts(pulseStart);
        }
        positionTip();
    }
    function positionTip() {
        const port = hot || infoPort;
        tip.hidden = !port?.visible;
        if (tip.hidden) return;
        if (tipPort !== port) {
            tipPort = port;
            tipName.textContent = port.name;
            tipLocation.textContent = port.country + " · " + port.code;
            tipDetails.textContent = port.detail;
            tipDetails.hidden = !port.detail;
        }
        tip.style.left = clamp(port.x - tip.offsetWidth / 2, 4, width - tip.offsetWidth - 4) + "px";
        const top = port.y > tip.offsetHeight + 20 ? port.y - tip.offsetHeight - 14 : port.y + 14;
        tip.style.top = clamp(top, 4, height - tip.offsetHeight - 4) + "px";
    }

    function baseRadius() {
        return routeMode ? width / 2 : Math.max(width * .56, height * .7);
    }

    function portView(port) {
        const lat = port?.lat ?? 12 * globeRadians;
        // Start at the earlier horizon angle. On a wide card, lower the centre
        // enough to leave sky above the northern tip of the raised land.
        const crop = routeMode ? 0 : Math.max(.66, 1.008 - .40 * height / (baseRadius() * zoomOutStep));
        const offsetRatio = Math.min(crop, pinRadius * Math.sin(Math.min(Math.PI / 2, lat + Math.PI / 2)));
        return {longitude: port?.lon ?? 82 * globeRadians, latitude: lat - Math.asin(offsetRatio / pinRadius), offsetRatio};
    }

    function surfaceView(now = performance.now()) {
        const moving = onScreen && !document.hidden && !reducedMotion.matches;
        const pulse = hot && moving ? ((now - pulseStart) % 1100) / 1100 : 0;
        const idlePulse = moving ? now * 2 * Math.PI / 3000 : null;
        return {width, height, radius, longitude, latitude, offset: radius * offsetRatio, hot, selected, pulse, idlePulse};
    }

    function pulseAllowed() {
        return webgl && radius && onScreen && !document.hidden && !reducedMotion.matches &&
            ports.some(port => port.visible);
    }

    function pulseTick(now) {
        pulseFrame = undefined;
        if (!pulseAllowed()) return;
        if (!animation && !gesture?.dragged && now - lastPulse >= (hot ? 30 : 80)) {
            surface.draw(surfaceView(now));
            lastPulse = now;
        }
        pulseFrame = requestAnimationFrame(pulseTick);
    }

    function syncPulse() {
        root.classList.toggle("pulse-paused", !onScreen || document.hidden);
        if (pulseAllowed()) {
            pulseFrame ??= requestAnimationFrame(pulseTick);
        } else {
            cancelAnimationFrame(pulseFrame);
            pulseFrame = undefined;
        }
    }

    function draw() {
        const nextWidth = root.clientWidth, nextHeight = root.clientHeight;
        if (!nextWidth || !nextHeight) return;
        if (!interacted && (width !== nextWidth || height !== nextHeight)) {
            width = nextWidth;
            height = nextHeight;
            if (routeMode) ({longitude, latitude, zoom} = globeRouteView(routes, width, height));
            else ({longitude, latitude, offsetRatio} = portView(ports.find(port => port.code === selected)));
        }
        width = nextWidth;
        height = nextHeight;
        radius = baseRadius() * zoom;
        const offset = radius * offsetRatio;
        const project = globeProjection(longitude, latitude);
        const centerY = height / 2 + offset;
        if (routeMode && routeContext) drawGlobeRoutes(routeCanvas, routeContext, routes, project, width, height, radius, centerY);
        drawPorts();
        syncPulse();
        root.clayView = {layout, selected, longitude, latitude, zoom, offsetRatio, interacted, info: infoPort?.code};
    }

    function drawPorts(now) {
        surface.draw(surfaceView(now));
        const project = globeProjection(longitude, latitude);
        const centerY = height / 2 + radius * offsetRatio;
        for (const port of ports) {
            if (!webgl) {
                const [x, y, depth] = project(port.vector);
                const elevation = terrain.radiusAt(port.lon / (2 * Math.PI) + .5, .5 - port.lat / Math.PI);
                port.x = width / 2 + radius * elevation * x;
                port.y = centerY - radius * elevation * y;
                port.visible = depth > .05 &&
                    port.x >= 0 && port.x <= width && port.y >= 0 && port.y <= height;
                port.button.style.setProperty("--beacon-angle", Math.atan2(y, x) + "rad");
                port.button.style.setProperty("--beacon-tilt", Math.hypot(x, y));
            }
            port.button.hidden = !port.visible;
            if (port.visible) {
                port.button.style.left = port.x + "px";
                port.button.style.top = port.y + "px";
            }
            port.button.setAttribute("aria-pressed", String(port.code === selected));
        }
        positionTip();
    }

    function nearest(e) {
        const rect = root.getBoundingClientRect();
        const x = e.clientX - rect.left, y = e.clientY - rect.top;
        if (webgl) return webgl.pick(x, y, e.pointerType === "touch");
        let best = null, distance = e.pointerType === "touch" ? 25 : 20;
        for (const port of ports) {
            if (!port.visible) continue;
            const d = Math.hypot(port.x - x, port.y - y);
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
        interacted = true;
        selected = port.code;
        infoPort = port;
        highlight(port);
        const startLon = longitude, startLat = latitude, start = performance.now();
        const startOffset = offsetRatio;
        const startZoom = zoom, endZoom = Math.max(zoom, Math.min(14, zoom * 1.08));
        const target = portView(port);
        const arc = Math.atan2(Math.sin(port.lon - startLon), Math.cos(port.lon - startLon));
        const deltaLat = target.latitude - startLat;
        const duration = reducedMotion.matches ? 0 : 420;
        function step(now) {
            const t = duration ? clamp((now - start) / duration, 0, 1) : 1;
            const fraction = 1 - (1 - t) ** 3;
            longitude = startLon + arc * fraction;
            latitude = startLat + deltaLat * fraction;
            offsetRatio = startOffset + (target.offsetRatio - startOffset) * fraction;
            zoom = startZoom + (endZoom - startZoom) * fraction;
            draw();
            if (t < 1) animation = requestAnimationFrame(step);
            else { animation = undefined; setTriggerValue("port", port.code); }
        }
        step(start);
    }
    function magnify(factor) {
        interacted = true;
        zoom = clamp(zoom * factor, Math.min(.35, zoom), 14);
        draw();
    }
    listen(root, "wheel", e => {
        e.preventDefault();
        magnify(Math.exp(-clamp(e.deltaY, -180, 180) * .002));
    }, {passive: false});
    for (const button of root.querySelectorAll("[data-zoom]")) {
        listen(button, "click", () => magnify(button.dataset.zoom === "out" ? zoomOutStep : 1 / zoomOutStep));
    }
    listen(root, "keydown", e => {
        if (e.target !== root) return;
        const delta = {ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1]}[e.key];
        if (!delta) return;
        e.preventDefault();
        stop();
        interacted = true;
        longitude += delta[0] * 8 * globeRadians;
        latitude = clamp(latitude + delta[1] * 8 * globeRadians, -Math.PI / 2, Math.PI / 2);
        draw();
    });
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
        interacted = true;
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
    listen(root, "keydown", e => {
        if (e.key !== "Escape" || !infoPort) return;
        infoPort = null;
        highlight(null);
        draw();
    });

    draw();
    const loadElevation = new Promise(resolve => {
        const image = new Image();
        image.addEventListener("load", () => resolve(image), {once: true});
        image.addEventListener("error", () => resolve(null), {once: true});
        image.src = clayElevationSource;
    });
    let cancelled = false;
    let elevationTimer;
    const elevation = Promise.race([loadElevation, new Promise(resolve => {
        elevationTimer = setTimeout(() => resolve(null), 1200);
    })]);
    elevation.then(image => {
        clearTimeout(elevationTimer);
        if (cancelled) return;
        if (image) {
            terrain = clayTerrain(data.countries, image);
            fallback.destroy();
            fallback = createClayFallback(fallbackCanvas, terrain);
            surface = fallback;
        }
        const context = sceneCanvas.getContext("webgl2", {alpha: true, antialias: true});
        if (context) {
            clayThree ??= clayThreeLibrary();
            webgl = createClayWebGL(clayThree, sceneCanvas, context, terrain, ports, routeMode);
            surface = webgl;
        }
        draw();
        if (webgl) root.classList.add("has-webgl");
    }).catch(() => {
        webgl?.destroy();
        webgl = null;
        surface = fallback;
        root.classList.remove("has-webgl");
        if (!cancelled) draw();
    });
    listen(sceneCanvas, "webglcontextlost", event => {
        event.preventDefault();
        if (!webgl) return;
        surface = fallback;
        const lost = webgl;
        webgl = null;
        root.classList.remove("has-webgl");
        lost.destroy();
        draw();
    });
    const observer = new ResizeObserver(draw);
    observer.observe(root);
    const visibility = new IntersectionObserver(([entry]) => {
        onScreen = entry.isIntersecting;
        syncPulse();
    });
    visibility.observe(root);
    listen(document, "visibilitychange", syncPulse);
    listen(reducedMotion, "change", draw);
    return () => {
        cancelled = true;
        clearTimeout(elevationTimer);
        stop();
        cancelAnimationFrame(pulseFrame);
        observer.disconnect();
        visibility.disconnect();
        controller.abort();
        webgl?.destroy();
        fallback.destroy();
        root.classList.remove("has-webgl", "pulse-paused");
    };
}
