let clayThree;

function clayCanvas(width, height) {
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    return canvas;
}

function clayTerrain(countries, elevation) {
    const width = 1024, height = width / 2;
    const mask = clayCanvas(width, height).getContext("2d");
    const color = clayCanvas(width, height);
    const bump = clayCanvas(width, height);
    const colorContext = color.getContext("2d");
    const bumpContext = bump.getContext("2d");
    const pigment = colorContext.createImageData(width, height);
    const relief = bumpContext.createImageData(width, height);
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
    const land = mask.getImageData(0, 0, width, height).data;
    const raised = new Float32Array(width * height);
    const terrain = new Float32Array(width * height);
    const mountains = [
        [84, 32, 19, 7], [69, 40, 9, 11], [101, 33, 9, 10], [11, 46, 8, 5],
        [43, 41, 8, 5], [39, 7, 9, 16], [24, -25, 10, 8], [141, -5, 10, 4],
        [-112, 44, 12, 17], [-132, 58, 17, 10], [-78, -10, 6, 17],
        [-70, -33, 5, 18], [-41, 72, 15, 13], [15, -81, 60, 8],
    ];
    let heights;
    if (elevation) {
        const reader = clayCanvas(width, height).getContext("2d");
        try {
            reader.drawImage(elevation, 0, 0, width, height);
            heights = reader.getImageData(0, 0, width, height).data;
        } catch {
            // Cross-origin images can load without permission to read their pixels.
        }
    }
    let random = 7919;
    for (let y = 0; y < height; y++) {
        const lat = 90 - y / scale;
        for (let x = 0; x < width; x++) {
            const pixel = y * width + x, index = pixel * 4;
            const amount = land[index + 3] / 255;
            const lon = x / scale - 180;
            const low = (Math.sin(x * .086 + Math.sin(y * .12)) * Math.cos(y * .11) + 1) / 2;
            let ridge = 0;
            if (amount && !heights) {
                for (const [cx, cy, sx, sy] of mountains) {
                    const dx = (lon - cx) / sx, dy = (lat - cy) / sy;
                    if (Math.abs(dx) < 2 && Math.abs(dy) < 2) {
                        ridge = Math.max(ridge, Math.exp(-2 * (dx * dx + dy * dy)));
                    }
                }
            }
            const elevation = heights ? heights[index] / 255 : low * .08 + ridge * (.35 + .65 * low);
            raised[pixel] = amount * (.013 + .045 * elevation);
            random = (Math.imul(random, 1664525) + 1013904223) >>> 0;
            const grit = random / 4294967296 - .5;
            const grain = (low - .5) * 2 + grit * 7;
            const tone = grain + amount * (elevation * 5 - 1);
            pigment.data[index] = 214 + 18 * amount + tone;
            pigment.data[index + 1] = 206 + 18 * amount + tone;
            pigment.data[index + 2] = 198 + 18 * amount + tone;
            pigment.data[index + 3] = 255;
            terrain[pixel] = raised[pixel] + grit * .0015;
            const depth = 28 + Math.min(1, terrain[pixel] * 14) * 205;
            relief.data[index] = depth;
            relief.data[index + 1] = depth;
            relief.data[index + 2] = depth;
            relief.data[index + 3] = 255;
        }
    }
    colorContext.putImageData(pigment, 0, 0);
    bumpContext.putImageData(relief, 0, 0);

    function pixelAt(u, v) {
        const x = (Math.floor(u * width) % width + width) % width;
        const y = Math.max(0, Math.min(height - 1, Math.floor(v * height)));
        return y * width + x;
    }

    function radiusAt(u, v) {
        const x = u * width - .5, y = v * height - .5;
        const left = Math.floor(x), top = Math.floor(y);
        const fx = x - left, fy = y - top;
        const a = raised[pixelAt((left + .5) / width, (top + .5) / height)];
        const b = raised[pixelAt((left + 1.5) / width, (top + .5) / height)];
        const c = raised[pixelAt((left + .5) / width, (top + 1.5) / height)];
        const d = raised[pixelAt((left + 1.5) / width, (top + 1.5) / height)];
        return 1 + (a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + d * fx) * fy;
    }
    return {color, bump, pigment: pigment.data, terrain, width, height, pixelAt, radiusAt};
}

