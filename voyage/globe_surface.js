let clayThree;
let clayTerrainCache;
const clayCountryKeys = new WeakMap();

function clayCanvas(width, height) {
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    return canvas;
}

function clayLandMask(countries, width, height) {
    const mask = clayCanvas(width, height).getContext("2d");
    const scale = width / 360;
    mask.fillStyle = "white";
    for (const {geometry} of countries.features) {
        const polygons = geometry.type === "MultiPolygon" ? geometry.coordinates : [geometry.coordinates];
        for (const rings of polygons) {
            mask.beginPath();
            for (const ring of rings) {
                ring.forEach(([lon, lat], index) => {
                    const x = (lon + 180) * scale, y = (90 - lat) * scale;
                    if (index === 0) mask.moveTo(x, y);
                    else mask.lineTo(x, y);
                });
                mask.closePath();
            }
            mask.fill("evenodd");
        }
    }
    return mask.getImageData(0, 0, width, height).data;
}

function clayElevationPixels(image, width, height) {
    const reader = clayCanvas(width, height).getContext("2d");
    try {
        reader.drawImage(image, 0, 0, width, height);
        return reader.getImageData(0, 0, width, height).data;
    } catch {
        // An externally hosted image can load without permission to read its pixels.
        return null;
    }
}

function clayDisplacementSample(values, width, height, u, v) {
    const x = u * width - .5, y = v * height - .5;
    const left = Math.floor(x), top = Math.floor(y);
    const fx = x - left, fy = y - top;
    const firstRow = Math.max(0, Math.min(height - 1, top)) * width;
    const secondRow = Math.max(0, Math.min(height - 1, top + 1)) * width;
    const firstColumn = left & (width - 1), secondColumn = (left + 1) & (width - 1);
    const a = values[firstRow + firstColumn], b = values[firstRow + secondColumn];
    const c = values[secondRow + firstColumn], d = values[secondRow + secondColumn];
    return (a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + d * fx) * fy;
}

