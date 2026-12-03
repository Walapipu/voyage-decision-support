// Orthographic projection of solid letters. The terrain and both globe renderers
// share this camera, so one label mesh works with WebGL and the canvas fallback.
const countryWords = new Map();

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
    ctx.shadowBlur = 0;
    ctx.globalAlpha = 1;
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
