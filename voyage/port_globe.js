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

function drawGlobeRoutes(canvas, context, routes, project, width, height, radius, centerY, closeUp) {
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
        if (closeUp && kind === "laden") {
            context.save();
            context.shadowBlur = 8;
            context.shadowColor = "#ff76bd";
            context.strokeStyle = "#b44378";
            context.lineWidth = style.width + 1.6;
            context.stroke();
            context.restore();
            context.strokeStyle = "#ffbcdf";
            context.lineWidth = style.width;
            context.stroke();
            continue;
        }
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
    const zoomOutStep = .8;
    let longitude = 82 * globeRadians, latitude = 12 * globeRadians, zoom = routeMode ? 1 : zoomOutStep, offsetRatio = 0;
    const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
    const layout = JSON.stringify([data.focusVessel, data.legs]);
    const serverPort = data.focusPort || null;
    const previous = parentElement.clayView;
    let width, height, radius, hot, gesture, animation, pulseFrame, pulseStart;
    let onScreen = true, lastPulse = 0;
    let interacted = false;
    let selected = data.focusPort || data.selected;
    let closePort = data.focusPort || null;
    let magnetTimer, opening = false;
    const openButton = root.querySelector("[data-open-port]");
    const recenter = root.querySelector("[data-globe-recenter]");
    const readout = root.querySelector("[data-globe-readout]");
    const latReadout = root.querySelector("[data-globe-lat]");
    const lonReadout = root.querySelector("[data-globe-lon]");
    const zoomReadout = root.querySelector("[data-globe-zoom]");
    const back = root.querySelector("[data-globe-back]");
    const helpButton = root.querySelector(".globe-help-trigger");
    const help = parentElement.querySelector(".globe-help-dialog");
    const isControl = target => Boolean(target.closest("[data-globe-control], .globe-toolbar, [data-globe-back], [data-port-step], .zoom, .globe-help-trigger, dialog"));
    let infoPort;
    if (previous?.layout === layout && previous.serverPort === serverPort &&
        previous.serverSelected === data.selected && previous.interacted) {
        ({longitude, latitude, zoom, offsetRatio, interacted, closePort, selected} = previous);
    }
    const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
    const ports = data.ports.map((port, index) => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = routeMode && !port.detail ? "pin context-port" : "pin";
        button.dataset.hasCargo = String(port.hasCargo);
        button.style.setProperty("--idle-delay", -index * .43 + "s");
        const name = port.name + ", " + port.country + " (" + port.code + ")";
        button.setAttribute("aria-label", name + (port.hasCargo ? ", open loading cargo" : ", no open loading cargo") + (port.detail ? " — " + port.detail : ""));
        const lon = port.position[0] * globeRadians, lat = port.position[1] * globeRadians;
        const dot = {...port, lon, lat, vector: globeVector(lon, lat), button};
        listen(button, "focus", () => highlight(dot));
        listen(button, "blur", () => highlight(null));
        listen(button, "click", e => { if (e.detail === 0) activate(dot); });
        return dot;
    });
    pins.replaceChildren(...ports.map(port => port.button));
    const orderedPorts = [...ports].sort((a, b) => a.lon - b.lon || a.lat - b.lat || a.code.localeCompare(b.code));
    const countries = data.countries.features.flatMap(({properties}) => {
        const {NAME: name, LABEL_X: lon, LABEL_Y: lat} = properties || {};
        return name && Number.isFinite(lon) && Number.isFinite(lat)
            ? [{name, point: globeVector(lon * globeRadians, lat * globeRadians)}] : [];
    });
    infoPort = ports.find(port => port.code === closePort && (!interacted || previous?.info));
    if (helpButton && help) {
        listen(helpButton, "click", () => { if (!help.open) help.showModal(); });
        listen(help, "close", () => helpButton.focus({preventScroll: true}));
    }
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
        const canOpen = Boolean(port.hasCargo && port.code === closePort && !opening);
        if (openButton) openButton.hidden = !canOpen;
        if (tipPort !== port || tip.dataset.canOpen !== String(canOpen)) {
            tip.dataset.canOpen = String(canOpen);
            tipPort = port;
            tipName.textContent = port.name;
            tipLocation.textContent = port.country + " · " + port.code;
            tipDetails.textContent = [canOpen ? "Click the beacon again to view cargoes." : port.hasCargo ? "Open loading cargo available" : "No open cargoes load here", port.detail].filter(Boolean).join("\n");
            tipDetails.hidden = false;
        }
        tip.style.left = clamp(port.x - tip.offsetWidth / 2, 4, width - tip.offsetWidth - 4) + "px";
        const top = port.y > tip.offsetHeight + 30 ? port.y - tip.offsetHeight - 25 : port.y + 25;
        tip.style.top = clamp(top, 4, height - tip.offsetHeight - 4) + "px";
    }

    function baseRadius() {
        return routeMode ? width / 2 : Math.max(width * .56, height * .7);
    }

    function wideRadius() {
        // At the middle of the card the horizon sits two fifths down. At each side
        // it is roughly another quarter of a card lower, as on a low orbital view.
        const sag = height * .25;
        return clamp((width * width / 4 + sag * sag) / (2 * sag), Math.max(width * .72, height * .68), Math.max(width * 1.5, height * .68));
    }

    function wideView() {
        const r = wideRadius();
        const offset = 1 - height * .10 / r;
        return {longitude: 82 * globeRadians, latitude: 12 * globeRadians - Math.asin(offset),
                offsetRatio: offset, zoom: r / baseRadius()};
    }

    function reliefAt(r) {
        const start = wideRadius() * 1.08;
        const end = Math.max(start * 1.2, width * 2.55);
        const t = clamp((r - start) / (end - start), 0, 1);
        return t * t * (3 - 2 * t);
    }

    function centerCoordinates() {
        const north = Math.asin(clamp(offsetRatio, -1, 1));
        const angle = latitude + north;
        const lat = Math.asin(clamp(Math.sin(angle), -1, 1)) / globeRadians;
        const lon = ((longitude / globeRadians + (Math.cos(angle) < 0 ? 180 : 0) + 180) % 360 + 360) % 360 - 180;
        return [lat, lon];
    }

    function surfaceView(now = performance.now()) {
        const moving = onScreen && !document.hidden && !reducedMotion.matches;
        const pulse = hot && moving ? ((now - pulseStart) % 1100) / 1100 : 0;
        const idlePulse = moving ? now * 2 * Math.PI / 3000 : null;
        return {width, height, radius, longitude, latitude, offset: radius * offsetRatio, hot, selected, pulse, idlePulse, relief: reliefAt(radius)};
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
            const focused = ports.find(port => port.code === closePort);
            if (focused) ({longitude, latitude, zoom, offsetRatio} = closeView(focused));
            else if (routeMode) ({longitude, latitude, zoom} = globeRouteView(routes, width, height));
            else ({longitude, latitude, offsetRatio, zoom} = wideView());
        }
        width = nextWidth;
        height = nextHeight;
        radius = baseRadius() * zoom;
        const offset = radius * offsetRatio;
        const project = globeProjection(longitude, latitude);
        const centerY = height / 2 + offset;
        if (routeMode && routeContext) {
            const showRoutes = !closePort || closePort === data.selected || closePort === serverPort;
            drawGlobeRoutes(routeCanvas, routeContext, showRoutes ? routes : [], project, width, height, radius, centerY, Boolean(closePort));
        }
        drawPorts();
        syncPulse();
        if (!routeMode && routeContext) drawMapLabels(project, centerY);
        if (readout) {
            const [lat, lon] = centerCoordinates();
            latReadout.textContent = Math.abs(lat).toFixed(2) + "° " + (lat < 0 ? "S" : "N");
            lonReadout.textContent = Math.abs(lon).toFixed(2) + "° " + (lon < 0 ? "W" : "E");
            zoomReadout.textContent = (radius / wideRadius()).toFixed(1) + "×";
            readout.hidden = false;
        }
        parentElement.clayView = root.clayView = {layout, serverPort, serverSelected: data.selected, selected, closePort,
            longitude, latitude, zoom, offsetRatio, interacted, info: infoPort?.code};
    }

    function drawMapLabels(project, centerY) {
        const ctx = routeContext;
        const ratio = Math.min(window.devicePixelRatio || 1, 2);
        const bw = Math.round(width * ratio), bh = Math.round(height * ratio);
        if (routeCanvas.width !== bw || routeCanvas.height !== bh) {
            routeCanvas.width = bw;
            routeCanvas.height = bh;
        }
        ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
        ctx.clearRect(0, 0, width, height);
        const opacity = 1 - reliefAt(radius);
        if (opacity < .05 || !ctx.fillText) return;
        ctx.save();
        ctx.globalAlpha = opacity * .86;
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.font = "500 12px system-ui, sans-serif";
        ctx.fillStyle = "#d0d3d5";
        ctx.shadowColor = "#101923";
        ctx.shadowBlur = 3;
        const occupied = ports.filter(p => p.visible).map(p => [p.x, p.y, 18]);
        function label(name, x, y) {
            const half = ctx.measureText(name).width / 2 + 5;
            if (x < half || x > width - half || y < 36 || y > height - 50 ||
                occupied.some(([cx, cy, cw]) => Math.abs(cx - x) < half + cw && Math.abs(cy - y) < 16)) return;
            ctx.fillText(name, x, y);
            occupied.push([x, y, half]);
        }

        for (const port of ports) {
            if (port.visible) label(port.name, port.x, port.y + 20);
        }
        for (const {name, point} of countries) {
            const [dx, dy, depth] = project(point);
            if (depth > .12) label(name, width / 2 + dx * radius, centerY - dy * radius);
        }
        ctx.restore();
    }

    function drawPorts(now) {
        surface.draw(surfaceView(now));
        const project = globeProjection(longitude, latitude);
        const centerY = height / 2 + radius * offsetRatio;
        for (const port of ports) {
            if (!webgl) {
                const [x, y, depth] = project(port.vector);
                const elevation = portRadius(port);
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
        let best = null, distance = e.pointerType === "touch" ? 30 : 22;
        for (const port of ports) {
            if (!port.visible) continue;
            const d = Math.hypot(port.x - x, port.y - y);
            if (d < distance) { distance = d; best = port; }
        }
        return best;
    }

    function stop() {
        clearTimeout(magnetTimer);
        cancelAnimationFrame(animation);
        animation = undefined;
    }

    function portRadius(port, relief = reliefAt(radius)) {
        return terrain.radiusAt(port.lon / (2 * Math.PI) + .5, .5 - port.lat / Math.PI, relief);
    }

    function closeView(port) {
        // Look across the terrain so ridgelines have a visible profile. Frame the selected
        // surface point at the centre even when a coastline rises above the base sphere.
        const tilt = Math.min(55 * globeRadians, port.lat + Math.PI / 2 - .015);
        return {longitude: port.lon, latitude: port.lat - tilt, offsetRatio: portRadius(port, 1) * Math.sin(tilt),
                zoom: width * 2.85 / baseRadius()};
    }

    function fly(target, milliseconds, bounce, finished) {
        stop();
        const fromLon = longitude, fromLat = latitude, fromOffset = offsetRatio, fromZoom = zoom;
        const arc = Math.atan2(Math.sin(target.longitude - fromLon), Math.cos(target.longitude - fromLon));
        const start = performance.now();
        function frame(now) {
            const t = reducedMotion.matches ? 1 : clamp((now - start) / milliseconds, 0, 1);
            const f = t * t * (3 - 2 * t);
            longitude = fromLon + arc * f;
            latitude = fromLat + (target.latitude - fromLat) * f;
            offsetRatio = fromOffset + (target.offsetRatio - fromOffset) * f;
            // Pull back on the journey, then settle softly into the destination.
            const dip = bounce ? 1 - .27 * Math.sin(Math.PI * t) ** 2 + .025 * Math.sin(2 * Math.PI * t) ** 2 * t : 1;
            zoom = (fromZoom + (target.zoom - fromZoom) * f) * dip;
            draw();
            if (t < 1) animation = requestAnimationFrame(frame);
            else { animation = undefined; finished?.(); }
        }
        frame(start);
    }

    function preview(port, bounce = false) {
        if (!port || opening) return;
        interacted = true;
        selected = closePort = port.code;
        infoPort = port;
        highlight(null);
        fly(closeView(port), bounce ? 620 : 520, bounce);
    }

    function openCargoes(port) {
        if (!port?.hasCargo || port.code !== closePort || opening) return;
        stop();
        opening = true;
        positionTip();
        setTriggerValue("port", port.code);
    }

    function activate(port) {
        if (port.hasCargo && port.code === closePort) openCargoes(port);
        else preview(port);
    }
    if (openButton) listen(openButton, "click", () => openCargoes(tipPort));
    function closestToCenter(projection) {
        let port, distance = Infinity;
        for (const candidate of ports) {
            let d;
            if (projection) {
                const [x, y, depth] = projection(candidate.vector);
                if (depth <= .05) continue;
                const elevation = portRadius(candidate);
                d = radius * Math.hypot(elevation * x, elevation * y - offsetRatio);
            } else {
                if (!candidate.visible) continue;
                d = Math.hypot(candidate.x - width / 2, candidate.y - height / 2);
            }
            if (d < distance) { port = candidate; distance = d; }
        }
        return {port, distance};
    }

    function scheduleMagnet() {
        clearTimeout(magnetTimer);
        magnetTimer = setTimeout(() => {
            const {port, distance} = closestToCenter();
            const reach = Math.min(220, Math.min(width, height) * .38);
            if (!port || distance < 2 || distance >= reach || gesture || animation) return;
            const pull = distance < reach * .45 ? 1 : 1 - ((distance / reach - .45) / .55) ** 2;
            const bearing = Math.atan2(Math.sin(port.lon - longitude), Math.cos(port.lon - longitude));
            const centeredLat = port.lat - Math.asin(clamp(offsetRatio / portRadius(port), -.98, .98));
            fly({longitude: longitude + bearing * pull,
                 latitude: clamp(latitude + (centeredLat - latitude) * pull, -Math.PI / 2, Math.PI / 2),
                 offsetRatio, zoom}, 190, false);
        }, 75);
    }

    for (const button of root.querySelectorAll("[data-port-step]")) {
        button.disabled = orderedPorts.length < 2;
        listen(button, "click", () => {
            const anchor = orderedPorts.find(port => port.code === closePort) || closestToCenter().port;
            const direction = Number(button.dataset.portStep);
            const index = anchor ? orderedPorts.indexOf(anchor) : (direction > 0 ? -1 : 0);
            preview(orderedPorts[(index + direction + orderedPorts.length) % orderedPorts.length], true);
        });
    }
    if (recenter) listen(recenter, "click", () => {
        const port = ports.find(p => p.code === closePort) || closestToCenter().port;
        if (port) preview(port);
        else fly(wideView(), 340, false);
    });
    if (back) listen(back, "click", () => {
        stop();
        opening = false;
        infoPort = null;
        selected = closePort = null;
        interacted = true;
        highlight(null);
        if (routeMode || serverPort || data.selected) setTriggerValue("back", true);
        fly(wideView(), 340, false);
    });

    function magnify(factor) {
        stop();
        interacted = true;
        zoom = clamp(zoom * factor, Math.min(.35, zoom), 14);
        draw();
        scheduleMagnet();
    }
    listen(root, "wheel", e => {
        if (isControl(e.target)) return;
        e.preventDefault();
        if (Math.abs(e.deltaX) > Math.abs(e.deltaY) && !e.ctrlKey) {
            stop();
            interacted = true;
            longitude += clamp(e.deltaX, -180, 180) / radius;
            draw();
            scheduleMagnet();
        } else magnify(Math.exp(-clamp(e.deltaY, -180, 180) * .002));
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
        scheduleMagnet();
    });
    listen(root, "pointerdown", e => {
        if (!e.isPrimary || e.button !== 0 || isControl(e.target)) return;
        clearTimeout(magnetTimer);
        gesture = {id: e.pointerId, x: e.clientX, y: e.clientY, lon: longitude, lat: latitude, dragged: false};
        root.setPointerCapture(e.pointerId);
    });
    listen(root, "pointermove", e => {
        if (!e.isPrimary) return;
        if (!gesture) { highlight(isControl(e.target) ? null : nearest(e)); return; }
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
        // Compute from the unsnapped pointer position so the globe stays easy to drag away.
        const reach = Math.min(160, Math.min(width, height) * .26);
        const {port, distance} = closestToCenter(globeProjection(longitude, latitude));
        if (port && distance < reach) {
            const pull = .50 * (1 - distance / reach) ** 1.5;
            longitude += Math.atan2(Math.sin(port.lon - longitude), Math.cos(port.lon - longitude)) * pull;
            const centered = port.lat - Math.asin(clamp(offsetRatio / portRadius(port), -.98, .98));
            latitude = clamp(latitude + (centered - latitude) * pull, -Math.PI / 2, Math.PI / 2);
        }
        draw();
    });
    function endGesture(e) {
        if (!gesture || gesture.id !== e.pointerId) return;
        const clicked = !gesture.dragged && e.type === "pointerup";
        gesture = null;
        root.classList.remove("dragging");
        if (root.hasPointerCapture(e.pointerId)) root.releasePointerCapture(e.pointerId);
        const port = clicked && nearest(e);
        if (port) activate(port);
        else if (!clicked && e.type === "pointerup") scheduleMagnet();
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
    // The flat fallback is already interactive while the bundled elevation image decodes.
    loadElevation.then(image => {
        if (cancelled) return;
        if (image) {
            const framed = ports.find(port => port.code === closePort && !animation && !gesture &&
                Math.abs(Math.sin((longitude - port.lon) / 2)) < .0001 && Math.abs(latitude - closeView(port).latitude) < .0001);
            terrain = clayTerrain(data.countries, image);
            if (framed) offsetRatio = closeView(framed).offsetRatio;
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