function clayTerrain(countries, elevation) {
    let countryKey = clayCountryKeys.get(countries);
    if (countryKey === undefined) {
        countryKey = JSON.stringify(countries.features);
        clayCountryKeys.set(countries, countryKey);
    }
    if (countryKey !== clayTerrainCache?.countryKey) {
        clayTerrainCache = {countryKey, textures: new Map()};
    }
    const elevationKey = elevation?.src ?? "";
    const cached = clayTerrainCache.textures.get(elevationKey);
    if (cached) return cached;
    const width = 1024, height = width / 2;
    const color = clayCanvas(width, height);
    const bump = clayCanvas(width, height);
    const colorContext = color.getContext("2d");
    const bumpContext = bump.getContext("2d");
    const pigment = colorContext.createImageData(width, height);
    const relief = bumpContext.createImageData(width, height);
    const scale = width / 360;
    const land = clayLandMask(countries, width, height);
    const raised = new Float32Array(width * height);
    const terrain = new Float32Array(width * height);
    const mountains = [
        [84, 32, 19, 7], [69, 40, 9, 11], [101, 33, 9, 10], [11, 46, 8, 5],
        [43, 41, 8, 5], [39, 7, 9, 16], [24, -25, 10, 8], [141, -5, 10, 4],
        [-112, 44, 12, 17], [-132, 58, 17, 10], [-78, -10, 6, 17],
        [-70, -33, 5, 18], [-41, 72, 15, 13], [15, -81, 60, 8],
    ];
    const heights = elevation && clayElevationPixels(elevation, width, height);
    const detailWidth = width * 2, detailHeight = height * 2;
    let detailedHeights;
    if (heights && elevation.naturalWidth >= detailWidth && elevation.naturalHeight >= detailHeight) {
        const detail = clayElevationPixels(elevation, detailWidth, detailHeight);
        if (detail) {
            // Preserve sea-level coastal land using the geographic mask, including
            // where the grayscale DEM has identical values on both sides of the shore.
            const coast = clayLandMask(countries, detailWidth, detailHeight);
            const profile = Float32Array.from({length: 256}, (_, value) =>
                (.007 + .091 * (value / 255) ** .94) * 65535 / 255);
            detailedHeights = new Uint16Array(detailWidth * detailHeight);
            for (let i = 0; i < detailedHeights.length; i++) {
                detailedHeights[i] = profile[detail[i * 4]] * coast[i * 4 + 3];
            }
        }
    }
    const longitudes = Array.from({length: width}, (_, x) => ((x + .5) / scale - 180) * Math.PI / 180);
    const cosLon = longitudes.map(lon => Math.cos(lon));
    const sinLon = longitudes.map(lon => Math.sin(lon));
    let random = 7919;
    for (let y = 0; y < height; y++) {
        const lat = 90 - (y + .5) / scale;
        const latitude = lat * Math.PI / 180;
        const horizontal = Math.cos(latitude);
        const vertical = Math.sin(latitude);
        for (let x = 0; x < width; x++) {
            const pixel = y * width + x, index = pixel * 4;
            const amount = land[index + 3] / 255;
            const lon = (x + .5) / scale - 180;
            const east = cosLon[x] * horizontal;
            const west = sinLon[x] * horizontal;
            const low = clayNoise(east * 34, west * 34, vertical * 34);
            let mountain = 0;
            if (amount && !heights) {
                for (const [cx, cy, sx, sy] of mountains) {
                    const dx = (lon - cx) / sx, dy = (lat - cy) / sy;
                    if (Math.abs(dx) < 2 && Math.abs(dy) < 2) {
                        mountain = Math.max(mountain, Math.exp(-2 * (dx * dx + dy * dy)));
                    }
                }
            }
            const elevation = heights ? heights[index] / 255 : low * .07 + mountain * (.3 + .7 * low);
            let folded = 0, displacement = 0;
            if (amount) {
                const warp = clayNoise(east * 13, west * 13, vertical * 13);
                folded = 1 - Math.abs(2 * clayNoise(east * 105 + warp * 3, west * 105, vertical * 105) - 1);
                const erosion = clayNoise(east * 208, west * 208 + warp * 4, vertical * 208);
                const ridges = (folded ** 2.3 * .65 + erosion * .35) * Math.sqrt(elevation);
                const baseHeight = amount * (.007 + .091 * elevation ** .94);
                const ridgeHeight = amount * .021 * ridges;
                displacement = baseHeight + ridgeHeight;
                raised[pixel] = detailedHeights ? ridgeHeight : displacement;
            }
            random = (Math.imul(random, 1664525) + 1013904223) >>> 0;
            const grit = random / 4294967296 - .5;
            const tone = (low - .5) * 4 + grit * 6 + amount * (elevation * 14 + folded * 3 - 1);
            pigment.data[index] = 188 + 40 * amount + tone;
            pigment.data[index + 1] = 180 + 37 * amount + tone;
            pigment.data[index + 2] = 169 + 31 * amount + tone;
            pigment.data[index + 3] = 255;
            terrain[pixel] = displacement + grit * (.00035 + amount * .002);
            const depth = 53 + Math.min(.68, terrain[pixel] * 5.5) * 178 + (low - .5) * 6 + grit * (3 + amount * 14);
            relief.data[index] = depth;
            relief.data[index + 1] = depth;
            relief.data[index + 2] = depth;
            relief.data[index + 3] = 255;
        }
    }
    colorContext.putImageData(pigment, 0, 0);
    bumpContext.putImageData(relief, 0, 0);

    function indexAt(x, y) {
        return Math.max(0, Math.min(height - 1, y)) * width + (x & (width - 1));
    }

    function pixelAt(u, v) {
        return indexAt(Math.floor(u * width), Math.floor(v * height));
    }

    function radiusAt(u, v) {
        const procedural = clayDisplacementSample(raised, width, height, u, v);
        const measured = detailedHeights ? clayDisplacementSample(detailedHeights, detailWidth, detailHeight, u, v) / 65535 : 0;
        const displacement = procedural + measured;
        // A single radius at each pole prevents longitude-dependent gaps.
        const pole = v < .5 ? 0 : .009;
        const blend = Math.min(1, Math.sin(Math.max(0, Math.min(1, v)) * Math.PI) * 32);
        return 1 + pole * (1 - blend) + displacement * blend;
    }

    const samplingWidth = detailedHeights ? detailWidth : width;
    const maps = {color, bump, pigment: pigment.data, terrain, width, height, samplingWidth, pixelAt, radiusAt};
    clayTerrainCache.textures.set(elevationKey, maps);
    return maps;
}

