"""Detailed external basemap with display-only port locations; engine data unchanged."""
import json
from functools import lru_cache
from pathlib import Path
import pydeck as pdk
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


def render_port_globe(ports, key, on_select):
    dark = st.session_state.get("dark_mode", True)
    where = locations()
    points = [{"code": p["port_code"], "name": p["port_name"], "country": p["country"],
               "position": _coordinates(p["port_code"], where)} for p in ports if p["port_code"] in where]
    # Split the ocean into cells so both the surface and the graticule follow the globe.
    ocean = [{"ring": [(lon, lat), (lon + 30, lat), (lon + 30, lat + 30), (lon, lat + 30)]}
             for lat in range(-90, 90, 30) for lon in range(-180, 180, 30)]
    layers = [
        pdk.Layer("PolygonLayer", id="ocean", data=ocean, get_polygon="ring",
                  get_fill_color=[21, 48, 67] if dark else [185, 218, 232],
                  get_line_color=[41, 71, 88] if dark else [158, 195, 210],
                  line_width_min_pixels=.65, pickable=False),
        pdk.Layer("GeoJsonLayer", id="countries", data="app/static/map_boundaries.geojson",
                  get_fill_color=[60, 83, 88] if dark else [229, 235, 222],
                  get_line_color=[94, 115, 116] if dark else [155, 175, 167],
                  line_width_min_pixels=.8, pickable=False),
        pdk.Layer("ScatterplotLayer", id="ports", data=points, get_position="position",
                  get_radius=5, radius_units="'pixels'", stroked=True, line_width_min_pixels=1.5,
                  get_fill_color=[98, 208, 250] if dark else [10, 104, 165],
                  get_line_color=[12, 31, 43] if dark else [255, 255, 255],
                  pickable=True, auto_highlight=True, highlight_color=[247, 190, 83, 230]),
    ]
    globe = pdk.Deck(layers=layers, views=[pdk.View(type="GlobeView", controller=True, resolution=3)],
                     initial_view_state=pdk.ViewState(longitude=84, latitude=12, zoom=3.55, pitch=47, altitude=3.5,
                                                      min_zoom=0, max_zoom=10),
                     map_provider=None, map_style=None, tooltip={"text": "{name}, {country} ({code})"})
    with st.container(key="port_globe_panel", height=320, border=False):
        st.pydeck_chart(globe, key=key, on_select=on_select, selection_mode="single-object",
                        width="stretch", height="stretch", alt="Port globe. Drag to rotate, zoom in for nearby ports, or select a port to find cargo.")


def render_candidate_map(cargo, rows, focus_id, ports, vessels, height=320):
    """Every evaluated vessel's ballast leg into the load port, with the focused one emphasised.

    Connectors are schematic straight lines between approximate port locations;
    distances and days come from the engine, not from this drawing.
    """
    where = locations()
    load, discharge = cargo["load_port"], cargo["discharge_port"]
    points = [{"name": f'{ports[load]["port_name"]} · load port', "coordinates": _coordinates(load, where), "kind": "load", "permanent": True},
              {"name": f'{ports[discharge]["port_name"]} · discharge', "coordinates": _coordinates(discharge, where), "kind": "discharge", "permanent": True, "direction": "right"}]
    legs = [{"from": points[0]["coordinates"], "to": points[1]["coordinates"], "kind": "laden"}]
    for row in rows:
        vessel = vessels[row["vessel_id"]]
        focus = row["vessel_id"] == focus_id
        kind = "ballast" if focus else "other" if row["feasible"] else "late"
        origin = _coordinates(vessel["current_port"], where)
        speed = f'{vessel["economical_ballast_speed_knots"]} kn'
        points.append({"name": f'{row["vessel_id"]} · {speed}' if focus else f'{row["vessel_id"]} · {ports[vessel["current_port"]]["port_name"]} · {speed}',
                       "coordinates": origin, "kind": "vessel" if focus else kind, "permanent": focus, "direction": "left"})
        legs.append({"from": origin, "to": points[0]["coordinates"], "kind": kind})
    legend = [{"label": f"Ballast · {focus_id}", "kind": "ballast"}, {"label": "Laden leg", "kind": "laden"},
              {"label": "Other feasible", "kind": "other"}, {"label": "Infeasible", "kind": "late"}]
    present = {leg["kind"] for leg in legs}
    _draw(points, legs, [item for item in legend if item["kind"] in present], height,
          alt=f'Map of ballast legs for {len(rows)} vessels into {ports[load]["port_name"]}')
