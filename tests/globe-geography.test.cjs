const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const root = path.resolve(__dirname, "..");
const read = file => fs.readFileSync(path.join(root, file), "utf8");
const globe = vm.runInNewContext([
    read("voyage/country_glyphs.js"), read("voyage/country_labels.js"),
    read("voyage/port_globe.js").replace("export default function render", "function render"),
    "({countryGlyphs, countryLabelAnchors, countryPolygonCenter, globeProjection, globeVesselView})",
].join("\n"));

test("island groups include the whole chain and keep their center across the date line", () => {
    const countries = JSON.parse(read("static/map_boundaries.geojson"));
    countries.labelPoints = JSON.parse(read("static/map_label_points.json")).labels;
    const anchors = globe.countryLabelAnchors(countries);
    assert.equal(new Set(anchors.map(a => a.name)).size, countries.features.length + countries.labelPoints.length);
    for (const {name} of anchors) {
        for (const character of name.toUpperCase()) assert.ok(globe.countryGlyphs[character], name);
    }
    const longitude = name => anchors.find(a => a.name === name).u * 360 - 180;
    assert.ok(longitude("Indonesia") > 113 && longitude("Indonesia") < 124);
    assert.ok(Math.abs(longitude("Fiji")) > 175);
    assert.ok(longitude("France") > 0 && longitude("France") < 4);
    const island = globe.countryPolygonCenter([[[179, -2], [-179, -2], [-179, 2], [179, 2], [179, -2]]]);
    assert.ok(Math.abs(Math.atan2(island.point[1], island.point[0])) > 3.13);
});

test("zoom preserves the tracks and phases of ships within the same patch of open ocean", () => {
    const terrain = {openWater: () => true, reliefWater: []};
    const project = globe.globeProjection(.2, -.3);
    const ships = radius => globe.globeVesselView(terrain, project, {width: 1600, height: 900, radius, offset: 0, relief: 0});
    const before = ships(450);
    const after = ships(700);
    const interior = before.filter(ship => Math.abs(ship.x) < .6 && Math.abs(ship.y) < .5);
    assert.ok(interior.length > 3);
    for (const ship of interior) {
        assert.ok(after.some(next => next.phase === ship.phase && next.speed === ship.speed &&
            next.x === ship.x && next.y === ship.y && next.dx === ship.dx && next.dy === ship.dy));
    }
});