function clayNoise(x, y, z) {
    function sample(i, j, k) {
        let seed = Math.imul(i, 374761393) ^ Math.imul(j, 668265263) ^ Math.imul(k, 1446648777);
        seed = Math.imul(seed ^ (seed >>> 13), 1274126177);
        return ((seed ^ (seed >>> 16)) >>> 0) / 4294967295;
    }
    const i = Math.floor(x), j = Math.floor(y), k = Math.floor(z);
    const dx = x - i, dy = y - j, dz = z - k;
    const u = dx * dx * (3 - 2 * dx), v = dy * dy * (3 - 2 * dy), w = dz * dz * (3 - 2 * dz);
    const a = sample(i, j, k) * (1 - u) + sample(i + 1, j, k) * u;
    const b = sample(i, j + 1, k) * (1 - u) + sample(i + 1, j + 1, k) * u;
    const c = sample(i, j, k + 1) * (1 - u) + sample(i + 1, j, k + 1) * u;
    const d = sample(i, j + 1, k + 1) * (1 - u) + sample(i + 1, j + 1, k + 1) * u;
    return (a * (1 - v) + b * v) * (1 - w) + (c * (1 - v) + d * v) * w;
}

function clayTileGeometry(THREE, terrain, column, row, segments) {
    const geometry = new THREE.SphereGeometry(1, segments, segments,
        column * Math.PI / 6, Math.PI / 6, row * Math.PI / 6, Math.PI / 6);
    const {position, normal, uv} = geometry.attributes;
    const radial = new THREE.Vector3(), east = new THREE.Vector3(), south = new THREE.Vector3();
    const du = 1 / terrain.samplingWidth, dv = du * 2;
    for (let i = 0; i < position.count; i++) {
        const u = (column + (i % (segments + 1)) / segments) / 12;
        const v = (row + Math.floor(i / (segments + 1)) / segments) / 6;
        radial.fromBufferAttribute(position, i);
        const radius = terrain.radiusAt(u, v);
        position.setXYZ(i, radial.x * radius, radial.y * radius, radial.z * radius);
        uv.setXY(i, u, 1 - v);
        const cosLat = Math.sin(v * Math.PI);
        if (cosLat < .001) continue;
        const azimuth = u * 2 * Math.PI, polar = v * Math.PI;
        east.set(Math.sin(azimuth), 0, Math.cos(azimuth));
        south.set(-Math.cos(azimuth) * Math.cos(polar), -cosLat, Math.sin(azimuth) * Math.cos(polar));
        const eastSlope = (terrain.radiusAt(u + du, v) - terrain.radiusAt(u - du, v)) / (4 * Math.PI * du * cosLat);
        const southSlope = (terrain.radiusAt(u, v + dv) - terrain.radiusAt(u, v - dv)) / (2 * Math.PI * dv);
        radial.multiplyScalar(radius).addScaledVector(east, -eastSlope).addScaledVector(south, -southSlope).normalize();
        normal.setXYZ(i, radial.x, radial.y, radial.z);
    }
    geometry.computeBoundingSphere();
    return geometry;
}

