let clayThree;
let clayTerrainCache;
const clayCountryKeys = new WeakMap();
const clayRows = 1080;
const clayStep = Math.PI / clayRows;
const clayFootprint = clayStep * .55;
const clayTileRows = 36, clayTileColumns = 72;
const clayTileAngle = Math.PI / clayTileRows;
const clayTiles = Array.from({length: clayTileRows * clayTileColumns}, (_, index) => {
    const row = Math.floor(index / clayTileColumns), column = index % clayTileColumns;
    return {
        row, column,
        center: clayDirection((column + .5) / clayTileColumns, (row + .5) / clayTileRows),
    };
});
const clayPentagon = Array.from({length: 5}, (_, i) => {
    const angle = i * 2 * Math.PI / 5;
    return [Math.sin(angle), Math.cos(angle)];
});

function clayDirection(u, v) {
    const longitude = (u - .5) * 2 * Math.PI, latitude = (.5 - v) * Math.PI;
    const horizontal = Math.cos(latitude);
    return [horizontal * Math.cos(longitude), Math.sin(latitude), -horizontal * Math.sin(longitude)];
}

function clayCanvas(width, height) {
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    return canvas;
}

function clayGeography(countries, width, height) {
    const mask = clayCanvas(width, height).getContext("2d");
    const border = clayCanvas(width, height).getContext("2d");
    const scale = width / 360;
    mask.fillStyle = "white";
    border.strokeStyle = "white";
    border.lineWidth = 1.35;
    for (const {geometry} of countries.features) {
        const polygons = geometry.type === "MultiPolygon" ? geometry.coordinates : [geometry.coordinates];
        for (const rings of polygons) {
            const path = new Path2D();
            for (const ring of rings) {
                ring.forEach(([lon, lat], index) => {
                    const x = (lon + 180) * scale, y = (90 - lat) * scale;
                    if (index === 0) path.moveTo(x, y);
                    else path.lineTo(x, y);
                });
                path.closePath();
            }
            mask.fill(path, "evenodd");
            border.stroke(path);
        }
    }
    return [mask.getImageData(0, 0, width, height).data, border.getImageData(0, 0, width, height).data];
}

function clayImagePixels(image, width, height) {
    if (!image) return null;
    const reader = clayCanvas(width, height).getContext("2d");
    try {
        reader.drawImage(image, 0, 0, width, height);
        return reader.getImageData(0, 0, width, height).data;
    } catch {
        return null;
    }
}

function clayClearRaster(width, height, occupied) {
    const stride = width + 1;
    const land = new Uint32Array(stride * (height + 1));
    for (let y = 0; y < height; y++) {
        let row = 0;
        for (let x = 0; x < width; x++) {
            row += Number(occupied(x, y));
            land[(y + 1) * stride + x + 1] = row + land[y * stride + x + 1];
        }
    }
    const area = (left, top, right, bottom) =>
        land[bottom * stride + right] - land[top * stride + right] -
        land[bottom * stride + left] + land[top * stride + left];
    return (longitude, latitude, margin) => {
        if (Math.abs(latitude) + margin >= Math.PI / 2) return false;
        // Enclose the spherical cap in a raster rectangle, padded for bilinear sampling.
        const longitudeMargin = Math.asin(Math.sin(margin) / Math.cos(latitude));
        const u = ((longitude / (2 * Math.PI) + .5) % 1 + 1) % 1;
        const v = .5 - latitude / Math.PI;
        const left = Math.floor((u - longitudeMargin / (2 * Math.PI)) * width) - 1;
        const right = Math.ceil((u + longitudeMargin / (2 * Math.PI)) * width) + 1;
        const top = Math.max(0, Math.floor((v - margin / Math.PI) * height) - 1);
        const bottom = Math.min(height, Math.ceil((v + margin / Math.PI) * height) + 1);
        if (right - left >= width) return area(0, top, width, bottom) === 0;
        if (left < 0) return area(width + left, top, width, bottom) + area(0, top, right, bottom) === 0;
        if (right > width) return area(left, top, width, bottom) + area(0, top, right - width, bottom) === 0;
        return area(left, top, right, bottom) === 0;
    };
}

