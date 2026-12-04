// Orthographic projection of solid letters. The terrain and both globe renderers
// share this camera, so one label mesh works with WebGL and the canvas fallback.
const countryWords = new Map();

// Measure coastline components in an equal-area longitude/sine-latitude projection.
// Unwrap each ring so an island straddling the date line keeps its local area and center.
function countryPolygonCenter(rings) {
    let area = 0, momentX = 0, momentY = 0;
    const origin = rings[0][0][0];
    for (const [index, ring] of rings.entries()) {
        let previous = 0, twiceArea = 0, sumX = 0, sumY = 0;
        const coordinates = ring.map(([lon, lat]) => {
            previous += ((lon - origin - previous + 540) % 360) - 180;
            return [previous, Math.sin(lat * globeRadians) / globeRadians];
        });
        for (let i = 1; i < coordinates.length; i++) {
            const [x1, y1] = coordinates[i - 1], [x2, y2] = coordinates[i];
            const cross = x1 * y2 - x2 * y1;
            twiceArea += cross;
            sumX += (x1 + x2) * cross;
            sumY += (y1 + y2) * cross;
        }
        const weight = (index ? -1 : 1) * Math.abs(twiceArea) / 2;
        if (!weight) continue;
        area += weight;
        momentX += weight * sumX / (3 * twiceArea);
        momentY += weight * sumY / (3 * twiceArea);
    }
    if (area <= 0) return null;
    const latitude = Math.asin(Math.max(-1, Math.min(1, momentY * globeRadians / area)));
    return {area, point: globeVector((origin + momentX / area) * globeRadians, latitude)};
}

function countryLabelAnchors({features, labelPoints = []}) {
    const anchors = new Map();
    function add({NAME: name, LABEL_X: lon, LABEL_Y: lat}, polygons = []) {
        if (!name || anchors.has(name) || !Number.isFinite(lon) || !Number.isFinite(lat)) return;
        let point = globeVector(lon * globeRadians, lat * globeRadians);
        const parts = polygons.map(countryPolygonCenter).filter(Boolean);
        // For archipelagos, center the island group by land area. Excluding remote
        // territories keeps places like French Guiana from pulling France out to sea.
        // Follow the island chain from the published anchor. Papua, for instance,
        // belongs to Indonesia's main group even though it lies far from Sumatra.
        const neighbors = Math.cos(25 * globeRadians);
        const group = parts.filter(part => globeDot(part.point, point) >= neighbors);
        for (const island of group) {
            for (const part of parts) {
                if (!group.includes(part) && globeDot(part.point, island.point) >= neighbors) group.push(part);
            }
        }
        const groupArea = group.reduce((sum, part) => sum + part.area, 0);
        if (group.length > 1 && Math.max(...group.map(part => part.area)) < .9 * groupArea) {
            point = globeUnit(group.reduce((sum, part) =>
                sum.map((value, i) => value + part.point[i] * part.area), [0, 0, 0]));
        }
        const area = parts.reduce((sum, part) => sum + part.area, 0);
        anchors.set(name, {name, point, area, u: .5 + Math.atan2(point[1], point[0]) / (2 * Math.PI),
            v: .5 - Math.asin(point[2]) / Math.PI});
    }
    for (const {properties, geometry} of features) {
        if (geometry) add(properties, geometry.type === "Polygon" ? [geometry.coordinates] : geometry.coordinates);
    }
    for (const point of labelPoints) add(point);
    return [...anchors.values()].sort((a, b) => b.area - a.area || a.name.localeCompare(b.name));
}

function countryWord(name) {
    if (countryWords.has(name)) return countryWords.get(name);
    const letters = [];
    let advance = 0;
    for (const character of name.toUpperCase()) {
        const glyph = countryGlyphs[character];
        if (!glyph) return null;
        const [width, rings] = glyph;
        if (rings.length) {
            const face = new Path2D();
            let left = Infinity, right = -Infinity, bottom = Infinity, top = -Infinity;
            for (const ring of rings) {
                face.moveTo(ring[0], ring[1]);
                for (let i = 0; i < ring.length; i += 2) {
                    if (i) face.lineTo(ring[i], ring[i + 1]);
                    left = Math.min(left, ring[i]); right = Math.max(right, ring[i]);
                    bottom = Math.min(bottom, ring[i + 1]); top = Math.max(top, ring[i + 1]);
                }
                face.closePath();
            }
            letters.push({offset: advance + width / 2, middle: width / 2, rings, face, left, right, bottom, top});
        }
        advance += width + 85;
    }
    const word = {letters, width: advance - 85};
    countryWords.set(name, word);
    return word;
}