function createClayWebGL(THREE, canvas, context, terrain, ports, routeMode) {
    const renderer = new THREE.WebGLRenderer({canvas, context, alpha: true, antialias: true});
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    renderer.shadowMap.autoUpdate = false;
    const scene = new THREE.Scene();
    const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, .1, 12);
    const color = new THREE.CanvasTexture(terrain.color);
    color.colorSpace = THREE.SRGBColorSpace;
    const bump = new THREE.CanvasTexture(terrain.bump);
    color.wrapS = bump.wrapS = THREE.RepeatWrapping;
    color.anisotropy = bump.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy());
    const material = new THREE.MeshStandardMaterial({
        map: color, bumpMap: bump, bumpScale: .007, roughness: .94, metalness: 0,
    });
    const tiles = [];
    const tileMeshes = [];
    for (let row = 0; row < 6; row++) {
        for (let column = 0; column < 12; column++) {
            const low = clayTileGeometry(THREE, terrain, column, row, 18);
            const mesh = new THREE.Mesh(low, material);
            mesh.castShadow = mesh.receiveShadow = true;
            scene.add(mesh);
            tiles.push({column, row, low, mesh, high: null});
            tileMeshes.push(mesh);
        }
    }
    const key = new THREE.DirectionalLight("#fff0dc", 2.25);
    key.castShadow = true;
    key.shadow.mapSize.set(1024, 1024);
    Object.assign(key.shadow.camera, {left: -1.25, right: 1.25, top: 1.25, bottom: -1.25, near: .3, far: 8});
    key.shadow.normalBias = .003;
    key.shadow.bias = -.00015;
    const fill = new THREE.DirectionalLight("#e1eaff", .32);
    scene.add(key, fill, new THREE.HemisphereLight("#fff8eb", "#887c71", .9));

    const base = new THREE.SphereGeometry(1, 14, 8);
    const post = new THREE.CylinderGeometry(.15, .19, 1, 10);
    const ring = new THREE.RingGeometry(.77, 1, 22);
    ring.rotateX(-Math.PI / 2);
    const hitGeometry = new THREE.SphereGeometry(1, 10, 6);
    const invisible = new THREE.MeshBasicMaterial({visible: false});
    const pinColors = {cargo: "#167D8D", context: "#788087"};
    const pinMaterials = Object.fromEntries(Object.entries(pinColors).map(([kind, color]) => [
        kind, new THREE.MeshStandardMaterial({color, roughness: .87, metalness: 0}),
    ]));
    const raycaster = new THREE.Raycaster();
    const upright = new THREE.Vector3(0, 1, 0);
    const beacons = ports.map(port => {
        const [x, y, z] = port.vector;
        const radial = new THREE.Vector3(x, z, -y);
        const u = .5 + Math.atan2(y, x) / (2 * Math.PI), v = .5 - Math.asin(z) / Math.PI;
        const anchor = new THREE.Vector3();
        const kind = port.hasCargo ? "cargo" : "context";
        const finish = pinMaterials[kind];
        const group = new THREE.Group();
        group.quaternion.setFromUnitVectors(upright, radial);
        const foot = new THREE.Mesh(base, finish);
        const shaft = new THREE.Mesh(post, finish);
        const head = new THREE.Mesh(base, finish);
        const glow = new THREE.Mesh(ring, new THREE.MeshBasicMaterial({
            color: pinColors[kind], transparent: true, opacity: .5, depthWrite: false, side: THREE.DoubleSide,
        }));
        glow.position.y = .008;
        group.add(foot, shaft, head, glow);
        const hit = new THREE.Mesh(hitGeometry, invisible);
        hit.userData.port = port;
        scene.add(group, hit);
        return {port, group, foot, shaft, head, glow, hit, anchor, radial, u, v};
    });
    const hitTargets = beacons.map(beacon => beacon.hit);
    const pointer = new THREE.Vector2();
    const screen = new THREE.Vector3();
    const forward = new THREE.Vector3(), right = new THREE.Vector3(), up = new THREE.Vector3();
    let width = 0, height = 0, radius = 0;
    let lastView = [];
    let detailed = false;

    function updateTiles() {
        // Use a shared density across visible tiles so adjoining edges share vertices.
        // Hysteresis avoids rebuilding tile state repeatedly near the zoom threshold.
        const detailThreshold = Math.min(900, width * 1.85);
        detailed = radius >= detailThreshold * (detailed ? .84 : 1);
        for (const tile of tiles) {
            const {low, mesh, row, column} = tile;
            const bounds = low.boundingSphere;
            const isNearSide = bounds.center.dot(forward) + bounds.radius >= 0;
            mesh.visible = isNearSide;
            // Expand the bound by the unsampled terrain height to keep the denser
            // mesh in use throughout the viewport, including at its edge.
            const padding = bounds.radius + .08;
            const x = bounds.center.dot(right), y = bounds.center.dot(up);
            const nearby = detailed && isNearSide &&
                x + padding >= camera.left && x - padding <= camera.right &&
                y + padding >= camera.bottom && y - padding <= camera.top;
            if (nearby) tile.high ??= clayTileGeometry(THREE, terrain, column, row, 54);
            mesh.geometry = nearby ? tile.high : low;
        }
        for (const beacon of beacons) {
            const {u, v, group, anchor, radial} = beacon;
            if (radial.dot(forward) <= .05) continue;
            const column = Math.min(11, Math.floor(u * 12)), row = Math.min(5, Math.floor(v * 6));
            const tile = tiles[row * 12 + column].mesh;
            if (beacon.surface === tile.geometry) continue;
            beacon.surface = tile.geometry;
            raycaster.ray.origin.copy(radial).multiplyScalar(2);
            raycaster.ray.direction.copy(radial).negate();
            const hit = raycaster.intersectObject(tile, false)[0];
            anchor.copy(hit?.point ?? radial);
            if (!hit) anchor.multiplyScalar(terrain.radiusAt(u, v));
            group.position.copy(anchor);
        }
    }

    function updateBeacons(hot, selected, pulse, idlePulse) {
        for (const [index, {port, group, foot, shaft, head, glow, hit, anchor, radial}] of beacons.entries()) {
            const active = port === hot || port.code === selected;
            const size = ((routeMode && !port.detail ? 3 : 4.5) + (active ? 1.5 : 0)) / radius;
            const length = Math.min(.018, 4 / radius) + ((active ? 22 : 13) / radius);
            foot.scale.set(size, size * .36, size);
            shaft.position.y = length / 2;
            shaft.scale.set(size, length, size);
            head.position.y = length;
            head.scale.setScalar(size * .50);
            const drift = idlePulse === null ? 0 : Math.sin(idlePulse + index * .86);
            const glowSize = port === hot ? 1.65 + pulse : (active ? 1.65 : 1.36) + drift * .14;
            glow.scale.setScalar(size * glowSize);
            glow.material.opacity = port === hot ? .78 * (1 - pulse * .8) : (active ? .6 : .28) + drift * .08;
            hit.position.copy(anchor).addScaledVector(radial, length * .6);
            const hitSize = (routeMode && !port.detail ? 8 : 12) / radius;
            hit.scale.setScalar(hitSize);
            screen.copy(anchor).addScaledVector(radial, length).project(camera);
            port.x = (screen.x + 1) * width / 2;
            port.y = (1 - screen.y) * height / 2;
            port.visible = radial.dot(forward) > .05 &&
                port.x >= 0 && port.x <= width && port.y >= 0 && port.y <= height;
            group.visible = port.visible;
        }
    }

    function positionCamera(view) {
        if (width !== view.width || height !== view.height) {
            ({width, height} = view);
            renderer.setSize(width, height, false);
        }
        const {latitude, longitude, offset} = view;
        radius = view.radius;
        forward.set(Math.cos(latitude) * Math.cos(longitude), Math.sin(latitude), -Math.cos(latitude) * Math.sin(longitude));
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
        updateTiles();
        key.position.copy(forward).multiplyScalar(2.2).addScaledVector(right, -3.8).addScaledVector(up, 3.3);
        fill.position.copy(forward).multiplyScalar(2).addScaledVector(right, 3).addScaledVector(up, .7);
        renderer.shadowMap.needsUpdate = true;
    }

    return {
        draw(view) {
            const {latitude, longitude, offset, hot, selected, pulse, idlePulse} = view;
            const nextView = [view.width, view.height, view.radius, latitude, longitude, offset];
            if (nextView.some((value, index) => value !== lastView[index])) {
                positionCamera(view);
                lastView = nextView;
            }
            updateBeacons(hot, selected, pulse, idlePulse);
            renderer.render(scene, camera);
        },
        pick(x, y, touch) {
            pointer.set(2 * x / width - 1, 1 - 2 * y / height);
            raycaster.setFromCamera(pointer, camera);
            const candidates = hitTargets.filter(target => target.userData.port.visible);
            const hitRadius = touch ? 23 : 16;
            for (const target of candidates) {
                target.scale.setScalar(hitRadius / radius);
                target.updateMatrixWorld();
            }
            const matches = raycaster.intersectObjects(candidates, false);
            if (!matches.length) return null;
            const surface = raycaster.intersectObjects(tileMeshes.filter(mesh => mesh.visible), false)[0];
            const visible = matches.filter(hit => !surface || hit.distance <= surface.distance + .008);
            visible.sort((a, b) => {
                const pa = a.object.userData.port, pb = b.object.userData.port;
                return Math.hypot(x - pa.x, y - pa.y) - Math.hypot(x - pb.x, y - pb.y);
            });
            return visible[0]?.object.userData.port ?? null;
        },
        destroy() {
            for (const {low, high} of tiles) {
                low.dispose();
                high?.dispose();
            }
            for (const resource of [color, bump, material, base, post, ring, hitGeometry, invisible, ...Object.values(pinMaterials)]) {
                resource.dispose();
            }
            for (const {glow} of beacons) glow.material.dispose();
            key.shadow.dispose();
            renderer.dispose();
        },
    };
}

