const globeRadians = Math.PI / 180;
const portViewPitchDegrees = 55;
const portViewOffset = Math.sin(portViewPitchDegrees * globeRadians);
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

const vesselHalfLength = 3.5;
const vesselHalfWidth = 1.5;
const vesselTravel = .47 * globeRadians;
const vesselTracksByWater = new WeakMap();

function globeVesselTracks(openWater) {
    const cached = vesselTracksByWater.get(openWater);
    if (cached) return cached;
    const tracks = [];
    let state = 9271;
    const random = () => (state = (Math.imul(1664525, state) + 1013904223) >>> 0) / 4294967296;
    for (let latitude = -72; latitude <= 72; latitude += 2) {
        const columns = Math.round(180 * Math.cos(latitude * globeRadians));
        for (let column = 0; column < columns; column++) {
            const lon = (2 * (column + random()) / columns - 1) * Math.PI;
            const lat = (latitude + (random() - .5) * 1.6) * globeRadians;
            if (!openWater(lon, lat, vesselTravel)) continue;
            const bearing = random() * 2 * Math.PI;
            const east = [-Math.sin(lon), Math.cos(lon), 0];
            const north = [-Math.sin(lat) * Math.cos(lon), -Math.sin(lat) * Math.sin(lon), Math.cos(lat)];
            const tangent = east.map((value, index) => value * Math.cos(bearing) + north[index] * Math.sin(bearing));
            tracks.push({lon, lat, tangent, anchor: globeVector(lon, lat), phase: random() * 2 * Math.PI,
                         speed: .00013 + random() * .0001, order: random()});
        }
    }
    tracks.sort((a, b) => a.order - b.order);
    vesselTracksByWater.set(openWater, tracks);
    return tracks;
}

function globeVesselView({openWater, reliefWater}, project, {width, height, radius, offset, relief}) {
    if (!openWater) return [];
    const centerX = width / 2, centerY = height / 2 + offset;
    const travel = 2 * Math.sin(vesselTravel / 2);
    const halfLength = Math.min(vesselHalfLength, radius * .065);
    const halfWidth = halfLength * vesselHalfWidth / vesselHalfLength;
    const footprint = (Math.hypot(halfLength, halfWidth) + 1) / radius;
    const viewportMargin = radius * (travel + footprint);
    const terrainTiers = relief > .015 && reliefWater.length ? reliefWater : [{height: .0016, clear: null}];
    const visible = [];
    for (const {lon, lat, anchor, tangent, phase, speed} of globeVesselTracks(openWater)) {
        const [x, y, depth] = project(anchor);
        const px = centerX + x * radius, py = centerY - y * radius;
        if (depth <= travel || px < -viewportMargin || px > width + viewportMargin ||
            py < -viewportMargin || py > height + viewportMargin) continue;
        if (visible.some(vessel => Math.hypot(vessel.px - px, vessel.py - py) < 46 + 2 * radius * travel)) continue;
        const rho = Math.hypot(x, y);
        // Include the entire track, rectangle, and any terrain columns that could project over them.
        const surfaceSpan = travel + footprint;
        const hasClearance = terrainTiers.every(({height, clear}) => {
            const terrainSpan = relief > .015 ? height * relief * (rho + surfaceSpan) + 2 * clayFootprint : 0;
            const span = surfaceSpan + terrainSpan;
            if (rho + span >= 1) return false;
            return (clear || openWater)(lon, lat, span / Math.sqrt(1 - (rho + span) ** 2));
        });
        if (!hasClearance) continue;
        const [dx, dy] = project(tangent);
        visible.push({x, y, dx, dy, px, py, phase, speed, halfLength, halfWidth});
    }
    return visible;
}

function countryLandSpans(polygon, latitude) {
    const cuts = [];
    for (const ring of polygon) {
        for (let i = 1; i < ring.length; i++) {
            const [x1, y1] = ring[i - 1], [x2, y2] = ring[i];
            if ((y1 > latitude) === (y2 > latitude)) continue;
            cuts.push(x1 + (x2 - x1) * (latitude - y1) / (y2 - y1));
        }
    }
    cuts.sort((a, b) => a - b);
    return cuts.filter((_, i) => i % 2 === 0).map((left, i) => [left, cuts[2 * i + 1]]);
}

