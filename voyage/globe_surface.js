let clayThree;
let clayTerrainCache;
const clayCountryKeys = new WeakMap();
const clayRows = 720;
const clayStep = Math.PI / clayRows;
const clayFootprint = clayStep * .55;
const clayTileAngle = Math.PI / 24;
const clayTiles = Array.from({length: 24 * 48}, (_, index) => {
    const row = Math.floor(index / 48), column = index % 48;
    return {
        row, column,
        center: clayDirection((column + .5) / 48, (row + .5) / 24),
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
    border.lineWidth = .85;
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

function clayElevationPixels(image, width, height) {
    if (!image) return null;
    const reader = clayCanvas(width, height).getContext("2d");
    try {
        reader.drawImage(image, 0, 0, width, height);
        return reader.getImageData(0, 0, width, height).data;
    } catch {
        return null;
    }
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
    const width = 2048, height = width / 2;
    const overview = clayCanvas(width, height), close = clayCanvas(width, height);
    const overviewContext = overview.getContext("2d"), closeContext = close.getContext("2d");
    const slate = overviewContext.createImageData(width, height);
    const clay = closeContext.createImageData(width, height);
    const [land, border] = clayGeography(countries, width, height);
    const measurements = clayElevationPixels(elevation, width, height);
    const heights = new Float32Array(width * height);
    const heightProfile = Float32Array.from({length: 256}, (_, value) => .0016 + .058 * (value / 255) ** 1.06);
    for (let i = 0; i < heights.length; i++) {
        const index = i * 4;
        const amount = land[index + 3] / 255;
        const line = border[index + 3] / 255;
        const measured = measurements ? measurements[index] : 0;
        heights[i] = heightProfile[measured];
        slate.data[index] = 35 + amount * 34 + line * 13;
        slate.data[index + 1] = 46 + amount * 34 + line * 13;
        slate.data[index + 2] = 61 + amount * 34 + line * 13;
        slate.data[index + 3] = 255;
        clay.data[index] = 178 + amount * 39;
        clay.data[index + 1] = 171 + amount * 35;
        clay.data[index + 2] = 161 + amount * 31;
        clay.data[index + 3] = 255;
    }
    overviewContext.putImageData(slate, 0, 0);
    closeContext.putImageData(clay, 0, 0);

    function pixelAt(u, v) {
        const row = Math.max(0, Math.min(height - 1, Math.floor(v * height)));
        return row * width + (Math.floor(u * width) & (width - 1));
    }

    function columnHeight(u, v) {
        const i = pixelAt(u, v);
        if (land[i * 4 + 3] < 128) return 0;
        const x = u * width - .5, y = v * height - .5;
        const left = Math.floor(x), upper = Math.floor(y);
        const dx = x - left, dy = y - upper;
        const a = left & (width - 1), b = (left + 1) & (width - 1);
        const top = Math.max(0, Math.min(height - 1, upper)) * width;
        const bottom = Math.max(0, Math.min(height - 1, upper + 1)) * width;
        return (heights[top + a] * (1 - dx) + heights[top + b] * dx) * (1 - dy) +
            (heights[bottom + a] * (1 - dx) + heights[bottom + b] * dx) * dy;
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

    const maps = {overview, close, slate: slate.data, clay: clay.data, width, height, columnHeight, radiusAt};
    clayTerrainCache.textures.set(elevationKey, maps);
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
    const pad = clayTileAngle / Math.sqrt(2) + .061;
    return z >= -pad && Math.abs(x) <= view.width / (2 * view.radius) + pad &&
        Math.abs(y - view.offset / view.radius) <= view.height / (2 * view.radius) + pad;
}

function clayVisitTile(terrain, tile, visit) {
    for (let row = tile.row * 30; row < (tile.row + 1) * 30; row++) {
        const v = (row + .5) / clayRows;
        const across = clayRowWidth(row), shift = clayRowShift(row);
        const start = Math.ceil(tile.column * across / 48 - shift);
        const end = Math.ceil((tile.column + 1) * across / 48 - shift);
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

function clayGlowTexture(THREE) {
    const canvas = clayCanvas(64, 64);
    const context = canvas.getContext("2d");
    const gradient = context.createRadialGradient(32, 32, 1, 32, 32, 31);
    gradient.addColorStop(0, "rgba(255,255,255,.9)");
    gradient.addColorStop(.26, "rgba(255,255,255,.52)");
    gradient.addColorStop(.57, "rgba(255,255,255,.17)");
    gradient.addColorStop(1, "rgba(255,255,255,0)");
    context.fillStyle = gradient;
    context.fillRect(0, 0, 64, 64);
    return new THREE.CanvasTexture(canvas);
}

function createClayWebGL(THREE, canvas, context, terrain, ports, routeMode) {
    const renderer = new THREE.WebGLRenderer({canvas, context, alpha: true, antialias: true});
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
    const scene = new THREE.Scene();
    const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, .1, 12);
    const overview = new THREE.CanvasTexture(terrain.overview);
    const close = new THREE.CanvasTexture(terrain.close);
    for (const texture of [overview, close]) {
        texture.colorSpace = THREE.SRGBColorSpace;
        texture.wrapS = THREE.RepeatWrapping;
        texture.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy());
    }
    const terrainBlend = {value: 0};
    const material = new THREE.MeshStandardMaterial({map: overview, roughness: 1});
    material.onBeforeCompile = shader => {
        Object.assign(shader.uniforms, {clayMap: {value: close}, clayBlend: terrainBlend});
        shader.fragmentShader = "uniform sampler2D clayMap; uniform float clayBlend;\n" + shader.fragmentShader;
        shader.fragmentShader = shader.fragmentShader.replace("#include <map_fragment>", `
            vec4 slateColor = texture2D(map, vMapUv);
            vec4 clayColor = texture2D(clayMap, vMapUv);
            diffuseColor *= mix(slateColor, clayColor, clayBlend);
        `);
    };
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
            const warmth = clayTone(u, v, elevation);
            tone.setRGB(warmth, warmth * .93, warmth * .83);
            mesh.setColorAt(index, tone);
        }
        // Visibility is determined by the tile's full-height extent.
        mesh.frustumCulled = false;
        scene.add(mesh);
        return mesh;
    }

    function updateColumns(view) {
        relief = view.relief ?? 0;
        terrainBlend.value = relief;
        prismMaterial.color.setRGB(.11 + .89 * relief, .15 + .85 * relief, .23 + .77 * relief);
        activeTiles.forEach(mesh => { mesh.visible = false; });
        activeTiles = [];
        if (relief <= 0) return;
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
        const limit = Math.max(180, activeTiles.length);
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

    const base = new THREE.SphereGeometry(1, 14, 8);
    const post = new THREE.CylinderGeometry(.15, .19, 1, 10);
    const halo = clayGlowTexture(THREE);
    const hitGeometry = new THREE.SphereGeometry(1, 10, 6);
    const invisible = new THREE.MeshBasicMaterial({visible: false});
    const cargoFinish = new THREE.MeshStandardMaterial({
        color: "#167d8d", roughness: .72, emissive: "#167784", emissiveIntensity: .72,
    });
    const contextFinish = new THREE.MeshStandardMaterial({color: "#7c8a95", roughness: .87});
    const raycaster = new THREE.Raycaster();
    const upright = new THREE.Vector3(0, 1, 0);
    const beacons = ports.map(port => {
        const [x, y, z] = port.vector;
        const radial = new THREE.Vector3(x, z, -y);
        const u = .5 + Math.atan2(y, x) / (2 * Math.PI), v = .5 - Math.asin(z) / Math.PI;
        const group = new THREE.Group();
        group.quaternion.setFromUnitVectors(upright, radial);
        const finish = port.hasCargo ? cargoFinish : contextFinish;
        const foot = new THREE.Mesh(base, finish);
        const shaft = new THREE.Mesh(post, finish);
        const head = new THREE.Mesh(base, finish);
        let glow;
        if (port.hasCargo) {
            glow = new THREE.Sprite(new THREE.SpriteMaterial({
                map: halo, color: "#55e9ff", transparent: true, depthWrite: false,
                blending: THREE.AdditiveBlending,
            }));
            group.add(glow);
        }
        group.add(foot, shaft, head);
        const hit = new THREE.Mesh(hitGeometry, invisible);
        hit.userData.port = port;
        scene.add(group, hit);
        return {port, group, foot, shaft, head, glow, hit, radial, u, v};
    });
    const hitTargets = beacons.map(beacon => beacon.hit);
    const pointer = new THREE.Vector2();
    const screen = new THREE.Vector3(), headPosition = new THREE.Vector3();

    function updateBeacons(hot, selected, pulse, idlePulse) {
        for (const [index, {port, group, foot, shaft, head, glow, hit, radial, u, v}] of beacons.entries()) {
            const active = port === hot || port.code === selected;
            const size = 2 * ((routeMode && !port.detail ? 3 : 4.5) + (active ? 1.5 : 0)) / radius;
            const length = 2 * (Math.min(.018, 4 / radius) + (active ? 22 : 13) / radius);
            group.position.copy(radial).multiplyScalar(terrain.radiusAt(u, v, relief));
            foot.scale.set(size, size * .36, size);
            shaft.position.y = length / 2;
            shaft.scale.set(size, length, size);
            head.position.y = length;
            head.scale.setScalar(size * .50);
            if (glow) {
                const drift = idlePulse == null ? 0 : Math.sin(idlePulse + index * .86);
                glow.position.y = length;
                glow.scale.setScalar(size * ((active ? 4.5 : 3.8) + drift * .22 + (port === hot ? pulse : 0)));
                glow.material.opacity = (active ? .98 : .84) + drift * .08;
            }
            hit.position.copy(group.position).addScaledVector(radial, length * .72);
            hit.scale.setScalar((routeMode && !port.detail ? 12 : 18) / radius);
            headPosition.copy(group.position).addScaledVector(radial, length);
            screen.copy(headPosition).project(camera);
            port.x = (screen.x + 1) * width / 2;
            port.y = (1 - screen.y) * height / 2;
            port.visible = radial.dot(forward) > .05 &&
                port.x >= 0 && port.x <= width && port.y >= 0 && port.y <= height &&
                clayVisibleFrom(terrain, headPosition.toArray(), forward.toArray(), relief);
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
            const {latitude, longitude, offset, hot, selected, pulse, idlePulse} = view;
            const nextView = [view.width, view.height, view.radius, latitude, longitude, offset, view.relief];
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
            const hitRadius = touch ? 26 : 19;
            for (const target of candidates) {
                target.scale.setScalar(hitRadius / radius);
                target.updateMatrixWorld();
            }
            const visible = raycaster.intersectObjects(candidates, false).filter(hit => {
                const point = hit.point;
                return point.length() >= .999 && clayVisibleFrom(terrain, point.toArray(), forward.toArray(), relief);
            });
            visible.sort((a, b) => {
                const pa = a.object.userData.port, pb = b.object.userData.port;
                return Math.hypot(x - pa.x, y - pa.y) - Math.hypot(x - pb.x, y - pb.y);
            });
            return visible[0]?.object.userData.port ?? null;
        },
        destroy() {
            for (const mesh of tiles.values()) mesh?.dispose();
            for (const resource of [
                overview, close, material, sphere.geometry, prism, prismMaterial, base, post, halo,
                hitGeometry, invisible, cargoFinish, contextFinish,
            ]) resource.dispose();
            for (const {glow} of beacons) glow?.material.dispose();
            renderer.dispose();
        },
    };
}

function clayTone(u, v, elevation) {
    const grain = Math.sin(u * 51673.72 + v * 48239.21) * .022;
    return .61 + Math.min(.13, elevation * 2.2) + grain;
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
            context.fillStyle = `rgb(${tone}, ${Math.round(tone * .94)}, ${Math.round(tone * .86)})`;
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
            const tone = Math.round(76 * (1 - relief) + relief * 215 * (clayTone(u, v, elevation) / .65) * (.87 + .13 * z));
            for (let i = 0; i < corners.length; i++) {
                const [dx, dy] = corners[i], [ex, ey] = corners[(i + 1) % corners.length];
                // The projected winding of each wall determines whether it faces the viewer.
                if ((ex - dx) * (ty - by) - (ey - dy) * (tx - bx) >= 0) continue;
                const shade = Math.round(tone * (.77 + .13 * (1 + (ey - dy) / (2 * footprint))));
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
            const columns = Math.min(relief > 0 ? 640 : 860, Math.ceil(width));
            const rows = Math.max(1, Math.round(height * columns / width));
            if (image.width !== columns || image.height !== rows || !frame) {
                image.width = columns;
                image.height = rows;
                frame = raster.createImageData(columns, rows);
            }
            frame.data.fill(0);
            const stride = width / columns, step = stride / radius;
            const sinLat = Math.sin(latitude), cosLat = Math.cos(latitude);
            const {slate, clay, width: mapWidth, height: mapHeight} = terrain;
            for (let row = 0; row < rows; row++) {
                const y = (height / 2 + offset - (row + .5) * stride) / radius;
                for (let column = 0; column < columns; column++) {
                    const x = ((column + .5) * stride - width / 2) / radius;
                    const distance = Math.hypot(x, y);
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
                        const overviewTone = slate[aa + channel] * wa + slate[ab + channel] * wb +
                            slate[ba + channel] * wc + slate[bb + channel] * wd;
                        const closeTone = relief > 0 ? clay[aa + channel] * wa + clay[ab + channel] * wb +
                            clay[ba + channel] * wc + clay[bb + channel] * wd : 0;
                        frame.data[output + channel] = (overviewTone * (1 - relief) + closeTone * relief) * light;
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