function clayReliefWater(land, width, height, measurements, elevationWidth, elevationHeight, heightProfile) {
    if (!measurements) return [];
    const columns = 512, rows = 256;
    const peaks = new Float32Array(columns * rows);
    for (let y = 0; y < height; y++) {
        for (let x = 0; x < width; x++) {
            if (land[y * width + x] < 128) continue;
            const cell = Math.floor(y * rows / height) * columns + Math.floor(x * columns / width);
            // A terrain column may start anywhere in this coast pixel. Include every DEM
            // pixel that the renderer could interpolate there.
            const left = Math.floor(x * elevationWidth / width - .5);
            const right = Math.floor((x + 1) * elevationWidth / width - .5) + 1;
            const top = Math.max(0, Math.floor(y * elevationHeight / height - .5));
            const bottom = Math.min(elevationHeight - 1, Math.floor((y + 1) * elevationHeight / height - .5) + 1);
            for (let row = top; row <= bottom; row++) {
                for (let column = left; column <= right; column++) {
                    const pixel = row * elevationWidth + (column & (elevationWidth - 1));
                    peaks[cell] = Math.max(peaks[cell], heightProfile[measurements[pixel * 4]]);
                }
            }
        }
    }
    return [.008, .018, .034, .061].map((height, tier, bounds) => ({
        height,
        clear: tier === 0 ? null : clayClearRaster(columns, rows, (x, y) => peaks[y * columns + x] > bounds[tier - 1]),
    }));
}

function clayTerrain(countries, elevation, coast) {
    let countryKey = clayCountryKeys.get(countries);
    if (countryKey === undefined) {
        countryKey = JSON.stringify(countries.features);
        clayCountryKeys.set(countries, countryKey);
    }
    if (countryKey !== clayTerrainCache?.countryKey) {
        clayTerrainCache = {countryKey, textures: new Map()};
    }
    if (!elevation && !coast && clayTerrainCache.detailed) return clayTerrainCache.detailed;
    const textureKey = elevation?.src ?? elevation ?? "";
    const width = coast ? 4096 : 2048, height = width / 2;
    const elevationWidth = 2048, elevationHeight = elevationWidth / 2;
    const coastKey = coast?.src ?? coast;
    if (!clayTerrainCache.geography || clayTerrainCache.coast !== coastKey) {
        const overview = clayCanvas(width, height);
        const overviewContext = overview.getContext("2d");
        const slate = overviewContext.createImageData(width, height);
        const [mask, border] = clayGeography(countries, width, height);
        const detailedMask = clayImagePixels(coast, width, height);
        const land = new Uint8Array(width * height);
        for (let i = 0; i < land.length; i++) {
            const index = i * 4;
            land[i] = detailedMask ? detailedMask[index] : mask[index + 3];
            const amount = land[i] / 255;
            let line = border[index + 3] / 255;
            if (detailedMask && line) {
                // Draw coarse political boundaries only inland of both coastlines.
                const x = i % width, y = Math.floor(i / width);
                const inside = (dx, dy) => {
                    const row = Math.max(0, Math.min(height - 1, y + dy));
                    const j = row * width + ((x + dx) & (width - 1));
                    return Math.min(mask[j * 4 + 3], detailedMask[j * 4]) / 255;
                };
                line *= Math.min(inside(-5, 0), inside(5, 0), inside(0, -5), inside(0, 5), amount);
            }
            slate.data[index] = 35 + amount * 34 + line * 13;
            slate.data[index + 1] = 46 + amount * 34 + line * 13;
            slate.data[index + 2] = 61 + amount * 34 + line * 13;
            slate.data[index + 3] = 255;
        }
        overviewContext.putImageData(slate, 0, 0);
        clayTerrainCache.coast = coastKey;
        const openWater = detailedMask && clayClearRaster(width, height, (x, y) => {
            const pixel = (y * width + x) * 4;
            return detailedMask[pixel] > 0 || mask[pixel + 3] > 0;
        });
        clayTerrainCache.geography = {overview, slate: slate.data, land, openWater};
        clayTerrainCache.textures.clear();
    }
    const cached = clayTerrainCache.textures.get(textureKey);
    if (cached) return cached;
    const {overview, slate, land, openWater} = clayTerrainCache.geography;
    const measurements = clayImagePixels(elevation, elevationWidth, elevationHeight);
    const heightProfile = Float32Array.from({length: 256}, (_, value) => .0016 + .058 * (value / 255) ** 1.06);

    function pixelAt(u, v) {
        const row = Math.max(0, Math.min(height - 1, Math.floor(v * height)));
        return row * width + (Math.floor(u * width) & (width - 1));
    }

    function columnHeight(u, v) {
        const i = pixelAt(u, v);
        if (land[i] < 128) return 0;
        if (!measurements) return heightProfile[0];
        const x = u * elevationWidth - .5, y = v * elevationHeight - .5;
        const left = Math.floor(x), upper = Math.floor(y);
        const dx = x - left, dy = y - upper;
        const a = left & (elevationWidth - 1), b = (left + 1) & (elevationWidth - 1);
        const top = Math.max(0, Math.min(elevationHeight - 1, upper)) * elevationWidth;
        const bottom = Math.max(0, Math.min(elevationHeight - 1, upper + 1)) * elevationWidth;
        return (heightProfile[measurements[(top + a) * 4]] * (1 - dx) + heightProfile[measurements[(top + b) * 4]] * dx) * (1 - dy) +
            (heightProfile[measurements[(bottom + a) * 4]] * (1 - dx) + heightProfile[measurements[(bottom + b) * 4]] * dx) * dy;
    }

    function radiusAt(u, v, relief = 0) {
        if (relief <= 0) return 1;
        const row = Math.floor(v * clayRows);
        let peak = 0;
        for (let r = Math.max(0, row - 1); r <= Math.min(clayRows - 1, row + 1); r++) {
            const centerV = (r + .5) / clayRows;
            const across = clayRowWidth(r);
            const shift = clayRowShift(r);
            const x = u * across - shift;
            const north = (centerV - v) * Math.PI / clayFootprint;
            if (Math.abs(north) > 1) continue;
            const step = 2 * Math.PI * Math.sin(centerV * Math.PI) / (across * clayFootprint);
            for (let column = Math.ceil(x - 1 / step); column <= Math.floor(x + 1 / step); column++) {
                const east = (x - column) * step;
                if (east * east + north * north > 1 || !clayInsidePentagon(east, north)) continue;
                peak = Math.max(peak, columnHeight((column + shift) / across, centerV));
            }
        }
        return 1 + peak * relief;
    }

    const reliefWater = openWater ? clayReliefWater(land, width, height, measurements, elevationWidth, elevationHeight, heightProfile) : [];
    const maps = {overview, slate, width, height, columnHeight, radiusAt, openWater, reliefWater};
    clayTerrainCache.textures.set(textureKey, maps);
    if (elevation && coast) clayTerrainCache.detailed = maps;
    return maps;
}