function countryLabelAnchors(features) {
    const anchor = (lon, lat, area) => ({point: globeVector(lon * globeRadians, lat * globeRadians),
        u: lon / 360 + .5, v: .5 - lat / 180, area});
    return features.flatMap(({properties, geometry}) => {
        const {NAME: name, LABEL_X: lon, LABEL_Y: lat} = properties || {};
        if (!name || !geometry) return [];
        const polygons = geometry.type === "Polygon" ? [geometry.coordinates] : geometry.coordinates;
        const parts = polygons.map(polygon => {
            const outline = polygon[0];
            const latitudes = outline.map(([, y]) => y);
            const south = Math.min(...latitudes), north = Math.max(...latitudes);
            const area = Math.abs(outline.slice(1).reduce((sum, [x, y], i) =>
                sum + outline[i][0] * y - x * outline[i][1], 0)) * .5 * Math.cos((south + north) * .5 * globeRadians);
            return {polygon, south, north, area};
        }).sort((a, b) => b.area - a.area);
        let primary;
        const regional = [];
        const main = Number.isFinite(lon) && Number.isFinite(lat) && parts.find(({polygon}) =>
            countryLandSpans(polygon, lat).some(([left, right]) => lon > left && lon < right));
        if (main) primary = anchor(lon, lat, main.area);
        const visibleLand = [];
        for (const part of parts) {
            const {polygon, south, north, area} = part;
            if (area >= 5) {
                const samples = [];
                const rows = Math.ceil((north - south) / 2);
                for (let row = 0; row < rows; row++) {
                    const y = south + (north - south) * (row + .5) / rows;
                    for (const [left, right] of countryLandSpans(polygon, y)) {
                        const columns = Math.ceil((right - left) * Math.cos(y * globeRadians) / 2);
                        for (let column = 0; column < columns; column++) {
                            samples.push(anchor(left + (right - left) * (column + .5) / columns, y, area));
                        }
                    }
                }
                visibleLand.push(samples);
            }
            if (part === main) continue;
            if (area < .2 && primary) continue;
            // Label other land components at an interior center. A geographic
            // mean across separate polygons could put the anchor out at sea.
            let best, bestScore = 0;
            for (let row = 1; row <= 9; row++) {
                const y = south + (north - south) * row / 10;
                for (const [left, right] of countryLandSpans(polygon, y)) {
                    const score = (right - left) * Math.cos(y * globeRadians) * (1 - Math.abs(row - 5) / 5);
                    if (score <= bestScore) continue;
                    best = anchor((left + right) / 2, y, area);
                    bestScore = score;
                }
            }
            if (!best) continue;
            if (!primary) primary = best;
            else regional.push(best);
        }
        const area = parts.reduce((sum, part) => sum + part.area, 0);
        return primary ? [{name, primary, regional, visibleLand, area}] : [];
    }).sort((a, b) => b.area - a.area);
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
    const middleLat = Math.atan2(facing[2], Math.hypot(facing[0], facing[1]));
    const visible = points.filter(point => globeDot(point, facing) >= 0);
    const inset = Math.min(28, width / 8, height / 8);
    // Fit the visible legs in the oblique port view. Keep the entire route
    // on the near hemisphere whenever the original route framing permits it.
    let best;
    for (let degrees = 0; degrees <= portViewPitchDegrees; degrees += 5) {
        const latitude = Math.max(-Math.PI / 2, middleLat - degrees * globeRadians);
        const project = globeProjection(longitude, latitude);
        let extentX = 0, extentY = 0, clipped = false;
        for (const point of visible) {
            const [x, y, depth] = project(point);
            if (depth < -1e-8) { clipped = true; break; }
            extentX = Math.max(extentX, Math.abs(x));
            extentY = Math.max(extentY, Math.abs(y - portViewOffset));
        }
        if (clipped) continue;
        const radius = Math.min(width * .85, (width / 2 - inset) / extentX, (height / 2 - inset) / extentY);
        const zoom = radius / (width / 2);
        if (!best || zoom > best.zoom) best = {longitude, latitude, zoom, offsetRatio: portViewOffset};
    }
    return best;
}

function neighborStep(ports, anchor, trail, direction) {
    // The east component of the bearing has the same sign as screen X on
    // this north-up globe, including across the international date line.
    const east = [-anchor.vector[1], anchor.vector[0], 0];
    const onSide = port => direction * globeDot(east, port.vector) > 1e-12;
    let path = trail.includes(anchor.code) ? trail : [anchor.code];
    const nextCode = path[path.indexOf(anchor.code) + direction];
    const known = ports.find(port => port.code === nextCode && onSide(port));
    if (known) return {port: known, path};
    // A restored trail from an older map can contain a hop on the wrong side.
    if (nextCode) path = [anchor.code];
    const candidates = ports.filter(onSide).sort((a, b) =>
        globeDot(anchor.vector, b.vector) - globeDot(anchor.vector, a.vector) || a.code.localeCompare(b.code));
    const nearest = candidates.find(port => !path.includes(port.code)) || candidates[0];
    if (nearest && path.includes(nearest.code)) path = [anchor.code];
    return nearest ? {port: nearest, path: direction > 0 ? [...path, nearest.code] : [nearest.code, ...path]} : null;
}

