# Image, icon and map credits

## KingFish logo

The crown logo in `assets/oceanflow-crown.png` was supplied by the user on 30 October 2026. The original PNG and its transparency are preserved.

## Representative photographs

The case's MF/MV vessels are fictional. These are photographs of real bulk carriers used as representative illustrations, not identity claims or photographs of those fictional vessels. The source thumbnails are stored locally, avoiding an image API key or request on every page load. Display thumbnails may be cropped with CSS; original downloaded files are unchanged.

All four photos are used under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Attribution and source metadata are preserved in `assets/photos/sources.json`. The photographs retain their original licence; no endorsement is implied.

- `bulker-1.jpg`: **Key Future**, by **Veggies**, [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Key-Future-Kamsarmax-Bulk-Carrier-in-Baltimore-Harbor.jpg).
- `bulker-2.jpg`: **African Loon**, by **Calistemon**, [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Bulk_carrier_African_Loon_of_the_coast_of_Western_Australia.jpg).
- `bulker-3.jpg`: **Bulk carrier, aerial view**, by **Alet123**, [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Bulk_carrier_ship_view_from_top.jpg).
- `bulker-4.jpg`: **Nava Dionyssos**, by **Niels Johannes**, [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Nava_Dionyssos_(IMO_9608673)_Liverpool_2025.jpg).

## Icons

Sidebar and KPI icons: [Lucide](https://lucide.dev), ISC licence (with upstream Feather MIT notices), copied from [lucide-icons/lucide](https://github.com/lucide-icons/lucide). Full notice: `assets/icons/LICENSE`. Native interactive controls use Streamlit's Material Symbols support.

Swap icon (`assets/icons/swap_4305572.png`, used on the fleet plan's switch indicator): [Swap icon](https://www.flaticon.com/free-icon/swap_4305572) from [Flaticon](https://www.flaticon.com), free for use with attribution under the Flaticon licence. Downloaded 4 December 2026 as a 512 px PNG and used unaltered as a CSS mask, so it takes the theme's text colour.

## Detailed map

- [Leaflet](https://leafletjs.com/) 1.9.4, loaded from the pinned public unpkg CDN.
- Land, country borders and country names: [Natural Earth](https://www.naturalearthdata.com/about/terms-of-use/), public domain. The bundled 1:110m overview GeoJSON comes from [natural-earth-vector](https://github.com/nvkelso/natural-earth-vector/blob/master/geojson/ne_110m_admin_0_countries.geojson), with properties reduced to label fields and coordinates rounded to 0.01 degrees. It is served from `static/` and fetched once by the map, so the browser caches it. Borders are cartographic context, not claims about sovereignty.
- No raster tile server is used, so every place name on the map is in English and no tile API key or usage policy applies. Country names for smaller countries appear from zoom level 4.
- Internet is required for the Leaflet CDN; WebGL is not. If the outlines cannot load, routes and ports still render and a notice is shown.
- Display-only port-vicinity coordinates and individual source links are in `data/map_locations.json`. These are not berth positions. Kamsar is explicitly an approximate industrial-area reference. The 27 ports added for market voyages carry rounded positions from general port references, marked in their source field, to be checked against the NGA World Port Index. Source codes are the teaching-case aliases, not asserted official UN/LOCODE equivalences.
- Ballast and laden legs on the Overview map and the Voyages globe follow precomputed sea lanes in `data/sea_routes.json`, so they go round land instead of across it. They are illustrations, not navigable routes: no live positions, congestion, weather or canal booking is claimed. The economics engine continues to use the original frozen CSV distances, not map geometry. A pair missing from the file is drawn as the old schematic arc.

## Sea lanes

- Lanes are generated offline by `scripts/build_sea_routes.py` with [searoute](https://github.com/genthalili/searoute-py) 1.6.2 (Apache License 2.0), which is not needed at runtime.
- The shipping-lane network is Eurostat's MARNET network from the [SeaRoute](https://github.com/eurostat/searoute) project (European Union Public Licence 1.2), itself based on the Oak Ridge National Laboratory CTA Global Shipping Lane Network (2000) and enriched with AIS-based connections, as packaged and adjusted by searoute-py. The stored polylines are simplified (0.04 degree tolerance), corner-rounded and rounded to 0.01 degrees.
- For each pair the script keeps the passage choice (Suez, Panama, Malacca, Sunda, Bab-el-Mandeb or Magellan open or closed) whose length is closest to the data pack's `route_distance_nm`, so the drawn line agrees with the distance the calculation uses as far as the network allows. Laden legs never use Panama, because a loaded Capesize exceeds the Neopanamax 15.2 m draft. The ballast distances in the data pack are great-circle estimates (about 1.12 to 1.18 times the straight-line distance), so for pairs where the straight line crosses a continent (for example Rotterdam to Vancouver, or the Gulf to West Africa) the drawn sea lane is much longer than the distance used in the calculation. Rerun the script after adding ports or pairs.

## Local profile

The name menu edits a session-only display name and role. “Log out” clears local Streamlit session state and displays a session-ended screen. It is not account authentication and does not delete the server's configured API key.