function projectCountryWord(word, anchor, project, radius, centerX, centerY, size, terrain, relief) {
    const normal = anchor.point;
    const lon = (anchor.u - .5) * 2 * Math.PI;
    const east = [-Math.sin(lon), Math.cos(lon), 0];
    const north = [-normal[2] * Math.cos(lon), -normal[2] * Math.sin(lon), Math.hypot(normal[0], normal[1])];
    const northView = project(north);
    const scale = size / 1000;
    const half = word.width * scale / 2;
    // Keep compact titles gently arched even in close-up, where the globe fills the viewport.
    const arch = Math.min(8, half * .095);
    const letters = [];
    let landRadius = radius;
    for (const glyph of word.letters) {
        const offset = glyph.offset * scale - half;
        const angle = offset / radius, cos = Math.cos(angle), sin = Math.sin(angle);
        const radial = normal.map((v, i) => v * cos + east[i] * sin);
        const view = project(radial);
        if (view[2] < .18) return null;
        const tangent = project(east.map((v, i) => v * cos - normal[i] * sin));
        if (tangent[0] <= .15) return null;
        if (relief > 0) {
            const u = .5 + Math.atan2(radial[1], radial[0]) / (2 * Math.PI);
            const v = .5 - Math.asin(radial[2]) / Math.PI;
            landRadius = Math.max(landRadius, radius * terrain.radiusAt(u, v, relief));
        }
        letters.push({glyph, view, tangent, offset});
    }
    const clearance = size * .2, backRadius = landRadius + clearance, extrusion = size * .18;
    let left = Infinity, right = -Infinity, top = Infinity, bottom = -Infinity;
    for (const letter of letters) {
        const {glyph, view, tangent, offset} = letter;
        const bend = arch * (.33 - (offset / half) ** 2), slope = -2 * arch * offset / (half * half);
        const a = scale * (tangent[0] + northView[0] * slope);
        const b = -scale * (tangent[1] + northView[1] * slope);
        // Lean the tops slightly outward like lettering mounted above an architectural globe.
        const c = scale * (.98 * northView[0] + .20 * view[0]);
        const d = -scale * (.98 * northView[1] + .20 * view[1]);
        if (b * c - a * d < .16 * scale * scale) return null;
        const dx = extrusion * view[0], dy = -extrusion * view[1];
        const x = centerX + view[0] * backRadius + dx + northView[0] * (bend - size / 2) - a * glyph.middle;
        const y = centerY - view[1] * backRadius + dy - northView[1] * (bend - size / 2) - b * glyph.middle;
        const shadowX = 1.5 - view[0] * clearance - dx, shadowY = 2 + view[1] * clearance - dy;
        Object.assign(letter, {a, b, c, d, x, y, dx, dy, shadowX, shadowY});
        for (const gx of [glyph.left, glyph.right]) for (const gy of [glyph.bottom, glyph.top]) {
            const px = x + a * gx + c * gy, py = y + b * gx + d * gy;
            left = Math.min(left, px, px - dx, px + shadowX); right = Math.max(right, px, px - dx, px + shadowX);
            top = Math.min(top, py, py - dy, py + shadowY); bottom = Math.max(bottom, py, py - dy, py + shadowY);
        }
    }
    return {letters, left, right, top, bottom};
}

function paintCountryWord(ctx, layout) {
    // Join each outline to its recessed back face, including the walls inside O, A, etc.
    // Draw distant glyphs first when foreshortening brings neighboring letters together.
    const faceColor = ctx.createLinearGradient(0, 1000, 0, 0);
    faceColor.addColorStop(0, "#fffcf1");
    faceColor.addColorStop(.55, "#eae8de");
    faceColor.addColorStop(1, "#c0c6ca");
    ctx.save();
    // Keep the caller's alpha so captions can fade in and out during camera flights.
    ctx.shadowBlur = 0;
    ctx.fillStyle = "rgba(13, 22, 32, .28)";
    for (const {glyph, a, b, c, d, x, y, shadowX, shadowY} of layout.letters) {
        ctx.save();
        ctx.transform(a, b, c, d, x + shadowX, y + shadowY);
        ctx.fill(glyph.face);
        ctx.restore();
    }
    for (const {glyph, a, b, c, d, x, y, dx, dy} of layout.letters.sort((l, r) => l.view[2] - r.view[2])) {
        ctx.save();
        ctx.transform(a, b, c, d, x, y);
        const det = a * d - b * c;
        const backX = (c * dy - d * dx) / det, backY = (b * dx - a * dy) / det;
        ctx.save();
        ctx.translate(backX, backY);
        ctx.fillStyle = "#49505a";
        ctx.fill(glyph.face);
        ctx.restore();
        const walls = new Path2D();
        for (const ring of glyph.rings) {
            for (let i = 0; i < ring.length; i += 2) {
                const next = (i + 2) % ring.length;
                const x1 = ring[i], y1 = ring[i + 1], x2 = ring[next], y2 = ring[next + 1];
                // TrueType boundaries wind clockwise around the solid in glyph space.
                if ((x2 - x1) * backY - (y2 - y1) * backX <= 0) continue;
                walls.moveTo(x1, y1); walls.lineTo(x2, y2);
                walls.lineTo(x2 + backX, y2 + backY); walls.lineTo(x1 + backX, y1 + backY); walls.closePath();
            }
        }
        ctx.fillStyle = "#72777c";
        ctx.fill(walls);
        ctx.fillStyle = faceColor;
        ctx.fill(glyph.face);
        ctx.restore();
    }
    ctx.restore();
}