/* Render the same geographic texture while Three loads or WebGL is unavailable. */
function createClayFallback(canvas, terrain) {
    const context = canvas.getContext("2d");
    const image = clayCanvas(1, 1);
    const raster = image.getContext("2d");
    const fogColor = [146, 133, 116];
    let frame, previous = [];
    return {
        draw({width, height, radius, longitude, latitude, offset}) {
            const view = [width, height, radius, longitude, latitude, offset];
            if (view.every((value, index) => previous[index] === value)) return;
            previous = view;
            const ratio = Math.min(2, window.devicePixelRatio || 1);
            canvas.width = Math.round(width * ratio);
            canvas.height = Math.round(height * ratio);
            const columns = Math.min(640, Math.ceil(width));
            const rows = Math.max(1, Math.round(height * columns / width));
            if (image.width !== columns || image.height !== rows || !frame) {
                image.width = columns;
                image.height = rows;
                frame = raster.createImageData(columns, rows);
            }
            frame.data.fill(0);
            const stride = width / columns;
            const sinLat = Math.sin(latitude), cosLat = Math.cos(latitude);
            const d = stride / radius;
            for (let row = 0; row < rows; row++) {
                const y = (height / 2 + offset - (row + .5) * stride) / radius;
                for (let col = 0; col < columns; col++) {
                    const x = ((col + .5) * stride - width / 2) / radius;
                    const distance = Math.hypot(x, y);
                    if (distance > 1 + d) continue;
                    const z = Math.sqrt(Math.max(0, 1 - x * x - y * y));
                    const lat = Math.asin(Math.max(-1, Math.min(1, y * cosLat + z * sinLat)));
                    const lon = longitude + Math.atan2(x, z * cosLat - y * sinLat);
                    const u = .5 + lon / (2 * Math.PI), v = .5 - lat / Math.PI;
                    const cell = terrain.pixelAt(u, v);
                    const east = terrain.pixelAt(u + 2 / terrain.width, v);
                    const north = terrain.pixelAt(u, v - 2 / terrain.height);
                    const slope = terrain.terrain[north] - terrain.terrain[east];
                    const light = .78 + .24 * Math.max(0, -.56 * x + .52 * y + .64 * z) + slope * 5;
                    const fog = .10 * (1 - z) ** 1.7;
                    const output = 4 * (row * columns + col);
                    for (let channel = 0; channel < 3; channel++) {
                        frame.data[output + channel] = terrain.pigment[cell * 4 + channel] * light * (1 - fog) +
                            fogColor[channel] * fog;
                    }
                    frame.data[output + 3] = 255 * Math.max(0, Math.min(1, .5 + (1 - distance) / d));
                }
            }
            raster.putImageData(frame, 0, 0);
            context.drawImage(image, 0, 0, canvas.width, canvas.height);
        },
        destroy() {},
    };
}
