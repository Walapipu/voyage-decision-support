"""Detailed external basemap with display-only port locations; engine data unchanged."""
import json
from base64 import b64encode
from html import escape
from functools import lru_cache
from pathlib import Path
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]


@lru_cache(maxsize=1)
def _template():
    return Path(__file__).with_name("route_map.html").read_text(encoding="utf-8")


@lru_cache(maxsize=1)
def _locations():
    return json.loads((ROOT / "data/map_locations.json").read_text())


def locations():
    return _locations()


def _coordinates(code, where):
    return [where[code]["lon"], where[code]["lat"]]


def _draw(points, legs, legend=(), height=200, alt="Interactive map of selected voyage ports", show_tce=False):
    def payload(value):
        return json.dumps(list(value)).replace("<", "\\u003c")
    style = "dark" if st.session_state.get("dark_mode", True) else "light"
    markup = (_template().replace("__POINTS__", payload(points)).replace("__LEGS__", payload(legs))
              .replace("__LEGEND__", payload(legend)).replace("__STYLE__", style)
              .replace("__SHOW_TCE__", json.dumps(show_tce)))
    st.iframe(markup, height=height, alt=alt)


@lru_cache(maxsize=1)
def _countries():
    return json.loads((ROOT / "static/map_boundaries.geojson").read_text(encoding="utf-8"))


@lru_cache(maxsize=4)
def _globe_asset(name):
    return Path(__file__).with_name(name).read_text(encoding="utf-8")


@lru_cache(maxsize=1)
def _globe_bundle():
    # NASA-derived equirectangular raster, downsampled from three-globe's sample map.
    # https://github.com/vasturiano/three-globe/blob/master/example/img/earth-topology.png
    # Embed the image so the component also works at a mounted Streamlit base path.
    elevation = b64encode((ROOT / "static/globe_elevation.png").read_bytes()).decode("ascii")
    return "\n".join([
        f'const clayElevationSource = "data:image/png;base64,{elevation}";',
        *(_globe_asset(name) for name in ("three_globe.vendor.js", "globe_surface.js", "port_globe.js")),
    ])


def render_port_globe(ports, selected, on_select, *, legs=(), details=None, focus_id=None):
    where = locations()
    points = [{"code": p["port_code"], "name": p["port_name"], "country": p["country"],
               "position": _coordinates(p["port_code"], where),
               "detail": ", ".join(details.get(p["port_code"], ())) if details else ""}
              for p in ports if p["port_code"] in where]
    globe = st.components.v2.component(
        "kingfish_port_globe",
        html='''<section class="port-globe" tabindex="0" aria-label="Port globe. Drag or use arrow keys to rotate. Choose a port to find loading cargoes.">
          <canvas class="clay-fallback" aria-hidden="true"></canvas>
          <canvas class="clay-scene" aria-hidden="true"></canvas>
          <canvas class="routes" aria-hidden="true"></canvas><div class="pins"></div>
          <div class="port-tip" hidden><strong></strong><span class="port-location"></span><span class="port-detail"></span></div>
          <div class="zoom"><button type="button" aria-label="Zoom out" data-zoom="out">−</button>
          <button type="button" aria-label="Zoom in" data-zoom="in">+</button></div></section>''',
        css=_globe_asset("port_globe.css"),
        js=_globe_bundle(),
    )
    globe(key="port_globe", data={"ports": points, "selected": selected, "countries": _countries(),
                                  "legs": legs, "focusVessel": focus_id},
          on_port_change=on_select, width="stretch")


def render_candidate_map(cargo, rows, focus_id, ports, vessels, on_select):
    """Draw the ranked candidates' ballast and laden connections on the search globe."""
    where = locations()
    load, discharge = cargo["load_port"], cargo["discharge_port"]
    load_pos = _coordinates(load, where)
    details = {load: ["Load port"]}
    details.setdefault(discharge, []).append("Discharge port")
    legs = [{"from": load_pos, "to": _coordinates(discharge, where), "kind": "laden"}]
    for row in rows:
        vessel_id = row["vessel_id"]
        vessel = vessels[vessel_id]
        origin = vessel["current_port"]
        kind = "ballast" if vessel_id == focus_id else "other" if row["feasible"] else "late"
        details.setdefault(origin, []).append(f'{vessel_id} at {vessel["economical_ballast_speed_knots"]} kn')
        legs.append({"from": _coordinates(origin, where), "to": load_pos, "kind": kind})
    render_port_globe(ports.values(), load, on_select, legs=legs, details=details, focus_id=focus_id)
    labels = {"ballast": f"Ballast ({focus_id})", "laden": "Laden", "other": "Other feasible", "late": "Infeasible"}
    present = {leg["kind"] for leg in legs}
    items = "".join(f'<span><i class="{kind}"></i>{escape(label)}</span>'
                    for kind, label in labels.items() if kind in present)
    st.html(f'<div class="globe-route-legend" aria-label="Map legend">{items}'
            '<small>Illustrative routes</small></div>')
