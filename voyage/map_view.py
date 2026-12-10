"""Detailed external basemap with display-only port locations; engine data unchanged."""
import json
from base64 import b64encode
from html import escape
from functools import lru_cache
from pathlib import Path
import streamlit as st

from voyage.sea_routes import sea_path

ROOT = Path(__file__).resolve().parents[1]
ROUTE_COLORS = {"ballast": "#246678", "laden": "#ffbcdf", "other": "#506b5b", "late": "#a64042"}
ROUTE_LABELS = {"ballast": "Ballast", "laden": "Laden", "other": "Other feasible", "late": "Infeasible"}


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


def route_leg(origin, destination, kind, where):
    """A map leg between two ports. Laden legs carry "path", the precomputed sea lane
    (voyage/sea_routes.py), so the line goes round land as the pack's route distances do. Ballast
    legs stay schematic arcs: the pack's ballast distances are great-circle estimates, not sea
    routes, so drawing them round land would show a voyage the calculation does not price."""
    leg = {"from": _coordinates(origin, where), "to": _coordinates(destination, where), "kind": kind}
    path = sea_path(origin, destination) if kind.startswith("laden") else None
    if path:
        leg["path"] = path
    return leg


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
    countries = json.loads((ROOT / "static/map_boundaries.geojson").read_text(encoding="utf-8"))
    countries["labelPoints"] = json.loads((ROOT / "static/map_label_points.json").read_text(encoding="utf-8"))["labels"]
    return countries


@lru_cache(maxsize=4)
def _globe_asset(name):
    return Path(__file__).with_name(name).read_text(encoding="utf-8")


@lru_cache(maxsize=1)
def _globe_bundle():
    # NASA-derived equirectangular raster, from three-globe's native 2048 × 1024 sample map.
    # https://github.com/vasturiano/three-globe/blob/master/example/img/earth-topology.png
    # Embed the image so the component also works at a mounted Streamlit base path.
    elevation = b64encode((ROOT / "static/globe_elevation.png").read_bytes()).decode("ascii")
    # Natural Earth 1:50m land, rasterized from nvkelso/natural-earth-vector (public domain).
    coast = b64encode((ROOT / "static/globe_coast.png").read_bytes()).decode("ascii")
    # The loading globe, cropped from the project's World.png render and saved as a 760 px WebP.
    loader = b64encode((ROOT / "static/globe_loader.webp").read_bytes()).decode("ascii")
    return "\n".join([
        f'const clayLoaderSource = "data:image/webp;base64,{loader}";',
        f'const clayCoastSource = "data:image/png;base64,{coast}";',
        f'const clayElevationSource = "data:image/png;base64,{elevation}";',
        *(_globe_asset(name) for name in ("three_globe.vendor.js", "globe_surface.js",
                                          "country_glyphs.js", "country_labels.js", "port_globe.js")),
    ])