function clayInsidePentagon(x, y) {
    return clayPentagon.every(([a, b], i) => {
        const [c, d] = clayPentagon[(i + 1) % 5];
        return (c - a) * (y - b) <= (d - b) * (x - a);
    });
}

function clayRowWidth(row) {
    return Math.max(1, Math.round(2 * clayRows * Math.sin((row + .5) * clayStep)));
}

function clayRowShift(row) {
    return row % 2 ? .25 : .75;
}

function clayTileVisible(tile, basis, view) {
    const [x, y, z] = basis(tile.center);
    // A tile's angular half-diagonal plus the tallest possible DEM column.
    const pad = clayTileAngle / Math.sqrt(2) + .061 * (view.relief ?? 0);
    return z >= -pad && Math.abs(x) <= view.width / (2 * view.radius) + pad &&
        Math.abs(y - view.offset / view.radius) <= view.height / (2 * view.radius) + pad;
}

function clayVisitTile(terrain, tile, visit) {
    const rowsPerTile = clayRows / clayTileRows;
    for (let row = tile.row * rowsPerTile; row < (tile.row + 1) * rowsPerTile; row++) {
        const v = (row + .5) / clayRows;
        const across = clayRowWidth(row), shift = clayRowShift(row);
        const start = Math.ceil(tile.column * across / clayTileColumns - shift);
        const end = Math.ceil((tile.column + 1) * across / clayTileColumns - shift);
        for (let column = start; column < end; column++) {
            const u = (column + shift) / across;
            const height = terrain.columnHeight(u, v);
            if (height > 0) visit(u, v, height);
        }
    }
}

