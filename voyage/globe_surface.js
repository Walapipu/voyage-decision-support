/* Rasterise the bundled countries once, then sample the same map as the globe rotates. */
function globeLandTexture(countries, size) {
    const texture = document.createElement("canvas");
    texture.width = size;
    texture.height = size / 2;
    const context = texture.getContext("2d");
    const scale = size / 360;
    const x = longitude => (longitude + 180) * scale;
    const y = latitude => (90 - latitude) * scale;

    const borders = new Path2D();
    for (const {geometry} of countries.features) {
        const polygons = geometry.type === "MultiPolygon" ? geometry.coordinates : [geometry.coordinates];
        for (const rings of polygons) {
            const land = new Path2D();
            for (const ring of rings) {
                ring.forEach(([lon, lat], index) => {
                    const previous = ring[index - 1];
                    if (!previous) {
                        land.moveTo(x(lon), y(lat));
                        borders.moveTo(x(lon), y(lat));
                        return;
                    }
                    land.lineTo(x(lon), y(lat));
                    // The world file splits some polygons at the antimeridian.
                    // Fill that seam without drawing it as a country border.
                    const seam = Math.abs(lon) === 180 && Math.abs(previous[0]) === 180;
                    const polarEdge = Math.abs(lat) === 90 && lat === previous[1];
                    if (seam || polarEdge) borders.moveTo(x(lon), y(lat));
                    else borders.lineTo(x(lon), y(lat));
                });
                land.closePath();
            }
            context.fillStyle = "#b88422";
            context.fill(land, "evenodd");
        }
    }

    context.lineJoin = "round";
    context.lineCap = "round";
    for (const [width, colour] of [[.75, "rgba(255,194,73,.12)"], [.35, "rgba(255,194,73,.26)"], [.11, "#f4cb7c"]]) {
        context.lineWidth = width * scale;
        context.strokeStyle = colour;
        context.stroke(borders);
    }
    return texture;
}


function createGlobeSurface(canvas, countries) {
    const gl = canvas.getContext("webgl2", {alpha: true, antialias: false, premultipliedAlpha: false});
    if (!gl) return createGlobeSurface2D(canvas, globeLandTexture(countries, 1024));

    const textureCanvas = globeLandTexture(countries, Math.min(4096, gl.getParameter(gl.MAX_TEXTURE_SIZE)));
    const texture = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, texture);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, textureCanvas);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.REPEAT);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.generateMipmap(gl.TEXTURE_2D);

    function shader(type, source) {
        const result = gl.createShader(type);
        gl.shaderSource(result, source);
        gl.compileShader(result);
        if (!gl.getShaderParameter(result, gl.COMPILE_STATUS)) {
            const message = gl.getShaderInfoLog(result);
            gl.deleteShader(result);
            throw new Error(message);
        }
        return result;
    }

    const vertex = shader(gl.VERTEX_SHADER, `#version 300 es
        void main() {
            // One triangle covers the viewport without a vertex buffer.
            vec2 corner = vec2(float((gl_VertexID << 1) & 2), float(gl_VertexID & 2));
            gl_Position = vec4(corner * 2.0 - 1.0, 0.0, 1.0);
        }
    `);
    const fragment = shader(gl.FRAGMENT_SHADER, `#version 300 es
        precision highp float;
        uniform sampler2D land;
        uniform vec2 centre;
        uniform float radius;
        uniform float longitude;
        uniform float latitude;
        out vec4 pixel;

        vec4 landAt(vec2 position, float squaredDistance, float elevation) {
            float z = sqrt(max(0.0, elevation * elevation - squaredDistance));
            float north = position.y * cos(latitude) + z * sin(latitude);
            float forward = z * cos(latitude) - position.y * sin(latitude);
            vec2 coordinates = vec2(
                (longitude + atan(position.x, forward)) / 6.28318530718 + 0.5,
                0.5 - asin(clamp(north / elevation, -1.0, 1.0)) / 3.14159265359
            );
            return textureLod(land, coordinates, clamp(log2(1000.0 / radius), 0.0, 4.0));
        }

        void main() {
            vec2 position = (gl_FragCoord.xy - centre) / radius;
            float lengthSquared = dot(position, position);
            float distance = sqrt(lengthSquared);
            float aa = max(fwidth(distance), 0.0002);
            if (distance > 1.008 + aa) discard;

            float sea = 1.0 - smoothstep(1.0 - aa, 1.0 + aa, distance);
            vec3 colour = vec3(0.005, 0.005, 0.006);
            // Keep the sea black, with only the curved edge picking up light.
            colour += vec3(0.036, 0.029, 0.018) * smoothstep(0.92, 1.0, distance);
            vec4 top = landAt(position, lengthSquared, 1.008);
            float hill = 1.0 - smoothstep(1.008 - aa, 1.008 + aa, distance);
            // Sample between the black sea and raised land to show a darker side wall.
            vec4 wall = landAt(position, lengthSquared, 1.004);
            float side = wall.a * (1.0 - smoothstep(1.004 - aa, 1.004 + aa, distance));
            colour = mix(colour, vec3(0.19, 0.10, 0.022), side);
            vec3 normal = vec3(position, sqrt(max(0.0, 1.008 * 1.008 - lengthSquared))) / 1.008;
            float light = 0.72 + 0.32 * max(0.0, dot(normal, normalize(vec3(-0.45, 0.75, 1.0))));
            colour = mix(colour, top.rgb * light, top.a * hill);
            pixel = vec4(colour, max(sea, max(side, top.a * hill)));
        }
    `);

    const program = gl.createProgram();
    gl.attachShader(program, vertex);
    gl.attachShader(program, fragment);
    gl.linkProgram(program);
    gl.deleteShader(vertex);
    gl.deleteShader(fragment);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
        const message = gl.getProgramInfoLog(program);
        gl.deleteProgram(program);
        gl.deleteTexture(texture);
        throw new Error(message);
    }

    const uniforms = Object.fromEntries(
        ["centre", "radius", "longitude", "latitude"].map(name => [name, gl.getUniformLocation(program, name)])
    );

    return {
        draw({width, height, radius, longitude, latitude, offset}) {
            if (!width || !height || radius <= 0) return;
            const ratio = window.devicePixelRatio || 1;
            const bufferWidth = Math.round(width * ratio);
            const bufferHeight = Math.round(height * ratio);
            if (canvas.width !== bufferWidth || canvas.height !== bufferHeight) {
                canvas.width = bufferWidth;
                canvas.height = bufferHeight;
            }
            gl.viewport(0, 0, bufferWidth, bufferHeight);
            gl.clear(gl.COLOR_BUFFER_BIT);
            gl.useProgram(program);
            gl.uniform2f(uniforms.centre, bufferWidth / 2, bufferHeight / 2 - offset * ratio);
            gl.uniform1f(uniforms.radius, radius * ratio);
            gl.uniform1f(uniforms.longitude, longitude);
            gl.uniform1f(uniforms.latitude, latitude);
            gl.drawArrays(gl.TRIANGLES, 0, 3);
        },
        destroy() {
            gl.deleteProgram(program);
            gl.deleteTexture(texture);
        },
    };
}