function drawGlobeRoutes(canvas, context, routes, project, width, height, radius, centerY, closeUp, colors = {}) {
    const segments = [];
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
        const padding = style.width / 2 + (closeUp && kind === "laden" ? 6 : 2);
        context.beginPath();
        for (const route of routes) {
            if (route.kind !== kind) continue;
            let x0, y0;
            function moveTo(x, y) {
                context.moveTo(x, y);
                x0 = x;
                y0 = y;
            }
            function lineTo(x, y) {
                context.lineTo(x, y);
                segments.push({x: x0, y: y0, dx: x - x0, dy: y - y0, padding,
                    left: Math.min(x, x0), right: Math.max(x, x0), top: Math.min(y, y0), bottom: Math.max(y, y0)});
                x0 = x;
                y0 = y;
            }
            let previous = project(route.points[0]);
            if (previous[2] >= 0) moveTo(width / 2 + radius * previous[0], centerY - radius * previous[1]);
            for (const point of route.points.slice(1)) {
                const current = project(point);
                if ((previous[2] >= 0) !== (current[2] >= 0)) {
                    // Intersect the projected segment with the horizon and
                    // normalize back to the exact silhouette of the globe.
                    const fraction = previous[2] / (previous[2] - current[2]);
                    const x = previous[0] + (current[0] - previous[0]) * fraction;
                    const y = previous[1] + (current[1] - previous[1]) * fraction;
                    const scale = radius / Math.hypot(x, y);
                    if (previous[2] >= 0) lineTo(width / 2 + scale * x, centerY - scale * y);
                    else moveTo(width / 2 + scale * x, centerY - scale * y);
                }
                if (current[2] >= 0) lineTo(width / 2 + radius * current[0], centerY - radius * current[1]);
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
            context.strokeStyle = colors.laden || "#ffbcdf";
            context.lineWidth = style.width;
            context.stroke();
            continue;
        }
        context.lineWidth = style.width + 2;
        context.strokeStyle = "#f6efe1";
        context.stroke();
        context.lineWidth = style.width;
        context.strokeStyle = colors[kind] || style.color;
        context.stroke();
    }
    context.restore();
    return segments;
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
    const vesselCanvas = root.querySelector(".decorative-vessels");
    const vesselContext = vesselCanvas?.getContext("2d");
    let routeSegments = [];
    const labelCanvas = root.querySelector(".map-labels");
    const labelContext = labelCanvas?.getContext("2d");
    const labelObstacles = root.querySelectorAll("[data-globe-control], .globe-readout, .globe-help-tooltip, .port-tip, .globe-vessel-note");
    const routes = (data.legs || []).map(({from, to, kind}) => ({kind, points: sampleGlobeArc(from, to)}));
    const routeMode = routes.length > 0;
    const resultsMode = routeMode || Boolean(data.showingResults);
    const zoomOutStep = .8;
    let longitude = 82 * globeRadians, latitude = 12 * globeRadians, zoom = routeMode ? 1 : zoomOutStep, offsetRatio = 0;
    const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
    let vesselView, visibleVessels = [], vesselFrame, vesselTime = 0, vesselTick, vesselOnScreen = false;
    let cancelled = false;
    const layout = JSON.stringify([data.focusVessel, data.legs]);
    const serverPort = data.focusPort || null;
    // The map is remounted in a different Streamlit panel when a cargo is opened.
    // Keep the camera for server-side navigation initiated by the adjacent search list.
    const cacheKey = Symbol.for("kingfish.voyages.mapViews");
    const stages = document[cacheKey] ??= new Map();
    const previous = data.stage ? stages.get(data.stage) : parentElement.clayView;
    let width, height, radius, hot, gesture, animation, destination;
    let interacted = false;
    let selected = serverPort || data.selected, closePort = serverPort, centered;
    let routeFit, revealRoute = routeMode && Boolean(closePort);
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
    const stepButtons = root.querySelectorAll("[data-port-step]");
    let stepAnchor, stepTrail;
    const portSteps = new Map();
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
    let neighborTrail = [];
    const countries = countryLabelAnchors(data.countries.features);
    const labelElevations = new WeakMap();
    const byCode = code => ports.find(port => port.code === code);
    infoPort = byCode(closePort);
    const helpVisible = () => help && getComputedStyle(help).visibility === "visible";
    function refreshLabels() {
        if (radius) drawMapLabels(globeProjection(longitude, latitude), height / 2 + radius * offsetRatio);
    }
    function dismissHelp() {
        toolbar?.removeAttribute("data-help-open");
        toolbar?.setAttribute("data-help-dismissed", "");
        refreshLabels();
    }
    if (helpButton && toolbar && help) {
        for (const event of ["pointerenter", "focus"]) {
            listen(helpButton, event, () => {
                toolbar.removeAttribute("data-help-dismissed");
                refreshLabels();
            });
        }
        listen(toolbar, "pointerleave", refreshLabels);
        listen(toolbar, "focusout", refreshLabels);
        listen(helpButton, "click", () => {
            if (toolbar.hasAttribute("data-help-open")) dismissHelp();
            else {
                toolbar.removeAttribute("data-help-dismissed");
                toolbar.setAttribute("data-help-open", "");
                refreshLabels();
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
            if (radius) {
                drawPorts();
                return;
            }
        }
        positionTip();
        refreshLabels();
    }
    function positionTip() {
        const port = hot || infoPort;
        tip.hidden = !port?.visible;
        if (tip.hidden) return;
        const canOpen = Boolean(!resultsMode && port.hasCargo && port.code === closePort && !opening);
        if (openButton) openButton.hidden = !canOpen;
        if (tipPort !== port || tip.dataset.canOpen !== String(canOpen)) {
            tip.dataset.canOpen = String(canOpen);
            tipPort = port;
            tipName.textContent = port.name;
            tipLocation.textContent = port.country + " · " + port.code;
            const cargoHint = resultsMode ? "" : canOpen ? "Click the beacon again to view cargoes." :
                port.hasCargo ? "Open loading cargo available" : "No open cargoes load here";
            tipDetails.textContent = [cargoHint, port.detail].filter(Boolean).join("\n");
            tipDetails.hidden = !tipDetails.textContent;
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
                centered, relief: reliefAt(radius)};
    }

    function paintVessels() {
        const {width, height, radius, offset} = vesselView;
        const ratio = Math.min(2, window.devicePixelRatio || 1);
        const physicalWidth = Math.round(width * ratio), physicalHeight = Math.round(height * ratio);
        if (vesselCanvas.width !== physicalWidth || vesselCanvas.height !== physicalHeight) {
            vesselCanvas.width = physicalWidth;
            vesselCanvas.height = physicalHeight;
        }
        vesselContext.setTransform(ratio, 0, 0, ratio, 0, 0);
        vesselContext.clearRect(0, 0, width, height);
        vesselContext.fillStyle = "#f68939";
        for (const {x, y, dx, dy, phase, speed, halfLength, halfWidth} of visibleVessels) {
            const distance = vesselTravel * Math.sin(phase + vesselTime * speed);
            const along = Math.sin(distance), across = Math.cos(distance);
            const px = width / 2 + radius * (x * across + dx * along);
            const py = height / 2 + offset - radius * (y * across + dy * along);
            const heading = Math.atan2(y * along - dy * across, dx * across - x * along);
            vesselContext.save();
            vesselContext.translate(px, py);
            vesselContext.rotate(heading);
            vesselContext.fillRect(-halfLength, -halfWidth, 2 * halfLength, 2 * halfWidth);
            vesselContext.restore();
        }
    }

    function syncVesselMotion() {
        if (!vesselContext || cancelled || reducedMotion.matches || document.hidden || !vesselOnScreen || !visibleVessels.length) {
            cancelAnimationFrame(vesselFrame);
            vesselFrame = vesselTick = undefined;
        } else if (vesselFrame === undefined) vesselFrame = requestAnimationFrame(moveVessels);
    }

    function moveVessels(now) {
        vesselFrame = undefined;
        vesselTick ??= now;
        const elapsed = now - vesselTick;
        if (elapsed >= 32) {
            vesselTime += Math.min(elapsed, 64);
            vesselTick = now;
            paintVessels();
        }
        syncVesselMotion();
    }

    function updateVessels(project) {
        if (!vesselContext) return;
        const view = surfaceView();
        const key = [terrain, width, height, radius, longitude, latitude, view.offset, view.relief];
        if (!key.every((value, index) => vesselView?.key[index] === value)) {
            vesselView = {...view, key};
            visibleVessels = globeVesselView(terrain, project, view);
        }
        paintVessels();
        syncVesselMotion();
    }

    function readCamera() {
        const pose = destination || {longitude, latitude, zoom, offsetRatio};
        return {longitude: pose.longitude, latitude: pose.latitude, offsetRatio: pose.offsetRatio,
                scale: pose.zoom * baseRadius() / width, selected, closePort, centered, info: infoPort?.code, neighborTrail, revealRoute};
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
        selected = view.selected || serverPort || data.selected;
        closePort = view.closePort;
        revealRoute = routeMode && (view.revealRoute ?? Boolean(closePort));
        neighborTrail = view.neighborTrail || [];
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
        if (resized && routeMode) routeFit = globeRouteView(routes, width, height);
        if (initial) {
            restore(initial);
            initial = null;
        } else if (!interacted && resized) {
            const focused = byCode(closePort) || (!routeMode && byCode(selected)) ||
                (!resultsMode && (byCode(data.initialPort) || ports.find(port => port.hasCargo) || ports[0]));
            if (focused) {
                centered = selected = focused.code;
                // The opening search suggestion is a camera target. Clicking it
                // still previews the port before the next click opens its cargo.
                closePort = serverPort || data.selected ? focused.code : null;
                infoPort = focused;
                ({longitude, latitude, zoom, offsetRatio} = closeView(focused));
            }
            else if (routeMode) {
                ({longitude, latitude, zoom, offsetRatio} = routeFit);
                centered = null;
            }
            else ({longitude, latitude, offsetRatio, zoom} = wideView());
        }
        if (resized && !gesture && !animation && (!resultsMode || !interacted)) {
            const target = byCode(centered || closePort) || (!resultsMode && nearestGeographicPort());
            if (target) {
                centered = target.code;
                ({longitude, latitude, offsetRatio} = centerTarget(target, zoom, offsetRatio));
            }
        }
        radius = baseRadius() * zoom;
        if (recenter) recenter.disabled = !byCode(selected);
        const anchor = byCode(centered) || nearestGeographicPort();
        if (anchor !== stepAnchor || neighborTrail !== stepTrail) {
            stepAnchor = anchor;
            stepTrail = neighborTrail;
            for (const button of stepButtons) {
                const step = anchor && neighborStep(ports, anchor, neighborTrail, Number(button.dataset.portStep));
                portSteps.set(button, step);
                button.disabled = !step;
            }
        }
        const offset = radius * offsetRatio;
        const project = globeProjection(longitude, latitude);
        const centerY = height / 2 + offset;
        if (routeMode && routeContext) {
            routeSegments = drawGlobeRoutes(routeCanvas, routeContext, routes, project, width, height, radius, centerY,
                                            Boolean(closePort), data.routeColors);
        }
        if (readout) {
            const [lat, lon] = centerCoordinates();
            latReadout.textContent = Math.abs(lat).toFixed(2) + "° " + (lat < 0 ? "S" : "N");
            lonReadout.textContent = Math.abs(lon).toFixed(2) + "° " + (lon < 0 ? "W" : "E");
            zoomReadout.textContent = (radius / wideRadius()).toFixed(1) + "×";
            readout.hidden = false;
        }
        drawPorts();
        updateVessels(project);
        parentElement.clayView = root.clayView = {layout, serverPort, serverSelected: data.selected, resumeKey,
            selected, closePort, centered, longitude, latitude, zoom, offsetRatio, interacted, view: readCamera(), history};
        if (data.stage) {
            stages.delete(data.stage);
            stages.set(data.stage, root.clayView);
            if (stages.size > 25) stages.delete(stages.keys().next().value);
        }
    }

    function drawMapLabels(project, centerY) {
        const ctx = labelContext;
        if (!ctx) return;
        const ratio = Math.min(window.devicePixelRatio || 1, 2);
        const bw = Math.round(width * ratio), bh = Math.round(height * ratio);
        if (labelCanvas.width !== bw || labelCanvas.height !== bh) {
            labelCanvas.width = bw;
            labelCanvas.height = bh;
        }
        ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
        ctx.clearRect(0, 0, width, height);
        const relief = reliefAt(radius);
        ctx.save();
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.font = "500 12px system-ui, sans-serif";
        ctx.shadowColor = "#101923";
        ctx.shadowBlur = 4;
        const occupied = ports.filter(p => p.visible).map(p => [
            Math.min(p.x, p.baseX) - p.beaconRadius - 3, Math.max(p.x, p.baseX) + p.beaconRadius + 3,
            Math.min(p.y, p.baseY) - p.beaconRadius - 3, Math.max(p.y, p.baseY) + p.beaconRadius + 3,
        ]);
        const frame = root.getBoundingClientRect();
        for (const obstacle of labelObstacles) {
            if (obstacle.closest("[hidden]") || getComputedStyle(obstacle).visibility === "hidden") continue;
            const bounds = obstacle.getBoundingClientRect();
            if (!bounds.width || !bounds.height) continue;
            occupied.push([bounds.left - frame.left - 4, bounds.right - frame.left + 4,
                           bounds.top - frame.top - 4, bounds.bottom - frame.top + 4]);
        }
        function fits(x, y, halfWidth, halfHeight) {
            return x - halfWidth >= 3 && x + halfWidth <= width - 3 &&
                y - halfHeight >= 1 && y + halfHeight <= height - 1 &&
                !occupied.some(([l, r, t, b]) =>
                    x - halfWidth < r && x + halfWidth > l && y - halfHeight < b && y + halfHeight > t);
        }
        function label(name, x, y, halfWidth, halfHeight) {
            ctx.fillText(name, x, y);
            occupied.push([x - halfWidth, x + halfWidth, y - halfHeight, y + halfHeight]);
        }

        if (!routeMode && relief < .95) {
            ctx.fillStyle = "#d0d3d5";
            ctx.globalAlpha = (1 - relief) * .86;
            for (const port of ports) {
                if (!port.visible) continue;
                const half = ctx.measureText(port.name).width / 2 + 4;
                const gap = half + port.beaconRadius + 7;
                const y = (port.y + port.baseY) / 2;
                const right = Math.max(port.x, port.baseX) + gap;
                const left = Math.min(port.x, port.baseX) - gap;
                if (fits(right, y, half, 8)) label(port.name, right, y, half, 8);
                else if (fits(left, y, half, 8)) label(port.name, left, y, half, 8);
            }
        }
        const countryFontSize = 36;
        const countryHalfHeight = countryFontSize / 2 + 4;
        ctx.font = `500 ${countryFontSize}px system-ui, sans-serif`;
        ctx.fillStyle = "#fff";
        ctx.globalAlpha = .76;
        function fitsCountry(x, y, half) {
            return fits(x, y, half, countryHalfHeight) &&
                Math.hypot(Math.abs(x - width / 2) + half, Math.abs(y - centerY) + countryHalfHeight) <= radius - 2 &&
                !routeSegments.some(segment => {
                    const paddingX = half + segment.padding, paddingY = countryHalfHeight + segment.padding;
                    if (x + paddingX < segment.left || x - paddingX > segment.right ||
                        y + paddingY < segment.top || y - paddingY > segment.bottom) return false;
                    // The line normal also separates a diagonal segment from a rectangle.
                    const distance = Math.abs((x - segment.x) * segment.dy - (y - segment.y) * segment.dx);
                    return distance <= paddingX * Math.abs(segment.dy) + paddingY * Math.abs(segment.dx);
                });
        }
        function locate(anchor) {
            const [dx, dy, depth] = project(anchor.point);
            const flatY = centerY - dy * radius;
            if (depth <= .12 || Math.abs(dx * radius) > width / 2 ||
                (flatY < 0 && dy > 0) || (flatY > height && dy < 0)) return null;
            let r = radius;
            if (relief > 0) {
                let elevation = labelElevations.get(anchor);
                if (elevation?.terrain !== terrain) {
                    elevation = {terrain, rise: terrain.radiusAt(anchor.u, anchor.v, 1) - 1};
                    labelElevations.set(anchor, elevation);
                }
                r *= 1 + elevation.rise * relief;
            }
            const x = width / 2 + dx * r, y = centerY - dy * r;
            return x >= 0 && x <= width && y >= 0 && y <= height ? {x, y, depth} : null;
        }
        function landCenter(components, half) {
            let best, bestArea = 0;
            for (const points of components) {
                const visible = points.map(locate).filter(Boolean);
                if (visible.length < 3) continue;
                let area = 0, x = 0, y = 0;
                for (const point of visible) {
                    area += point.depth;
                    x += point.x * point.depth;
                    y += point.y * point.depth;
                }
                // The view may crop the national center out of a port close-up.
                // Keep the replacement over a substantial visible land area.
                if (area <= bestArea || area < 1.2) continue;
                x /= area;
                y /= area;
                let nearest, distance = Infinity;
                for (const candidate of visible) {
                    if (!fitsCountry(candidate.x, candidate.y, half)) continue;
                    const d = (candidate.x - x) ** 2 + (candidate.y - y) ** 2;
                    if (d >= distance || d > (Math.min(width, height) / 4) ** 2) continue;
                    nearest = candidate;
                    distance = d;
                }
                if (nearest) {
                    best = nearest;
                    bestArea = area;
                }
            }
            return best;
        }
        const closeUp = relief > .35;
        const areaScale = (radius * globeRadians) ** 2;
        let hasCountryLabel = false;
        for (const {name, primary, regional, visibleLand} of countries) {
            const half = ctx.measureText(name).width / 2 + 4;
            function findAnchor(anchor) {
                const point = locate(anchor);
                return point && anchor.area * areaScale * point.depth >= Math.max(18, half * 1.5) &&
                    fitsCountry(point.x, point.y, half) ? point : null;
            }
            let position = findAnchor(primary);
            if (!position) {
                let distance = Infinity;
                for (const candidate of regional) {
                    const next = findAnchor(candidate);
                    if (!next) continue;
                    const nextDistance = (next.x - width / 2) ** 2 + (next.y - height / 2) ** 2;
                    if (nextDistance >= distance) continue;
                    position = next;
                    distance = nextDistance;
                }
            }
            if (!position && closeUp) position = landCenter(visibleLand, half);
            if (!position) continue;
            label(name, position.x, position.y, half, countryHalfHeight);
            hasCountryLabel = true;
        }
        // A narrow overview can crop every named land center out of the card.
        if (!closeUp && !hasCountryLabel) {
            for (const {name, visibleLand} of countries) {
                const half = ctx.measureText(name).width / 2 + 4;
                const position = landCenter(visibleLand, half);
                if (!position) continue;
                label(name, position.x, position.y, half, countryHalfHeight);
                break;
            }
        }
        ctx.restore();
    }

    function drawPorts() {
        const view = surfaceView();
        surface.draw(view);
        const project = globeProjection(longitude, latitude);
        const centerY = height / 2 + view.offset;
        for (const port of ports) {
            const style = clayBeaconStyle(port, view, routeMode, data.routeColors);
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
                button.style.setProperty("--beacon-paint", style.paint);
                button.classList.toggle("route-pin", style.hasRouteRoles);
                button.classList.toggle("is-centered", port.code === centered);
            }
            port.button.setAttribute("aria-pressed", String(port.code === closePort));
        }
        positionTip();
        drawMapLabels(project, centerY);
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
    }

    function portRadius(port, relief = reliefAt(radius)) {
        return terrain.radiusAt(port.lon / (2 * Math.PI) + .5, .5 - port.lat / Math.PI, relief);
    }

    function centerTarget(port, atZoom, desiredOffset) {
        const r = baseRadius() * atZoom;
        const style = clayBeaconStyle(port, {centered: port.code}, routeMode, data.routeColors);
        const midRadius = portRadius(port, reliefAt(r)) + (.35 + style.height / 2) / r;
        const tilt = clamp(Math.asin(clamp(desiredOffset / midRadius, -.985, .985)),
                           port.lat - Math.PI / 2, port.lat + Math.PI / 2);
        return {longitude: port.lon, latitude: port.lat - tilt, offsetRatio: midRadius * Math.sin(tilt), zoom: atZoom};
    }

    function closeView(port) {
        const atZoom = width * 2.85 / baseRadius();
        return centerTarget(port, atZoom, portViewOffset);
    }
    function fly(target, milliseconds, bounce, finished) {
        stop();
        destination = target;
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
            else { animation = destination = undefined; finished?.(); }
        }
        frame(start);
    }

    function preview(port, bounce = false, path = []) {
        if (!port || opening) return;
        remember();
        neighborTrail = path;
        revealRoute = routeMode;
        interacted = true;
        centered = selected = closePort = port.code;
        infoPort = port;
        highlight(null);
        fly(closeView(port), bounce ? 620 : 520, bounce);
    }

    function openCargoes(port) {
        if (resultsMode || !port?.hasCargo || port.code !== closePort || opening) return;
        const camera = {view: readCamera(), history};
        stop();
        opening = true;
        positionTip();
        refreshLabels();
        setTriggerValue("port", {code: port.code, camera});
    }

    function activate(port) {
        if (!resultsMode && port.hasCargo && port.code === closePort) openCargoes(port);
        else preview(port);
    }
    if (openButton) listen(openButton, "click", () => openCargoes(tipPort));
    function nearbyMagnet(projection) {
        let port, distance = Infinity;
        for (const candidate of ports) {
            if (resultsMode && candidate.code !== selected && candidate.code !== data.selected &&
                candidate.code !== serverPort && !candidate.routeRoles?.length) continue;
            const [x, y, depth] = projection(candidate.vector);
            if (depth <= .05) continue;
            const style = clayBeaconStyle(candidate, {centered: candidate.code}, routeMode, data.routeColors);
            const midRadius = radius * portRadius(candidate) + .35 + style.height / 2;
            const d = Math.hypot(x * midRadius, y * midRadius - radius * offsetRatio);
            if (d < distance) { port = candidate; distance = d; }
        }
        const reach = Math.min(160, Math.min(width, height) * .26, resultsMode ? radius * .33 : Infinity);
        return {port: distance < reach ? port : null, distance, reach};
    }

    function nearestGeographicPort(lat, lon) {
        // Great-circle distance still works when there are no beacons on screen.
        if (lat == null) [lat, lon] = centerCoordinates();
        const axis = globeVector(lon * globeRadians, lat * globeRadians);
        let nearest, best = -Infinity;
        for (const port of ports) {
            const alignment = globeDot(port.vector, axis);
            if (alignment > best) { best = alignment; nearest = port; }
        }
        return nearest;
    }

    function scheduleMagnet(snap = true) {
        clearTimeout(magnetTimer);
        magnetTimer = setTimeout(() => {
            wheelGroup = false;
            if (!snap || gesture || animation) return;
            const port = resultsMode ? nearbyMagnet(globeProjection(longitude, latitude)).port : nearestGeographicPort();
            if (!port) return;
            centered = port.code;
            if (closePort && closePort !== centered) {
                infoPort = null;
                closePort = null;
            }
            fly(centerTarget(port, zoom, offsetRatio), 270, false);
        }, 75);
    }

    for (const button of stepButtons) {
        listen(button, "click", () => {
            const step = portSteps.get(button);
            if (step) preview(step.port, true, step.path);
        });
    }
    if (recenter) listen(recenter, "click", () => {
        const port = byCode(selected);
        if (!port || opening) return;
        if (!resultsMode) { preview(port); return; }
        remember();
        interacted = true;
        revealRoute = routeMode;
        centered = port.code;
        infoPort = port;
        highlight(null);
        fly(centerTarget(port, zoom, portViewOffset), 340, false);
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

    function releaseRouteCamera(panning = true) {
        if (resultsMode) {
            // A gesture releases the camera, but the chosen port remains the recenter target.
            if (panning) revealRoute = false;
            centered = closePort = null;
            hot?.button.classList.remove("is-hot");
            hot = infoPort = null;
        }
    }
    function magnify(factor, wheel = false) {
        const floor = resultsMode ? Math.min(.08, .08 * Math.min(width, height) / baseRadius()) : .35;
        const nextZoom = clamp(zoom * factor, Math.min(floor, zoom), 14);
        if (nextZoom === zoom) return;
        remember(wheel);
        stop();
        releaseRouteCamera(false);
        interacted = true;
        // When backing out of a port close-up, bring distant legs over the
        // horizon as the route reaches its fitted scale. Panning opts out.
        const fitting = revealRoute && nextZoom < zoom && nextZoom < routeFit.zoom * 2;
        if (fitting) {
            const blend = clamp((zoom - nextZoom) / Math.max(zoom - routeFit.zoom, 1e-8), 0, 1);
            longitude += Math.atan2(Math.sin(routeFit.longitude - longitude), Math.cos(routeFit.longitude - longitude)) * blend;
            latitude += (routeFit.latitude - latitude) * blend;
            offsetRatio += (routeFit.offsetRatio - offsetRatio) * blend;
            if (blend === 1) revealRoute = false;
        }
        zoom = nextZoom;
        draw();
        scheduleMagnet(!fitting);
    }
    listen(root, "wheel", e => {
        if (isControl(e.target)) return;
        e.preventDefault();
        if (Math.abs(e.deltaX) > Math.abs(e.deltaY) && !e.ctrlKey) {
            remember(true);
            stop();
            releaseRouteCamera();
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
        releaseRouteCamera();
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
        releaseRouteCamera();
        interacted = true;
        gesture.dragged = true;
        root.classList.add("dragging");
        highlight(null);
        longitude = gesture.lon - dx / radius;
        latitude = clamp(gesture.lat + dy / radius, -Math.PI / 2, Math.PI / 2);
        // Compute from the unsnapped pointer position so the globe stays easy to drag away.
        const {port, distance, reach} = nearbyMagnet(globeProjection(longitude, latitude));
        if (port) {
            const pull = .50 * (1 - distance / reach) ** 1.5;
            longitude += Math.atan2(Math.sin(port.lon - longitude), Math.cos(port.lon - longitude)) * pull;
            const target = centerTarget(port, zoom, offsetRatio);
            latitude += (target.latitude - latitude) * pull;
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
            webgl = createClayWebGL(clayThree, sceneCanvas, context, terrain, ports, routeMode, data.routeColors);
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
    const vesselObserver = new IntersectionObserver(([entry]) => {
        vesselOnScreen = entry.isIntersecting;
        syncVesselMotion();
    });
    vesselObserver.observe(root);
    listen(document, "visibilitychange", syncVesselMotion);
    listen(reducedMotion, "change", () => {
        draw();
        syncVesselMotion();
    });
    return () => {
        cancelled = true;
        stop();
        observer.disconnect();
        vesselObserver.disconnect();
        syncVesselMotion();
        controller.abort();
        webgl?.destroy();
        fallback.destroy();
        root.classList.remove("has-webgl");
    };
}