function clayVisibleFrom(terrain, [x, y, z], [fx, fy, fz], relief) {
    const depth = x * fx + y * fy + z * fz;
    const maximum = 1 + .060 * relief;
    const distanceToShell = maximum ** 2 - x * x - y * y - z * z;
    if (relief <= 0 || depth > .95 || distanceToShell <= 0) return true;
    // Follow the orthographic sightline until it clears the tallest possible column.
    const limit = Math.sqrt(depth * depth + distanceToShell) - depth;
    for (let distance = clayStep / 2; distance <= limit; distance += clayStep / 2) {
        const px = x + fx * distance, py = y + fy * distance, pz = z + fz * distance;
        const radius = Math.hypot(px, py, pz);
        const u = .5 + Math.atan2(-pz, px) / (2 * Math.PI), v = .5 - Math.asin(py / radius) / Math.PI;
        if (radius + .00035 < terrain.radiusAt(u, v, relief)) return false;
    }
    return true;
}

function clayBeaconStyle(port, view, routeMode, routeColors = {}) {
    const emphasized = port.code === (view.centered ?? view.selected);
    const active = emphasized || port === view.hot;
    const secondary = routeMode && !port.detail;
    const roles = routeMode ? (port.routeRoles ?? []).filter(kind => routeColors[kind]) : [];
    const selected = port.code === view.selected;
    const colors = selected ? ["#ffa24b"] : roles.map(kind => routeColors[kind]);
    if (!colors.length) colors.push(port.hasCargo ? "#27c7cd" : "#9ca8b3");
    let paint = colors[0];
    if (colors.length > 1) {
        const bands = colors.map((color, index) =>
            `${color} ${100 * index / colors.length}% ${100 * (index + 1) / colors.length}%`);
        paint = `linear-gradient(90deg, ${bands.join(", ")})`;
    }
    // The port in focus is half as large again as a hovered one, so it reads at a glance.
    const grow = emphasized ? 1.5 : 1;
    return {
        radius: ((secondary ? 4 : 6) + (active ? 1.5 : 0)) * grow,
        height: ((secondary ? 28 : 38) + (active ? 11 : 0)) * grow,
        colors,
        hasRouteRoles: roles.length > 0,
        paint,
    };
}

function clayPickBeacon(ports, x, y, touch) {
    let best = null, bestDistance = Infinity, bestTipDistance = Infinity;
    for (const port of ports) {
        if (!port.visible) continue;
        const dx = port.x - port.baseX, dy = port.y - port.baseY;
        const lengthSquared = dx * dx + dy * dy;
        const along = lengthSquared ? Math.max(0, Math.min(1,
            ((x - port.baseX) * dx + (y - port.baseY) * dy) / lengthSquared)) : 0;
        const distance = Math.hypot(x - port.baseX - along * dx, y - port.baseY - along * dy);
        if (distance > port.beaconRadius + (touch ? 22 : 15)) continue;
        const tipDistance = Math.hypot(x - port.x, y - port.y);
        if (distance < bestDistance || (distance === bestDistance && tipDistance < bestTipDistance)) {
            best = port;
            bestDistance = distance;
            bestTipDistance = tipDistance;
        }
    }
    return best;
}