/* Keep the ports usable on clients without WebGL. */
function createGlobeSurface2D(canvas, texture) {
    const context = canvas.getContext("2d");
    const sample = texture.getContext("2d").getImageData(0, 0, texture.width, texture.height).data;
    const image = document.createElement("canvas");
    const raster = image.getContext("2d");
    return {
        draw({width, height, radius, longitude, latitude, offset}) {
            if (!width || !height || radius <= 0) return;
            const ratio = window.devicePixelRatio || 1;
            const bufferWidth = Math.round(width * ratio);
            const bufferHeight = Math.round(height * ratio);
            if (canvas.width !== bufferWidth || canvas.height !== bufferHeight) {
                canvas.width = bufferWidth;
                canvas.height = bufferHeight;
            }
            image.width = Math.min(480, Math.ceil(width));
            image.height = Math.max(1, Math.round(height * image.width / width));
            const frame = raster.createImageData(image.width, image.height);
            const stride = width / image.width;
            const sinLat = Math.sin(latitude);
            const cosLat = Math.cos(latitude);
            for (let row = 0; row < image.height; row++) {
                const north = (height / 2 + offset - (row + .5) * stride) / radius;
                for (let col = 0; col < image.width; col++) {
                    const east = ((col + .5) * stride - width / 2) / radius;
                    const squared = east * east + north * north;
                    if (squared > 1.008 * 1.008) continue;
                    const depth = Math.sqrt(1.008 * 1.008 - squared);
                    const lat = Math.asin((north * cosLat + depth * sinLat) / 1.008);
                    const lon = longitude + Math.atan2(east, depth * cosLat - north * sinLat);
                    const u = (((lon / (2 * Math.PI) + 1.5) % 1 + 1) % 1) * texture.width;
                    const v = Math.min(texture.height - 1, Math.max(0, (.5 - lat / Math.PI) * texture.height));
                    const input = 4 * (Math.floor(v) * texture.width + Math.floor(u));
                    const output = 4 * (row * image.width + col);
                    if (sample[input + 3]) {
                        frame.data.set(sample.subarray(input, input + 4), output);
                    } else if (squared <= 1) {
                        frame.data[output + 3] = 255;
                    }
                }
            }
            raster.putImageData(frame, 0, 0);
            context.clearRect(0, 0, bufferWidth, bufferHeight);
            context.drawImage(image, 0, 0, bufferWidth, bufferHeight);
        },
        destroy() {},
    };
}
