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

function centeredRouteView(routes, ports, width, height) {
    const fitted = globeRouteView(routes, width, height);
    const facing = globeVector(fitted.longitude, fitted.latitude);
    const points = routes.flatMap(r => r.points.filter(p => globeDot(p, facing) >= 0)
        .map(point => ({point, primary: r.kind === "laden" || r.kind === "ballast"})));
    // Fit the visible route around an actual beacon. Changing only the bearing after
    // fitting would move endpoints over the horizon or beyond a short map panel.
    let best, bestScore = -Infinity;
    for (const port of ports) {
        const heading = port.lon;
        const halfShaft = .35 + clayBeaconStyle(port, {centered: port.code}, true).height / 2;
        for (let deg = -85; deg <= 85; deg += 5) {
            const tilt = port.lat - deg * globeRadians;
            if (Math.abs(tilt) > 80 * globeRadians) continue;
            const y = Math.sin(tilt), project = globeProjection(heading, deg * globeRadians);
            let ex = 0, ey = 0, visible = 0, primary = 0;
            for (const {point, primary: highlighted} of points) {
                const [x, north, depth] = project(point);
                if (depth < .001) continue;
                visible++;
                if (highlighted) primary++;
                ex = Math.max(ex, Math.abs(x));
                ey = Math.max(ey, Math.abs(north - y));
            }
            const inset = Math.min(26, width / 8, height / 8);
            const r = Math.min(width * .85, (width / 2 - inset) / (ex || .001),
                Math.max(10, height / 2 - inset - Math.abs(halfShaft * y)) / (ey || .001));
            const score = primary * (points.length + 1) + visible + .6 * r / width +
                .05 * globeDot(port.vector, facing);
            if (score > bestScore) {
                bestScore = score;
                best = {longitude: heading, latitude: deg * globeRadians, offsetRatio: y * (1 + halfShaft / r),
                        zoom: r / (width / 2), centered: port.code};
            }
        }
    }
    return best || {...fitted, offsetRatio: 0, centered: null};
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
    // The map is remounted in a different Streamlit panel when a cargo is opened.
    // Keep the camera for server-side navigation initiated by the adjacent search list.
    const cacheKey = Symbol.for("kingfish.voyages.mapViews");
    const stages = document[cacheKey] ??= new Map();
    const previous = data.stage ? stages.get(data.stage) : parentElement.clayView;
    let width, height, radius, hot, gesture, animation, destination, inFlight = false;
    let interacted = false;
    let selected = serverPort || data.selected, closePort = serverPort, centered;
    let magnetTimer, wheelGroup = false, opening = false, infoPort;
    const resume = data.resumeCamera;
    const resumeKey = JSON.stringify(resume ?? null);
    const sameView = previous?.layout === layout && previous.serverPort === serverPort &&
        previous.serverSelected === data.selected && previous.resumeKey === resumeKey;
    let initial = sameView ? previous?.view : resume?.view;
    let history = [...((sameView ? previous?.history : resume?.history) || [])].slice(-32);
    const openButton = root.querySelector("[data-open-port]");
    const recenter = root.querySelector("[data-globe-recenter]");
    const readout = root.querySelector("[data-globe-readout]");
    const latReadout = root.querySelector("[data-globe-lat]");
    const lonReadout = root.querySelector("[data-globe-lon]");
    const zoomReadout = root.querySelector("[data-globe-zoom]");
    const back = root.querySelector("[data-globe-back]");
    const helpButton = root.querySelector(".globe-help-trigger");
    const toolbar = root.querySelector(".globe-toolbar");
    const help = root.querySelector(".globe-help-tooltip");
    const isControl = target => Boolean(target.closest?.("[data-globe-control], .globe-toolbar, [data-port-step]"));
    const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
    const ports = data.ports.map(port => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = routeMode && !port.detail ? "pin context-port" : "pin";
        button.dataset.hasCargo = String(port.hasCargo);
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
    const byCode = code => ports.find(port => port.code === code);
    infoPort = byCode(closePort);
    const helpVisible = () => help && getComputedStyle(help).visibility === "visible";
    function dismissHelp() {
        toolbar?.removeAttribute("data-help-open");
        toolbar?.setAttribute("data-help-dismissed", "");
    }
    if (helpButton && toolbar && help) {
        for (const event of ["pointerenter", "focus"]) {
            listen(helpButton, event, () => toolbar.removeAttribute("data-help-dismissed"));
        }
        listen(helpButton, "click", () => {
            if (toolbar.hasAttribute("data-help-open")) dismissHelp();
            else {
                toolbar.removeAttribute("data-help-dismissed");
                toolbar.setAttribute("data-help-open", "");
            }
        });
        listen(document, "pointerdown", e => {
            if (!e.composedPath().includes(toolbar) && helpVisible()) dismissHelp();
        });
        listen(helpButton, "keydown", e => {
            const step = {ArrowDown: 32, ArrowUp: -32, PageDown: help.clientHeight, PageUp: -help.clientHeight}[e.key];
            if (step && helpVisible()) { e.preventDefault(); help.scrollBy(0, step); }
        });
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
            if (radius) drawPorts();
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

    function surfaceView() {
        return {width, height, radius, longitude, latitude, offset: radius * offsetRatio, hot, selected,
                centered, relief: reliefAt(radius), moving: inFlight || Boolean(gesture?.dragged)};
    }

    function readCamera() {
        const pose = destination || {longitude, latitude, zoom, offsetRatio};
        return {longitude: pose.longitude, latitude: pose.latitude, offsetRatio: pose.offsetRatio,
                scale: pose.zoom * baseRadius() / width, selected, closePort, centered, info: infoPort?.code};
    }

    function remember(wheel = false) {
        if (!wheel || !wheelGroup) {
            const current = readCamera();
            if (JSON.stringify(history.at(-1)) !== JSON.stringify(current)) history = [...history.slice(-31), current];
        }
        wheelGroup = wheel;
    }

    function restore(view) {
        longitude = view.longitude;
        latitude = view.latitude;
        offsetRatio = view.offsetRatio;
        zoom = view.scale * width / baseRadius();
        selected = view.selected;
        closePort = view.closePort;
        centered = view.centered;
        infoPort = byCode(view.info);
        interacted = true;
    }

    function draw() {
        const nextWidth = root.clientWidth, nextHeight = root.clientHeight;
        if (!nextWidth || !nextHeight) return;
        const resized = width !== nextWidth || height !== nextHeight;
        width = nextWidth;
        height = nextHeight;
        if (initial) {
            restore(initial);
            initial = null;
        } else if (!interacted && resized) {
            const focused = byCode(closePort);
            if (focused) ({longitude, latitude, zoom, offsetRatio} = closeView(focused));
            else if (routeMode) ({longitude, latitude, zoom, offsetRatio, centered} = centeredRouteView(routes, ports, width, height));
            else ({longitude, latitude, offsetRatio, zoom} = wideView());
        }
        if (resized && !gesture && !animation) {
            const target = byCode(centered || closePort) || nearestGeographicPort();
            if (target) {
                centered = target.code;
                ({longitude, latitude, offsetRatio} = centerTarget(target, zoom, offsetRatio));
            }
        }
        radius = baseRadius() * zoom;
        const offset = radius * offsetRatio;
        const project = globeProjection(longitude, latitude);
        const centerY = height / 2 + offset;
        if (routeMode && routeContext) {
            const showRoutes = !closePort || closePort === data.selected || closePort === serverPort;
            drawGlobeRoutes(routeCanvas, routeContext, showRoutes ? routes : [], project, width, height, radius, centerY, Boolean(closePort));
        }
        drawPorts();
        if (!routeMode && routeContext) drawMapLabels(project, centerY);
        if (readout) {
            const [lat, lon] = centerCoordinates();
            latReadout.textContent = Math.abs(lat).toFixed(2) + "° " + (lat < 0 ? "S" : "N");
            lonReadout.textContent = Math.abs(lon).toFixed(2) + "° " + (lon < 0 ? "W" : "E");
            zoomReadout.textContent = (radius / wideRadius()).toFixed(1) + "×";
            readout.hidden = false;
        }
        parentElement.clayView = root.clayView = {layout, serverPort, serverSelected: data.selected, resumeKey,
            selected, closePort, centered, longitude, latitude, zoom, offsetRatio, interacted, view: readCamera(), history};
        if (data.stage) {
            stages.delete(data.stage);
            stages.set(data.stage, root.clayView);
            if (stages.size > 25) stages.delete(stages.keys().next().value);
        }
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
        const occupied = ports.filter(p => p.visible).map(p => [
            Math.min(p.x, p.baseX) - p.beaconRadius - 3, Math.max(p.x, p.baseX) + p.beaconRadius + 3,
            Math.min(p.y, p.baseY) - p.beaconRadius - 3, Math.max(p.y, p.baseY) + p.beaconRadius + 3,
        ]);
        // Keep the side chevrons free of labels in both the wide and narrow map.
        const reserve = Math.min(100, Math.min(width * .22, height * .46) + 10);
        occupied.push([0, reserve, height / 2 - reserve / 2, height / 2 + reserve / 2],
                      [width - reserve, width, height / 2 - reserve / 2, height / 2 + reserve / 2]);
        function label(name, x, y) {
            const half = ctx.measureText(name).width / 2 + 4, left = x - half, right = x + half;
            if (left < 2 || right > width - 2 || y < 36 || y > height - 48 ||
                occupied.some(([l, r, t, b]) => left < r && right > l && y - 8 < b && y + 8 > t)) return false;
            ctx.fillText(name, x, y);
            occupied.push([left, right, y - 8, y + 8]);
            return true;
        }

        for (const port of ports) {
            if (!port.visible) continue;
            const gap = ctx.measureText(port.name).width / 2 + port.beaconRadius + 11;
            const y = (port.y + port.baseY) / 2;
            if (!label(port.name, Math.max(port.x, port.baseX) + gap, y)) {
                label(port.name, Math.min(port.x, port.baseX) - gap, y);
            }
        }
        for (const {name, point} of countries) {
            const [dx, dy, depth] = project(point);
            if (depth > .12) label(name, width / 2 + dx * radius, centerY - dy * radius);
        }
        ctx.restore();
    }

    function drawPorts() {
        const view = surfaceView();
        surface.draw(view);
        const project = globeProjection(longitude, latitude);
        const centerY = height / 2 + view.offset;
        for (const port of ports) {
            const style = clayBeaconStyle(port, view, routeMode);
            if (!webgl) {
                const [x, y, depth] = project(port.vector);
                const base = radius * portRadius(port) + .35;
                port.baseX = width / 2 + base * x;
                port.baseY = centerY - base * y;
                port.x = port.baseX + style.height * x;
                port.y = port.baseY - style.height * y;
                port.beaconRadius = style.radius;
                port.visible = depth > .05 && Math.max(port.x, port.baseX) >= 0 &&
                    Math.min(port.x, port.baseX) <= width && Math.max(port.y, port.baseY) >= 0 &&
                    Math.min(port.y, port.baseY) <= height;
            }
            port.button.hidden = !port.visible;
            if (port.visible) {
                const dx = port.x - port.baseX, dy = port.y - port.baseY;
                const button = port.button;
                button.style.left = (port.baseX + dx / 2) + "px";
                button.style.top = (port.baseY + dy / 2) + "px";
                button.style.setProperty("--shaft-angle", Math.atan2(dy, dx) + "rad");
                button.style.setProperty("--shaft-length", Math.max(style.radius, Math.hypot(dx, dy)) + "px");
                button.style.setProperty("--shaft-width", (2 * style.radius) + "px");
                button.style.setProperty("--beacon-color", style.color);
                button.classList.toggle("is-centered", port.code === centered);
            }
            port.button.setAttribute("aria-pressed", String(port.code === closePort));
        }
        positionTip();
    }

    function nearest(e) {
        const rect = root.getBoundingClientRect();
        const x = e.clientX - rect.left, y = e.clientY - rect.top;
        return webgl ? webgl.pick(x, y, e.pointerType === "touch") : clayPickBeacon(ports, x, y, e.pointerType === "touch");
    }

    function stop() {
        clearTimeout(magnetTimer);
        cancelAnimationFrame(animation);
        animation = destination = undefined;
        inFlight = false;
    }

    function portRadius(port, relief = reliefAt(radius)) {
        return terrain.radiusAt(port.lon / (2 * Math.PI) + .5, .5 - port.lat / Math.PI, relief);
    }

    function centerTarget(port, atZoom, desiredOffset) {
        const r = baseRadius() * atZoom;
        const style = clayBeaconStyle(port, {centered: port.code}, routeMode);
        const midRadius = portRadius(port, reliefAt(r)) + (.35 + style.height / 2) / r;
        const tilt = clamp(Math.asin(clamp(desiredOffset / midRadius, -.985, .985)),
                           port.lat - Math.PI / 2, port.lat + Math.PI / 2);
        return {longitude: port.lon, latitude: port.lat - tilt, offsetRatio: midRadius * Math.sin(tilt), zoom: atZoom};
    }

    function closeView(port) {
        const atZoom = width * 2.85 / baseRadius();
        return centerTarget(port, atZoom, portRadius(port, 1) * Math.sin(55 * globeRadians));
    }
    function fly(target, milliseconds, bounce, finished) {
        stop();
        destination = target;
        const fromLon = longitude, fromLat = latitude, fromOffset = offsetRatio, fromZoom = zoom;
        const arc = Math.atan2(Math.sin(target.longitude - fromLon), Math.cos(target.longitude - fromLon));
        const start = performance.now();
        function frame(now) {
            const t = reducedMotion.matches ? 1 : clamp((now - start) / milliseconds, 0, 1);
            inFlight = t < 1;
            const f = t * t * (3 - 2 * t);
            longitude = fromLon + arc * f;
            latitude = fromLat + (target.latitude - fromLat) * f;
            offsetRatio = fromOffset + (target.offsetRatio - fromOffset) * f;
            // Pull back on the journey, then settle softly into the destination.
            const dip = bounce ? 1 - .27 * Math.sin(Math.PI * t) ** 2 + .025 * Math.sin(2 * Math.PI * t) ** 2 * t : 1;
            zoom = (fromZoom + (target.zoom - fromZoom) * f) * dip;
            draw();
            if (t < 1) animation = requestAnimationFrame(frame);
            else { animation = destination = undefined; finished?.(); }
        }
        frame(start);
    }

    function preview(port, bounce = false) {
        if (!port || opening) return;
        remember();
        interacted = true;
        centered = selected = closePort = port.code;
        infoPort = port;
        highlight(null);
        fly(closeView(port), bounce ? 620 : 520, bounce);
    }

    function openCargoes(port) {
        if (!port?.hasCargo || port.code !== closePort || opening) return;
        const camera = {view: readCamera(), history};
        stop();
        opening = true;
        positionTip();
        setTriggerValue("port", {code: port.code, camera});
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

    function nearestGeographicPort() {
        // Great-circle distance still works when there are no beacons on screen.
        const [lat, lon] = centerCoordinates();
        const axis = globeVector(lon * globeRadians, lat * globeRadians);
        let nearest, best = -Infinity;
        for (const port of ports) {
            const alignment = globeDot(port.vector, axis);
            if (alignment > best) { best = alignment; nearest = port; }
        }
        return nearest;
    }

    function scheduleMagnet() {
        clearTimeout(magnetTimer);
        magnetTimer = setTimeout(() => {
            wheelGroup = false;
            if (gesture || animation) return;
            const port = nearestGeographicPort();
            if (!port) return;
            centered = port.code;
            if (closePort && closePort !== centered) {
                infoPort = null;
                closePort = selected = null;
            }
            fly(centerTarget(port, zoom, offsetRatio), 270, false);
        }, 75);
    }

    for (const button of root.querySelectorAll("[data-port-step]")) {
        button.disabled = orderedPorts.length < 2;
        listen(button, "click", () => {
            const anchor = byCode(centered) || nearestGeographicPort();
            const direction = Number(button.dataset.portStep);
            const index = anchor ? orderedPorts.indexOf(anchor) : (direction > 0 ? -1 : 0);
            preview(orderedPorts[(index + direction + orderedPorts.length) % orderedPorts.length], true);
        });
    }
    if (recenter) listen(recenter, "click", () => {
        const port = byCode(centered) || nearestGeographicPort();
        if (port) preview(port);
        else fly(wideView(), 340, false);
    });
    function goBack(explicit = false) {
        const view = history.pop();
        stop();
        opening = wheelGroup = false;
        if (view) {
            hot?.button.classList.remove("is-hot");
            hot = null;
            restore(view);
            draw();
            return true;
        }
        if (data.canGoBack || (explicit && (routeMode || serverPort || data.selected))) {
            setTriggerValue("back", true);
            return true;
        }
        return false;
    }
    if (back) listen(back, "click", () => goBack(true));

    function magnify(factor, wheel = false) {
        remember(wheel);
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
            remember(true);
            stop();
            interacted = true;
            longitude += clamp(e.deltaX, -180, 180) / radius;
            draw();
            scheduleMagnet();
        } else magnify(Math.exp(-clamp(e.deltaY, -180, 180) * .002), true);
    }, {passive: false});
    for (const button of root.querySelectorAll("[data-zoom]")) {
        listen(button, "click", () => magnify(button.dataset.zoom === "out" ? zoomOutStep : 1 / zoomOutStep));
    }
    listen(root, "keydown", e => {
        if (e.target !== root) return;
        const delta = {ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1]}[e.key];
        if (!delta) return;
        e.preventDefault();
        remember(e.repeat);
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
        if (!gesture.dragged) remember();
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
        else if (!animation) scheduleMagnet();
    }
    listen(root, "pointerup", endGesture);
    listen(root, "pointercancel", endGesture);
    listen(root, "lostpointercapture", endGesture);
    listen(root, "pointerleave", () => { if (!gesture && !animation) highlight(null); });
    listen(document, "keydown", e => {
        if (e.key !== "Escape" || e.defaultPrevented || e.repeat) return;
        if (helpVisible()) {
            dismissHelp();
        } else {
            const path = e.composedPath?.() || [e.target];
            if (path.some(el => el.matches?.("input, textarea, select, [contenteditable=true], [role=combobox], [role=dialog], dialog"))) return;
            if (!goBack()) return;
        }
        e.preventDefault();
        e.stopPropagation();
    });
    draw();
    function loadImage(src) {
        return new Promise(resolve => {
            const image = new Image();
            image.addEventListener("load", () => resolve(image), {once: true});
            image.addEventListener("error", () => resolve(null), {once: true});
            image.src = src;
        });
    }
    let cancelled = false;
    Promise.all([loadImage(clayElevationSource), typeof clayCoastSource === "string" ? loadImage(clayCoastSource) : null])
    .then(([image, coast]) => {
        if (cancelled) return;
        if (image || coast) {
            terrain = clayTerrain(data.countries, image, coast);
            if (centered && !animation && !gesture) {
                const port = byCode(centered);
                if (port) ({longitude, latitude, offsetRatio} = centerTarget(port, zoom, offsetRatio));
            }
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
    listen(reducedMotion, "change", draw);
    return () => {
        cancelled = true;
        stop();
        observer.disconnect();
        controller.abort();
        webgl?.destroy();
        fallback.destroy();
        root.classList.remove("has-webgl");
    };
}