function createClayWebGL(THREE, canvas, context, terrain, ports, routeMode, routeColors) {
    const renderer = new THREE.WebGLRenderer({canvas, context, alpha: true, antialias: true});
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
    const scene = new THREE.Scene();
    const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, .1, 12);
    const overview = new THREE.CanvasTexture(terrain.overview);
    overview.colorSpace = THREE.SRGBColorSpace;
    overview.wrapS = THREE.RepeatWrapping;
    overview.anisotropy = renderer.capabilities.getMaxAnisotropy();
    const material = new THREE.MeshStandardMaterial({map: overview, roughness: 1});
    const sphere = new THREE.Mesh(new THREE.SphereGeometry(1, 256, 128), material);
    scene.add(sphere);
    const key = new THREE.DirectionalLight("#fff4e6", 2.05);
    const fill = new THREE.DirectionalLight("#e6edff", .42);
    scene.add(key, fill, new THREE.HemisphereLight("#fff8eb", "#9c9184", 1.2));

    const prism = new THREE.CylinderGeometry(clayFootprint, clayFootprint, 1, 5);
    prism.translate(0, .5, 0);
    const prismPositions = prism.attributes.position;
    const topVertices = Array.from({length: prismPositions.count}, (_, index) => prismPositions.getY(index) === 1);
    const prismMaterial = new THREE.MeshStandardMaterial({roughness: .95, flatShading: true});
    // Rise: 0 to 1 while the map first appears. Each column starts by its screen x, so the
    // relief grows from left to right; at 1 the columns are drawn at full height.
    const rise = {value: 1};
    prismMaterial.onBeforeCompile = shader => {
        shader.uniforms.clayRise = rise;
        shader.vertexShader = "uniform float clayRise;\n" + shader.vertexShader.replace("#include <begin_vertex>", `
            #include <begin_vertex>
            if (clayRise < 1.0) {
                vec4 riseClip = projectionMatrix * viewMatrix * modelMatrix * instanceMatrix * vec4(0.0, 0.0, 0.0, 1.0);
                float riseX = clamp(riseClip.x / riseClip.w * .5 + .5, 0.0, 1.0);
                float riseLocal = clamp((clayRise - riseX * ${clayRiseStagger.toFixed(3)}) / ${(1 - clayRiseStagger).toFixed(3)}, 0.0, 1.0);
                transformed.y *= 1.0 - pow(1.0 - riseLocal, 3.0);
            }
        `);
    };
    const tiles = new Map();
    let activeTiles = [];
    const [forward, right, up, normal, west, north, position] = Array.from({length: 7}, () => new THREE.Vector3());
    const matrix = new THREE.Matrix4();
    const tone = new THREE.Color();
    let width = 0, height = 0, radius = 0, relief = 0;
    let lastView = [];

    function tileMesh(tile) {
        const columns = [];
        clayVisitTile(terrain, tile, (u, v, elevation) => columns.push([u, v, elevation]));
        if (!columns.length) return null;
        const mesh = new THREE.InstancedMesh(prism, prismMaterial, columns.length);
        for (const [index, [u, v, elevation]] of columns.entries()) {
            normal.fromArray(clayDirection(u, v));
            const longitude = (u - .5) * 2 * Math.PI;
            west.set(Math.sin(longitude), 0, Math.cos(longitude));
            north.crossVectors(west, normal);
            position.copy(normal).multiplyScalar(.99965);
            matrix.makeBasis(west, normal.multiplyScalar(elevation + .00035), north).setPosition(position);
            mesh.setMatrixAt(index, matrix);
            const shade = clayTone(u, v, elevation);
            tone.setRGB(69 * shade / 255, 80 * shade / 255, 95 * shade / 255, THREE.SRGBColorSpace);
            mesh.setColorAt(index, tone);
        }
        // Visibility is determined by the tile's full-height extent.
        mesh.frustumCulled = false;
        scene.add(mesh);
        return mesh;
    }

    function updateColumns(view) {
        relief = view.relief ?? 0;
        activeTiles.forEach(mesh => { mesh.visible = false; });
        activeTiles = [];
        if (relief <= .015) return;
        const basis = ([x, y, z]) => [
                x * right.x + y * right.y + z * right.z, x * up.x + y * up.y + z * up.z,
                x * forward.x + y * forward.y + z * forward.z,
        ];
        for (const tile of clayTiles) {
            if (!clayTileVisible(tile, basis, view)) continue;
            const mesh = tiles.has(tile) ? tiles.get(tile) : tileMesh(tile);
            // Touched tiles stay at the end of this bounded local cache.
            tiles.delete(tile);
            tiles.set(tile, mesh);
            if (!mesh) continue;
            mesh.visible = true;
            activeTiles.push(mesh);
        }
        const limit = Math.max(280, activeTiles.length);
        for (const [tile, mesh] of tiles) {
            if (tiles.size <= limit) break;
            if (mesh?.visible) continue;
            if (mesh) {
                scene.remove(mesh);
                mesh.dispose();
            }
            tiles.delete(tile);
        }
        for (let i = 0; i < topVertices.length; i++) {
            if (topVertices[i]) prismPositions.setY(i, relief);
        }
        prismPositions.needsUpdate = true;
    }

    const post = new THREE.CylinderGeometry(1, 1, 1, 16);
    const beaconMaterials = new Map();
    function beaconMaterial({colors}) {
        const materialKey = colors.join(",");
        if (!beaconMaterials.has(materialKey)) {
            const finish = new THREE.MeshBasicMaterial({color: colors[0], side: THREE.DoubleSide, transparent: true, depthWrite: false});
            finish.customProgramCacheKey = () => String(colors.length);
            finish.onBeforeCompile = shader => {
                const varying = "varying vec2 beaconPosition;\n";
                shader.vertexShader = varying + shader.vertexShader;
                shader.vertexShader = shader.vertexShader.replace("#include <begin_vertex>", `
                    #include <begin_vertex>
                    beaconPosition = vec2(position.x * .5 + .5, position.y + .5);
                `);
                const uniforms = [];
                const bands = colors.slice(1).map((color, index) => {
                    const name = `beaconBand${index}`;
                    uniforms.push(`uniform vec3 ${name};`);
                    shader.uniforms[name] = {value: new THREE.Color(color)};
                    const boundary = ((index + 1) / colors.length).toFixed(6);
                    return `diffuseColor.rgb = mix(diffuseColor.rgb, ${name}, step(${boundary}, beaconBand));`;
                });
                shader.fragmentShader = varying + uniforms.join("\n") + "\n" + shader.fragmentShader;
                shader.fragmentShader = shader.fragmentShader.replace("#include <color_fragment>", `
                    #include <color_fragment>
                    // Continue the bands across the cap so roles remain visible head-on.
                    float beaconBand = beaconPosition.y > .999 ? beaconPosition.x : beaconPosition.y;
                    ${bands.join("\n")}
                    diffuseColor.a *= .95 * (1.0 - smoothstep(.08, 1.0, beaconPosition.y));
                `);
            };
            beaconMaterials.set(materialKey, finish);
        }
        return beaconMaterials.get(materialKey);
    }
    const upright = new THREE.Vector3(0, 1, 0);
    const beacons = ports.map(port => {
        const [x, y, z] = port.vector;
        const radial = new THREE.Vector3(x, z, -y);
        const u = .5 + Math.atan2(y, x) / (2 * Math.PI), v = .5 - Math.asin(z) / Math.PI;
        const shaft = new THREE.Mesh(post, beaconMaterial(clayBeaconStyle(port, {}, routeMode, routeColors)));
        shaft.quaternion.setFromUnitVectors(upright, radial);
        scene.add(shaft);
        return {port, shaft, radial, u, v};
    });
    const screen = new THREE.Vector3(), basePosition = new THREE.Vector3(), headPosition = new THREE.Vector3();

    function updateBeacons(view) {
        const sightline = forward.toArray();
        for (const {port, shaft, radial, u, v} of beacons) {
            const style = clayBeaconStyle(port, view, routeMode, routeColors);
            basePosition.copy(radial).multiplyScalar(terrain.radiusAt(u, v, relief) + .35 / radius);
            screen.copy(basePosition).project(camera);
            port.baseX = (screen.x + 1) * width / 2;
            port.baseY = (1 - screen.y) * height / 2;
            const grown = clayRiseAt(rise.value, port.baseX / width);
            const size = style.radius / radius, length = Math.max(1e-5, grown * style.height / radius);
            shaft.material = beaconMaterial(style);
            shaft.position.copy(basePosition).addScaledVector(radial, length / 2);
            shaft.scale.set(size, length, size);
            headPosition.copy(basePosition).addScaledVector(radial, length);
            screen.copy(headPosition).project(camera);
            port.x = (screen.x + 1) * width / 2;
            port.y = (1 - screen.y) * height / 2;
            port.beaconRadius = style.radius;
            port.visible = radial.dot(forward) > .05 &&
                Math.min(port.x, port.baseX) - style.radius <= width && Math.max(port.x, port.baseX) + style.radius >= 0 &&
                Math.min(port.y, port.baseY) - style.radius <= height && Math.max(port.y, port.baseY) + style.radius >= 0 &&
                clayVisibleFrom(terrain, headPosition.toArray(), sightline, relief);
            shaft.visible = port.visible;
        }
    }

    function positionCamera(view) {
        if (width !== view.width || height !== view.height) {
            ({width, height} = view);
            renderer.setSize(width, height, false);
        }
        const {latitude, longitude, offset} = view;
        radius = view.radius;
        forward.fromArray(clayDirection(.5 + longitude / (2 * Math.PI), .5 - latitude / Math.PI));
        right.set(-Math.sin(longitude), 0, -Math.cos(longitude));
        up.crossVectors(forward, right);
        camera.position.copy(forward).multiplyScalar(4);
        camera.up.copy(up);
        camera.lookAt(0, 0, 0);
        Object.assign(camera, {
            left: -width / (2 * radius), right: width / (2 * radius),
            top: (height / 2 + offset) / radius, bottom: (-height / 2 + offset) / radius,
        });
        camera.updateProjectionMatrix();
        camera.updateMatrixWorld();
        updateColumns(view);
        key.position.copy(forward).multiplyScalar(2.2).addScaledVector(right, -3.8).addScaledVector(up, 3.3);
        fill.position.copy(forward).multiplyScalar(2).addScaledVector(right, 3).addScaledVector(up, .7);
    }

    return {
        draw(view) {
            const {latitude, longitude, offset} = view;
            const nextView = [view.width, view.height, view.radius, latitude, longitude, offset, view.relief];
            if (nextView.some((value, index) => value !== lastView[index])) {
                positionCamera(view);
                lastView = nextView;
            }
            updateBeacons(view);
            renderer.render(scene, camera);
        },
        pick(x, y, touch) {
            return clayPickBeacon(ports, x, y, touch);
        },
        setRise(value) {
            rise.value = value;
        },
        destroy() {
            for (const mesh of tiles.values()) mesh?.dispose();
            for (const resource of [overview, material, sphere.geometry, prism, prismMaterial, post]) resource.dispose();
            for (const finish of beaconMaterials.values()) finish.dispose();
            renderer.dispose();
        },
    };
}