function createClayWebGL(THREE, canvas, context, terrain, ports, routeMode) {
    const renderer = new THREE.WebGLRenderer({canvas, context, alpha: true, antialias: true});
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    renderer.shadowMap.autoUpdate = false;
    const scene = new THREE.Scene();
    scene.fog = new THREE.Fog("#dcd5ce", 3.85, 6);
    const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, .1, 12);
    const segments = 128;
    const geometry = new THREE.SphereGeometry(1, segments, segments);
    const position = geometry.attributes.position;
    const uv = geometry.attributes.uv;
    for (let i = 0; i < position.count; i++) {
        const v = 1 - uv.getY(i);
        const poleRadius = v < .5 ? 1 : 1.013;
        const blend = Math.min(1, Math.sin(v * Math.PI) * 20);
        const radius = poleRadius + (terrain.radiusAt(uv.getX(i), v) - poleRadius) * blend;
        position.setXYZ(i, position.getX(i) * radius, position.getY(i) * radius, position.getZ(i) * radius);
    }
    geometry.computeVertexNormals();
    const normals = geometry.attributes.normal;
    const seamNormal = new THREE.Vector3();
    for (let row = 1; row < segments; row++) {
        const left = row * (segments + 1), right = left + segments;
        seamNormal.set(
            normals.getX(left) + normals.getX(right),
            normals.getY(left) + normals.getY(right),
            normals.getZ(left) + normals.getZ(right),
        ).normalize();
        normals.setXYZ(left, seamNormal.x, seamNormal.y, seamNormal.z);
        normals.setXYZ(right, seamNormal.x, seamNormal.y, seamNormal.z);
    }
    const color = new THREE.CanvasTexture(terrain.color);
    color.colorSpace = THREE.SRGBColorSpace;
    const bump = new THREE.CanvasTexture(terrain.bump);
    color.wrapS = bump.wrapS = THREE.RepeatWrapping;
    const earth = new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({
        map: color, bumpMap: bump, bumpScale: .008, roughness: .92, metalness: 0,
    }));
    earth.castShadow = earth.receiveShadow = true;
    scene.add(earth);
    const key = new THREE.DirectionalLight("#fff1e0", 2.0);
    key.castShadow = true;
    key.shadow.mapSize.set(1024, 1024);
    Object.assign(key.shadow.camera, {left: -1.3, right: 1.3, top: 1.3, bottom: -1.3, near: .3, far: 8});
    key.shadow.normalBias = .011;
    key.shadow.bias = -.0002;
    const fill = new THREE.DirectionalLight("#dce5fa", .65);
    scene.add(key, fill, new THREE.HemisphereLight("#fff9f1", "#a29b9d", 1.55));

    const base = new THREE.SphereGeometry(1, 14, 8);
    const post = new THREE.CylinderGeometry(.15, .19, 1, 10);
    const ring = new THREE.RingGeometry(.77, 1, 22);
    ring.rotateX(-Math.PI / 2);
    const hitGeometry = new THREE.SphereGeometry(1, 10, 6);
    const invisible = new THREE.MeshBasicMaterial({visible: false});
    const finish = new THREE.MeshStandardMaterial({color: "#a56844", roughness: .91, metalness: 0});
    const accent = new THREE.MeshStandardMaterial({color: "#713a24", roughness: .9, metalness: 0});
    const raycaster = new THREE.Raycaster();
    const upright = new THREE.Vector3(0, 1, 0);
    const beacons = ports.map(port => {
        const [x, y, z] = port.vector;
        const radial = new THREE.Vector3(x, z, -y);
        raycaster.set(radial.clone().multiplyScalar(2), radial.clone().negate());
        const landing = raycaster.intersectObject(earth, false)[0];
        const anchor = landing?.point ?? radial;
        const normal = landing?.normal?.normalize() ?? radial;
        const group = new THREE.Group();
        group.position.copy(anchor);
        group.quaternion.setFromUnitVectors(upright, normal);
        const foot = new THREE.Mesh(base, finish);
        const shaft = new THREE.Mesh(post, accent);
        const head = new THREE.Mesh(base, finish);
        const glow = new THREE.Mesh(ring, new THREE.MeshBasicMaterial({
            color: "#9a4f31", transparent: true, opacity: .5, depthWrite: false, side: THREE.DoubleSide,
        }));
        glow.position.y = .008;
        group.add(foot, shaft, head, glow);
        const hit = new THREE.Mesh(hitGeometry, invisible);
        hit.userData.port = port;
        scene.add(group, hit);
        return {port, group, foot, shaft, head, glow, hit, anchor, normal, radial};
    });
    const hitTargets = beacons.map(beacon => beacon.hit);
    const pointer = new THREE.Vector2();
    const screen = new THREE.Vector3();
    const forward = new THREE.Vector3(), right = new THREE.Vector3(), up = new THREE.Vector3();
    let width = 0, height = 0, radius = 0;
    let lastView = [];

    function updateBeacons(hot, selected, pulse, idlePulse) {
        for (const [index, {port, group, foot, shaft, head, glow, hit, anchor, normal, radial}] of beacons.entries()) {
            const active = port === hot || port.code === selected;
            const size = ((routeMode && !port.detail ? 3 : 4.5) + (active ? 1.5 : 0)) / radius;
            const length = .009 + ((active ? 18 : 10) / radius);
            foot.scale.set(size, size * .36, size);
            shaft.position.y = length / 2;
            shaft.scale.set(size, length, size);
            head.position.y = length;
            head.scale.setScalar(size * .50);
            const drift = idlePulse === null ? 0 : Math.sin(idlePulse + index * .86);
            const glowSize = port === hot ? 1.65 + pulse : (active ? 1.65 : 1.36) + drift * .14;
            glow.scale.setScalar(size * glowSize);
            glow.material.opacity = port === hot ? .78 * (1 - pulse * .8) : (active ? .6 : .28) + drift * .08;
            hit.position.copy(anchor).addScaledVector(normal, length * .6);
            const hitSize = (routeMode && !port.detail ? 8 : 12) / radius;
            hit.scale.setScalar(hitSize);
            screen.copy(anchor).addScaledVector(normal, length).project(camera);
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
        key.position.copy(forward).multiplyScalar(3.5).addScaledVector(right, -2.5).addScaledVector(up, 3.3);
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
            const surface = raycaster.intersectObject(earth, false)[0];
            const visible = matches.filter(hit => !surface || hit.distance <= surface.distance + .008);
            visible.sort((a, b) => {
                const pa = a.object.userData.port, pb = b.object.userData.port;
                return Math.hypot(x - pa.x, y - pa.y) - Math.hypot(x - pb.x, y - pb.y);
            });
            return visible[0]?.object.userData.port ?? null;
        },
        destroy() {
            for (const resource of [geometry, color, bump, earth.material, base, post, ring, hitGeometry, invisible, finish, accent]) {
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
    const fogColor = [220, 213, 206];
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
                    const light = .83 + .17 * Math.max(0, -.42 * x + .52 * y + .72 * z) + slope * 4.5;
                    const fog = .24 * (1 - z) ** 1.7;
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