def render_port_globe(ports, selected, on_select, *, legs=(), details=None, focus_id=None, guide=(),
                       route_roles=None, cargo_ports=(), focus_port=None, on_back=None, resume_camera=None,
                       can_go_back=False, stage=None, showing_results=False, initial_port=None):
    where = locations()
    showing_results = showing_results or bool(legs)
    cargo_action = '' if showing_results else '<button type="button" data-open-port data-globe-control hidden>View cargoes</button>'
    roles_by_port = route_roles or {}
    points = [{"code": p["port_code"], "name": p["port_name"], "country": p["country"],
               "position": _coordinates(p["port_code"], where), "hasCargo": p["port_code"] in cargo_ports,
               "routeRoles": [kind for kind in ROUTE_COLORS if kind in roles_by_port.get(p["port_code"], ())],
               "detail": ", ".join(details.get(p["port_code"], ())) if details else ""}
              for p in ports if p["port_code"] in where]
    help_markup = ""
    if guide:
        items = "".join(f"<div><dt>{escape(label)}</dt><dd>{escape(text)}</dd></div>" for label, text in guide)
        help_markup = f'''<div class="globe-toolbar" data-globe-control>
            <button class="filter-help globe-help-trigger" type="button" aria-label="How to use Voyages"
                aria-describedby="voyage-globe-help">?</button>
            <div class="globe-help-tooltip" id="voyage-globe-help" role="tooltip"><dl>{items}</dl></div>
          </div>'''
    globe = st.components.v2.component(
        "kingfish_port_globe",
        html=f'''<div class="globe-frame"><section class="port-globe" tabindex="0" aria-label="Port globe. Drag to rotate. Left and Right arrows step between ports; Up and Down tilt. Choose a port to find loading cargoes.">
          {help_markup}
          <button class="globe-port-step" type="button" data-globe-control data-port-step="-1"
            aria-label="Port to the west" title="Port to the west">{_port_step_icon("M21 46 3 24 21 2")}</button>
          <button class="globe-port-step" type="button" data-globe-control data-port-step="1"
            aria-label="Port to the east" title="Port to the east">{_port_step_icon("M3 46 21 24 3 2")}</button>
          <div class="globe-navigation" role="group" aria-label="Globe navigation" data-globe-control>
            <button type="button" data-globe-back aria-label="Back to full globe" title="Back to full globe">
              {_control_icon("M19 12H5m7 7-7-7 7-7")}
            </button>
            <button type="button" data-globe-recenter aria-label="Center on selected port" title="Center on selected port">
              {_control_icon("M20 12a8 8 0 1 1-16 0 8 8 0 0 1 16 0ZM12 2v5m0 10v5M2 12h5m10 0h5m-10 0h.01")}
            </button>
            <button type="button" aria-label="Zoom out" title="Zoom out" data-zoom="out">{_control_icon("M5 12h14")}</button>
            <button type="button" aria-label="Zoom in" title="Zoom in" data-zoom="in">{_control_icon("M5 12h14M12 5v14")}</button>
          </div>
          <div class="globe-readout" data-globe-readout role="group" aria-label="Globe center and zoom" hidden>
            <svg class="globe-compass" aria-hidden="true" viewBox="0 0 24 24" fill="none">
              <circle cx="12" cy="12" r="10" stroke="currentColor" opacity=".4"/>
              <path d="M12 4L8 12H16Z" fill="#86dbe5"/>
              <path d="M12 20L8 12H16Z" fill="currentColor" opacity=".35"/>
            </svg>
            <div class="globe-readout-values">
              <span title="Latitude" data-globe-lat></span><span title="Longitude" data-globe-lon></span>
              <span class="globe-readout-zoom">Zoom <span data-globe-zoom></span></span>
            </div>
          </div>
          <canvas class="clay-fallback" aria-hidden="true"></canvas>
          <canvas class="clay-scene" aria-hidden="true"></canvas>
          <div class="globe-atmosphere" aria-hidden="true"></div>
          <canvas class="decorative-vessels" aria-hidden="true"></canvas>
          <canvas class="routes" aria-hidden="true"></canvas>
          <canvas class="map-labels" aria-hidden="true"></canvas><div class="pins"></div>
          <div class="port-tip" hidden>
            <strong></strong><span class="port-location"></span><span class="port-detail"></span>
            {cargo_action}
          </div>
          <div class="globe-skeleton" aria-hidden="true"><i></i><i></i><i></i><div class="globe-skeleton-world"></div></div>
        </section></div>''',
        css=_globe_asset("port_globe.css"),
        js=_globe_bundle(),
    )
    globe(key="port_globe", data={"ports": points, "selected": selected, "initialPort": initial_port, "countries": _countries(),
                                  "legs": legs, "routeColors": ROUTE_COLORS, "focusVessel": focus_id, "focusPort": focus_port,
                                  "stage": stage, "showingResults": showing_results, "resumeCamera": resume_camera, "canGoBack": can_go_back},
          on_port_change=on_select, on_back_change=on_back, width="stretch")


def _control_icon(path):
    return (f'<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
            f'stroke-linecap="round" stroke-linejoin="round"><path d="{path}"/></svg>')


def _port_step_icon(path):
    return (f'<svg aria-hidden="true" viewBox="0 0 24 48" fill="none" stroke="currentColor" stroke-width="3" '
            f'stroke-linecap="round" stroke-linejoin="round"><path d="{path}"/></svg>')


def render_candidate_map(cargo, rows, focus_id, ports, vessels, on_select, **globe_options):
    """Draw the ranked candidates' ballast and laden connections on the search globe."""
    where = locations()
    load, discharge = cargo["load_port"], cargo["discharge_port"]
    details = {load: ["Load port (Laden)"]}
    details.setdefault(discharge, []).append("Discharge port (Laden)")
    route_roles = {load: {"laden"}, discharge: {"laden"}}
    legs = [route_leg(load, discharge, "laden", where)]
    for row in rows:
        vessel_id = row["vessel_id"]
        vessel = vessels[vessel_id]
        origin = vessel["current_port"]
        kind = "ballast" if vessel_id == focus_id else "other" if row["feasible"] else "late"
        details.setdefault(origin, []).append(
            f'{vessel_id} at {vessel["economical_ballast_speed_knots"]} kn ({ROUTE_LABELS[kind]})')
        route_roles.setdefault(origin, set()).add(kind)
        legs.append(route_leg(origin, load, kind, where))
    render_port_globe(ports.values(), load, on_select, legs=legs, details=details, focus_id=focus_id,
                      route_roles=route_roles, **globe_options)
    labels = {**ROUTE_LABELS, "ballast": f"{ROUTE_LABELS['ballast']} ({focus_id})"}
    present = {leg["kind"] for leg in legs}
    items = "".join(f'<span><i class="{kind}" style="--route-color:{ROUTE_COLORS[kind]}"></i>{escape(label)}</span>'
                    for kind, label in labels.items() if kind in present)
    st.html('<div class="globe-route-legend" aria-label="Map legend">'
            f'<span><i class="selected-port"></i>Selected port</span>{items}</div>')