// The share of the rise spent waiting for a column's turn; the rest is its own growth.
const clayRiseStagger = .55;
function clayRiseAt(progress, x) {
    if (progress >= 1) return 1;
    const local = Math.max(0, Math.min(1, (progress - Math.max(0, Math.min(1, x)) * clayRiseStagger) / (1 - clayRiseStagger)));
    return 1 - (1 - local) ** 3;
}

function clayTone(u, v, elevation) {
    const grain = Math.sin(u * 51673.72 + v * 48239.21) * .022;
    return .98 + Math.min(.13, elevation * 2.2) + grain;
}

function createClayFallback(canvas, terrain) {
    const context = canvas.getContext("2d");
    const image = clayCanvas(1, 1);
    const raster = image.getContext("2d");
    let frame, previous = [];

    function drawColumns(view, ratio) {
        const {width, height, radius, latitude, longitude, offset, relief} = view;
        const sinLat = Math.sin(latitude), cosLat = Math.cos(latitude);
        const sinLon = Math.sin(longitude), cosLon = Math.cos(longitude);
        const basis = ([x, y, z]) => {
            const depth = cosLon * x - sinLon * z;
            return [-sinLon * x - cosLon * z, cosLat * y - sinLat * depth, cosLat * depth + sinLat * y];
        };
        const columns = [];
        const centerY = height / 2 + offset;
        for (const tile of clayTiles) {
            if (!clayTileVisible(tile, basis, view)) continue;
            clayVisitTile(terrain, tile, (u, v, elevation) => {
                const [x, y, z] = basis(clayDirection(u, v));
                const raised = 1 + elevation * relief;
                const bx = width / 2 + x * radius, by = centerY - y * radius;
                const tx = width / 2 + x * raised * radius, ty = centerY - y * raised * radius;
                const pad = clayFootprint * radius;
                if (z < -.005 || Math.min(bx, tx) - pad > view.width || Math.max(bx, tx) + pad < 0 ||
                    Math.min(by, ty) - pad > view.height || Math.max(by, ty) + pad < 0) return;
                columns.push({bx, by, tx, ty, z: z * raised, u, v, elevation});
            });
        }
        columns.sort((a, b) => a.z - b.z);
        const footprint = clayFootprint * radius;
        function face(points, tone) {
            context.beginPath();
            context.moveTo(...points[0]);
            for (let i = 1; i < points.length; i++) context.lineTo(...points[i]);
            context.closePath();
            context.fillStyle = `rgb(${Math.round(69 * tone)}, ${Math.round(80 * tone)}, ${Math.round(95 * tone)})`;
            context.fill();
        }
        context.save();
        context.scale(ratio, ratio);
        for (const {u, v, elevation, bx, by, tx, ty, z} of columns) {
            const longitude = (u - .5) * 2 * Math.PI, latitude = (.5 - v) * Math.PI;
            const west = basis([Math.sin(longitude), 0, Math.cos(longitude)]);
            const north = basis([
                -Math.cos(longitude) * Math.sin(latitude), Math.cos(latitude), Math.sin(longitude) * Math.sin(latitude),
            ]);
            const corners = clayPentagon.map(([westward, northward]) => [
                (west[0] * westward + north[0] * northward) * footprint,
                -(west[1] * westward + north[1] * northward) * footprint,
            ]);
            const tone = clayTone(u, v, elevation) * (.84 + .19 * z);
            for (let i = 0; i < corners.length; i++) {
                const [dx, dy] = corners[i], [ex, ey] = corners[(i + 1) % corners.length];
                // The projected winding of each wall determines whether it faces the viewer.
                if ((ex - dx) * (ty - by) - (ey - dy) * (tx - bx) >= 0) continue;
                const shade = tone * (.77 + .13 * (1 + (ey - dy) / (2 * footprint)));
                face([[bx + dx, by + dy], [bx + ex, by + ey], [tx + ex, ty + ey], [tx + dx, ty + dy]], shade);
            }
            face(corners.map(([dx, dy]) => [tx + dx, ty + dy]), tone);
        }
        context.restore();
    }

    return {
        draw(view) {
            const {width, height, radius, longitude, latitude, offset, relief = 0} = view;
            const state = [width, height, radius, longitude, latitude, offset, relief];
            if (state.every((value, index) => previous[index] === value)) return;
            previous = state;
            const ratio = Math.min(2, window.devicePixelRatio || 1);
            const physicalWidth = Math.round(width * ratio), physicalHeight = Math.round(height * ratio);
            if (canvas.width !== physicalWidth || canvas.height !== physicalHeight) {
                canvas.width = physicalWidth;
                canvas.height = physicalHeight;
            }
            const columns = Math.max(1, Math.min(relief > .015 ? 1050 : 1550, physicalWidth));
            const rows = Math.max(1, Math.round(physicalHeight * columns / physicalWidth));
            if (image.width !== columns || image.height !== rows || !frame) {
                image.width = columns;
                image.height = rows;
                frame = raster.createImageData(columns, rows);
            }
            frame.data.fill(0);
            const strideX = width / columns, strideY = height / rows, step = strideX / radius;
            const sinLat = Math.sin(latitude), cosLat = Math.cos(latitude);
            const {slate, width: mapWidth, height: mapHeight} = terrain;
            for (let row = 0; row < rows; row++) {
                const y = (height / 2 + offset - (row + .5) * strideY) / radius;
                for (let column = 0; column < columns; column++) {
                    const x = ((column + .5) * strideX - width / 2) / radius;
                    const distance = Math.sqrt(x * x + y * y);
                    if (distance > 1 + step) continue;
                    const z = Math.sqrt(Math.max(0, 1 - x * x - y * y));
                    const lat = Math.asin(Math.max(-1, Math.min(1, y * cosLat + z * sinLat)));
                    const lon = longitude + Math.atan2(x, z * cosLat - y * sinLat);
                    const u = (.5 + lon / (2 * Math.PI)) * mapWidth - .5;
                    const v = (.5 - lat / Math.PI) * mapHeight - .5;
                    const left = Math.floor(u), top = Math.floor(v);
                    const a = left & (mapWidth - 1), b = (left + 1) & (mapWidth - 1);
                    const first = Math.max(0, Math.min(mapHeight - 1, top)) * mapWidth;
                    const second = Math.max(0, Math.min(mapHeight - 1, top + 1)) * mapWidth;
                    const dx = u - left, dy = v - top;
                    const aa = (first + a) * 4, ab = (first + b) * 4;
                    const ba = (second + a) * 4, bb = (second + b) * 4;
                    const wa = (1 - dx) * (1 - dy), wb = dx * (1 - dy);
                    const wc = (1 - dx) * dy, wd = dx * dy;
                    const light = .71 + .34 * Math.max(0, -.50 * x + .50 * y + .60 * z);
                    const output = 4 * (row * columns + column);
                    for (let channel = 0; channel < 3; channel++) {
                        const tone = slate[aa + channel] * wa + slate[ab + channel] * wb +
                            slate[ba + channel] * wc + slate[bb + channel] * wd;
                        frame.data[output + channel] = tone * light;
                    }
                    frame.data[output + 3] = 255 * Math.max(0, Math.min(1, .5 + (1 - distance) / step));
                }
            }
            raster.putImageData(frame, 0, 0);
            context.clearRect(0, 0, canvas.width, canvas.height);
            context.drawImage(image, 0, 0, canvas.width, canvas.height);
            if (relief > .015) drawColumns(view, ratio);
        },
        destroy() {},
    };
}
