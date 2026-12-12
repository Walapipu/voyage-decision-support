"""Patch notes: one entry for every commit pushed to the project branch, newest first.

Laid out like a game studio's patch notes: a date heading for each patch, upper-case product
sections (GLOBAL, OVERVIEW, VOYAGES …) with subsections such as Bug fixes, and bulleted changes
where a bold lead can carry indented detail. Pushes made on the same date are combined into one
note for that date, and the notes are paged five dates at a time inside their own scroll panel.

Adding a patch: put a new entry at the top of PATCHES with the next version and the push time.
An item is a string, or a (lead, [details]) pair. Text in `backticks` is set as code.
"""
import html
import re
from datetime import datetime

import streamlit as st

# (version, pushed at, title, intro, sections). sections: [(SECTION, [(subsection or None, [items])])]
PATCHES = [
    ("1.77", "2026-12-08 17:00", "Per-voyage bunker cost and changes against the recommendation", "", [
        ("OVERVIEW", [("The plan", [
            "A Bunker column shows each voyage's fuel cost",
            ("After a Replace, a changed row's TCE, bunker and contribution carry an arrow: green when better than the recommended plan, red when worse", [
                "Hover or focus a figure to see the recommended vessel and cargo, its figure, and the change in dollars and percent",
                "Bunker cost is better when lower, so a rise shows a red up arrow",
            ]),
        ]), ("Ask Shippy", [
            "The message box grows with what you type, up to five lines, before it scrolls",
        ])]),
        ("ANALYTICS", [("Bug fixes", [
            "Where the freight revenue goes and Voyage time by stage could show plain grey bars, as if contribution were 100%, after moving between pages; the coloured segments now always show",
            "Chart animations play again on every visit to Analytics and whenever the data changes, such as after a Replace, instead of stopping after a while; a theme switch does not replay them. A chart starts from its first frame instead of showing the finished chart and then replaying",
            "A chart further down the page plays as soon as part of it scrolls into view, instead of only once you had scrolled well past its top",
        ])]),
        ("VOYAGES", [("Map", [
            "Left and Right step to the next port west or east even right after you click the map or one of its port arrows; before, they turned the globe or did nothing",
        ]), ("Bug fixes", [
            "Hovering the ticker board stops it exactly where it is, instead of jumping back a little; it carries on from the same spot when you move away",
        ])]),
    ]),
    ("1.76", "2026-12-08 07:00", "One-line KPI titles and a new fleet on the globe each visit", "", [
        ("OVERVIEW", [("KPI cards", [
            "Every KPI title stays on one line, including Portfolio contribution after hire; cards with room to spare, such as Avg TCE, narrow to make space",
        ])]),
        ("VOYAGES", [("Globe", [
            "The illustrated vessels are placed afresh on every page load: where they sail, which way they head and how many there are. They stay put while you zoom or the page reruns, and never start on or cross land",
        ])]),
    ]),
    ("1.75", "2026-12-08 05:00", "Replace re-plans around a busy vessel, Shippy drawer fixes and the globe's focus port", "", [
        ("VOYAGES", [("Globe", [
            "The port the globe settles on after a drag becomes the orange, selected port with its card, as the arrow buttons do; the arrows then step on from it",
            "The selected port's beacon is half as large again, so the port in focus reads at a glance",
        ])]),
        ("OVERVIEW", [("Replace", [
            ("A vessel that is busy on another cargo can now take this one when the straight swap fails", [
                "The rest of the plan is re-planned around the move, for example MF-01 takes MC-05, MF-03 takes CC-01 and MF-04 takes MC-02",
                "The preview lists every move and the contribution change; a move that would leave a covered committed cargo uncovered stays grey",
            ]),
        ]), ("Ask Shippy", [
            "Asking a question no longer closes and reopens the drawer for a frame",
            "Picking a / shortcut with the mouse keeps the drawer open",
            ("Asking Shippy to replace a cargo's vessel lists the vessels that can take it in the current plan", [
                "Each option re-plans the rest of the fleet, so a busy vessel appears only when its own cargo stays covered",
                "A laycan buffer such as 'more than 3 days' filters the options by slack",
                "Use buttons apply an option to the plan directly; naming the vessel, such as 'put MF-01 on MC-05', applies it at once",
            ]),
        ])]),
    ]),
    ("1.74", "2026-12-07 07:00", "Pricing card, Replace colours and KPI changes beside the value", "", [
        ("OVERVIEW", [("Bug fixes", [
            "Pricing sits right next to Export again; the gap left by the old reset icon is gone",
            "Reset to laycan month is in the pricing card, beside the month, without opening the dropdown; it is greyed out on laycan month",
            ("Each KPI change sits right beside its value instead of at the top right", [
                "A card with a change moves its small note, such as VLSFO and MGO, into its tooltip",
                "When the card is too narrow for both, bunker cost shows a short form such as $7.96M, with the full figure in the tooltip",
            ]),
        ]), ("Replace", [
            "The vessel chosen for the cargo is outlined blue, vessels that can take it green, and those that cannot stay grey",
        ])]),
    ]),
    ("1.73", "2026-12-07 05:00", "Plan changes on the KPI cards and a vessel-first Replace", "", [
        ("OVERVIEW", [("KPI cards", [
            "With no vessel replaced, the five KPI cards are the same width",
            ("After a replacement, each KPI that changed shows its difference from the recommended plan at the right of its title, in the title's size", [
                "Green when the plan improves (more contribution, TCE, coverage or slack, less bunker cost), red when it is worse",
                "The card's tooltip gives the recommended plan's figure",
                "The portfolio card widens to make room for its difference",
            ]),
        ]), ("Replace", [
            "Replace now picks the vessel for a cargo: cargo on the left, vessels on the right",
            "The row you right-clicked heads the vessel list, followed by the vessels that can take the cargo and then those that cannot, each with its reason on hover",
            "Drag a vessel onto a cargo, or select a cargo and then a vessel",
        ]), ("Pricing", [
            "Months without bunker prices in the data are greyed out, and the year arrows stop at the first and last years with data, so newly ingested months become pickable on their own",
            "The month dropdown no longer shifts as it opens: it no longer swaps in a calendar loaded from a CDN",
            "Reset to laycan month is inside the dropdown, so it is clearly a month reset; the separate reset icon is gone from the Overview (other pages keep theirs, which resets the whole selection)",
        ])]),
    ]),
    ("1.72", "2026-12-07 03:00", "Overview export and alignment fixes", "", [
        ("OVERVIEW", [(None, [
            ("New Export menu beside Pricing records the plan on screen", [
                "Plan report (HTML): plan status, pricing month, the five KPIs, every voyage, idle vessels and unassigned cargoes, desk edits (charter policy, rules, pins and swaps) with each change from the recommendation and its contribution effect, trader notes, market inputs and the method",
                "Voyages (CSV): one row per voyage with the plan status and pricing on every line; opens cleanly in Excel",
                "Both follow the current month and any edits, and Avg TCE follows the Settings basis",
            ]),
        ]), ("Bug fixes", [
            "TCE /day and Contribution stay aligned on every plan row when laycan slack reads in hours: the status column has one fixed width, wider in hours",
        ])]),
        ("GLOBAL", [("Bug fixes", [
            "The expand sidebar button on the collapsed rail is the same 40 × 36 card as the rail icons and centred with them",
        ])]),
    ]),
    ("1.71", "2026-12-06 22:00", "Avg TCE basis and formula tooltips", "", [
        ("OVERVIEW", [(None, [
            ("Hovering Avg TCE shows how it is calculated", [
                "Simple mean (default): Σ voyage TCE ÷ number of voyages, each voyage counting equally",
                "With a curve month selected, it also gives the 5TC premium: (Avg TCE − 5TC) ÷ 5TC",
            ]),
            "Formula tooltips use symbols: Portfolio contribution after hire and the runner-up gap breakdown now read as + − × ÷ Σ instead of words",
        ])]),
        ("SETTINGS", [(None, [
            ("New Overview Avg TCE option: Simple mean or Days-weighted", [
                "Days-weighted is the fleet figure Σ cashflow before hire ÷ Σ voyage days, so longer voyages count for more",
                "Cargill defines TCE per voyage and sets no fleet average, so the simple mean stays the default",
            ]),
            "Fixed: the Avg TCE toggle was unthemed in dark mode. Every toggle in Settings now shares the themed style, and the option has the themed ? help icon",
        ])]),
    ]),
    ("1.70", "2026-12-06 12:00", "Analytics keeps each cargo at its own lift", "", [
        ("ANALYTICS", [("Bug fixes", [
            ("A lift typed for the top-bar cargo now applies to that cargo only", [
                "Before, choosing a cargo in the top bar priced every cargo in the Cargoes filter at that cargo's lift, so other cargoes could fail the quantity check or show different figures",
                "Every other cargo keeps its best feasible lift, so its figures are the same with or without a top-bar cargo",
                "The heat map's lift basis note names the cargo the selected lift belongs to",
            ]),
        ])]),
    ]),
    ("1.69", "2026-12-05 21:00", "Scenario conditions in the plan card", "", [
        ("OVERVIEW", [("Scenarios", [
            ("A fourth plan card view, Scenarios, sits after Unassigned", [
                "Add a condition for one vessel, managed or market, or for the whole fleet: a fuel price change, a port cost change and extra days before arrival at the load port, waiting at the load port, slower loading or waiting at discharge",
                "Each condition has Edit and Remove buttons; a vessel's condition can also be applied to the whole fleet",
                "A vessel's own condition replaces the whole-fleet values only for the fields it sets",
                "A delay before arrival is sailed as extra ballast at the vessel's economical ballast speed, so laycan is checked again",
            ]),
            "The fleet is re-planned under the conditions with the active rules and pins, lifts searched again, and compared with the current plan: contribution after hire, commitments covered, assignments that change and each affected vessel's voyage with any failed check",
            "Cargill's Round 2 stress tests follow as a table: fuel -20% to +20%, 1 to 5 days waiting at the load port or at discharge, and fuel +10% with one day at the load port, each saying when the delay occurs",
            "Shippy's context includes the active conditions and the re-planned result",
        ])]),
    ]),
    ("1.68", "2026-12-05 19:00", "Market vessels in Analytics", "", [
        ("ANALYTICS", [("UI/UX", [
            "The Vessels filter lists the market vessels (MV) after the managed fleet; only the four managed vessels are selected at first",
            "Cargoes move to their own row, ahead of Feasible only",
            "Rank the selected cargo is a plain disclosure line instead of a card",
        ])]),
    ]),
    ("1.67", "2026-12-05 18:30", "Shippy suggestions follow the plan", "", [
        ("OVERVIEW", [("Ask Shippy", [
            ("Suggestions react to the plan", [
                "After the selected voyage, the questions lead with what needs attention: an uncovered committed cargo, an edited plan, the nearest switch alert, the tightest laycan or an unassigned market cargo",
                "They update when new data, pins, rules or an applied switch change the plan",
            ]),
            "Shippy's context now includes the switch alerts, how an edited plan compares with the recommendation, and the market cargoes left unassigned, so it can answer those questions",
        ])]),
    ]),
    ("1.66", "2026-12-05 16:00", "Ballast arcs and a sharper switch search", "", [
        ("VOYAGES", [("Route map", [
            "Ballast legs are drawn as arcs again: the data pack's ballast distances are great-circle estimates, so the line now matches the distance the calculation uses. Laden legs keep their sea lanes",
        ])]),
        ("OVERVIEW", [("Bug fixes", [
            "The switch search re-checks each ship's largest legal lift at every stress level, so a ship that needs a slightly smaller lift after a discharge delay no longer counts as dropping out (CC-01: MF-03 now holds through 30 days instead of switching at 4.54)",
            "The fleet plan's switch point is reported to within 0.01 points (+23.11% fuel on the 9-voyage plan)",
        ])]),
        ("DOCUMENTS", [("Assumptions", [
            "Market hire is described as the common March 5TC of USD 18,900/day with no fuel-efficiency adjustment (Clarifications Round 2, answer 9)",
        ])]),
    ]),
    ("1.65", "2026-12-05 05:30", "Sea-lane routes and a steadier globe", "", [
        ("VOYAGES", [("Route map", [
            ("Sea lanes", ["Ballast and laden legs follow precomputed shipping lanes round land instead of straight arcs, on the globe and the Overview map",
                           "Lanes come from the Eurostat MARNET network; the passage chosen for each leg is the one closest to the distance used in the calculation, and loaded Capesizes never use Panama",
                           "Calculation distances are unchanged"]),
            "Selecting a port, opening a cargo, stepping between ports and recentring all frame the port the same way, pulled back just enough to show the start of its legs",
        ]), ("Bug fixes", [
            "Country and port labels no longer jump between sizes during camera flights or wheel zoom; they ease and fade instead",
            "Wheel zoom after selecting a port no longer makes the globe bob",
            "The loading skeleton no longer shows three long bars",
            "Illustrative vessels no longer flicker or overlap, and the Illustrative routes label is removed",
            "Failing figures in the check tooltip are underlined as well as bold",
        ])]),
        ("OVERVIEW", [("Fleet plan", [
            "Portfolio contribution after hire has a tooltip explaining what is deducted",
        ])]),
        ("GLOBAL", [("Bug fixes", [
            "Holding Tab and pressing Shift goes to the previous tab, wrapping from Overview to Settings",
        ])]),
    ]),
    ("1.64", "2026-12-05 03:30", "Dataset tab, keyboard shortcuts and one-click switches", "", [
        ("GLOBAL", [("Navigation", [
            "Fleet, Freight and Ports are combined into one Dataset tab with a button for each view",
            "The sidebar is grouped with dividers: Overview, AI Assistant, Voyages and Analytics; then Dataset and Reports; then Documents and Settings",
            ("Keyboard shortcuts", ["Hold Shift and press Tab for the next tab; hold Tab and press Shift for the previous tab, which wraps from Overview to Settings",
                                    "Help in the profile menu lists every shortcut with keycaps"]),
        ]), ("UI/UX", [
            "The profile menu is 25% narrower",
            "The laycan month picker drops the box around its arrows, lines them up with Jan and Apr, and uses larger year and month text",
            "Dot separators are replaced with plain wording across every tab, and faded notes beside ? icons are folded into their tooltips",
        ]), ("Bug fixes", [
            "The laycan month picker now loads its calendar view instead of falling back to the plain list",
        ])]),
        ("OVERVIEW", [("Fleet plan", [
            "Clicking the swap in a switch alert applies it and re-plans the rest; the plan is then marked Alternative plan with a Restore recommended button",
            "Clicking a vessel in the fleet timeline focuses it, as in the plan card",
            "Up and Down move through the plan rows",
            "The select-a-row hint above the plan is removed",
        ]), ("Bug fixes", [
            "Opening a row menu after a rerun no longer raises a page error",
        ])]),
        ("VOYAGES", [("UI/UX", [
            "The globe shows a skeleton with a left-to-right ripple while loading, then the route columns rise from left to right",
            "Left and Right step between ports, Space opens the shown port, and Down moves to the search box and then the ranking menu",
            "KPI figures match the Overview size, with fuel and stage days in a panel beside them",
            "The red check tooltip puts the failing figures in bold",
            "How to use is shorter",
        ])]),
        ("ANALYTICS", [("UI/UX", [
            "Feasible only turns blue when active",
            "KPI figures match the Overview size, with their details in a panel beside them",
            "Heat-map cells are clickable and focus the pairing, in step with the TCE bubbles",
            "The filter labels sit on one line, and waterfall amounts sit inside their columns where they fit",
        ])]),
    ]),
    ("1.63", "2026-12-05 00:10", "Switch alerts, trader reasons and rate overrides", "", [
        ("OVERVIEW", [("Fleet plan", [
            ("Switch alerts", ["A pulsing green dot marks a planned voyage whose vessel could change if fuel moves within ±20% or a delay of up to 5 days occurs",
                               "Click the dot to see the swap icon and the vessel that would take over, with the gap and what changes the decision"]),
            ("Trader reasons", ["Record reason… in the plan row menu saves why you chose differently from the recommendation",
                                "It is greyed out until that vessel's assignment differs from the recommendation, and noted rows show Reason noted"]),
        ]), ("Alternatives", [
            "Individual and Whole plan views: Whole plan shows the runner-up plan, its gap in dollars and percent, and the gap split into freight, hire, fuel and port costs with ballast distance and days",
            "Hovering any option explains why it passes or fails, with the figures behind each failed check",
        ])]),
        ("VOYAGES", [("UI/UX", [
            "When ranking by TCE, a ? beside the lead explains that the near-tie gap is measured on contribution after hire",
            "The three main cards and the first vessel card fit without scrolling on 14-inch and 16-inch laptops",
        ])]),
        ("SETTINGS", [("Market rates", [
            "Market hire by vessel and freight by cargo can be overridden, pre-filled with the defaults, with Save and Reset to defaults",
        ])]),
        ("REPORTS", [("Exports", [
            "Reports and CSV exports include the inputs in use, each marked Default or Override, and any trader reasons",
        ])]),
        ("GLOBAL", [("UI/UX", [
            "Spacing uses one four-step scale that adapts to the screen: 6, 12, 18 and 24 px on 14-inch laptops, 8, 16, 24 and 32 px on 16-inch laptops, and 10, 20, 30 and 40 px on large monitors",
        ])]),
    ]),
    ("1.62", "2026-12-04 22:11", "Cargill Round 2 engine", "", [
        ("GLOBAL", [("Engine", [
            "Market vessel hire is the common March 5TC rate, $18,900/day, so fuel efficiency is counted once, in each voyage's bunker cost",
            "The largest legal lift is found in whole 100 t steps, so it no longer falls up to 199 t short",
            "Fuel price, loading delay, discharge delay and delay before arrival can be applied to a single voyage or to the whole fleet plan",
            "Rankings flag a near tie when the contribution gap is 1% or less, split the gap into freight, hire, fuel and port costs, and find the change that would switch the leader",
        ]), ("Bug fixes", [
            "Ranking by stressed contribution measures the near-tie gap on stressed contribution, so the flag and the percentage match the ranking",
            "An unknown vessel or cargo is named in the error instead of a fixed list of IDs",
        ])]),
        ("OVERVIEW", [("Fleet plan", [
            "Market vessels can still be chartered for either cargo type by default, or for committed cargoes only",
            "Scenarios, the runner-up plan and switch points respect the charter policy, vessel rules and pinned assignments",
        ])]),
    ]),
    ("1.61", "2026-12-04 01:43", "Drag the navigation rail and reset page selections", "", [
        ("GLOBAL", [("Navigation and selectors", [
            "Click a line in the Voyages or Shippy rail to jump, or hold and drag it to scroll. The separate menu button has been removed",
            "The reset arrow beside Laycan month clears the shared voyage selections and restores the current page's filters. It preserves fleet plan edits and chat history",
        ])]),
        ("VOYAGES", [("Section navigation", [
            "The rail opens wide enough for Specifications and feasibility to fit on one line. All three destinations have the same row height",
        ])]),
    ]),
    ("1.60", "2026-12-04 01:07", "Refine voyage search, chart fills and tour replay", "", [
        ("VOYAGES", [("Search and map", [
            "Find a voyage uses a 36 px heading. The search controls sit midway between the globe and the bottom of the landing page",
            "A blue gradient fades below the map and a faint white rim follows the horizon. The route card has rounded corners and the illustrative vessels caption has been removed",
            "The right-hand rail links to Find a Voyage, Specifications and feasibility, and Voyage details",
        ])]),
        ("ANALYTICS", [("Charts", [
            "Bunker-month and lift sensitivity shade the area below each vessel's line. The colors follow the lines through crossings",
            "Freight revenue and voyage time start with stationary gray tracks. Each colored segment fills from left to right in sequence",
        ])]),
        ("GLOBAL", [("Profile", [
            "Profile actions align their icons and text on the left. Replay page tour closes the menu, resets all page tours and starts the current tour when available",
        ])]),
    ]),
    ("1.59", "2026-12-04 00:30", "Keep ships and country names anchored on the globe", "", [
        ("VOYAGES", [("Globe", [
            "Illustrative ships follow persistent offshore tracks when you pan and zoom. Zooming in gradually reveals finer tracks",
            "Country names stay at fixed geographic centers. Island groups share a single label, and small countries including Singapore and Taiwan have compact regional labels",
        ])]),
    ]),
    ("1.58", "2026-12-04 00:00", "Raised country lettering and fewer ships", "", [
        ("VOYAGES", [("Globe", [
            "Country names hover above the terrain in curved, extruded lettering that follows the globe as you rotate and zoom",
            "The globe shows about one fifth as many illustrative vessels. Each ship still follows a clear offshore track",
        ])]),
    ]),
    ("1.57", "2026-12-03 22:46", "Navigate voyage details and long Shippy conversations", "", [
        ("VOYAGES", [("Voyage details", [
            "The fuel plan, opening-fuel ledger and port draft checks follow the app theme. Sorting and data downloads remain available",
            "Use the right-hand rail to reach the map, specifications, diagnostics, economics, timeline or methodology. Choosing a collapsed diagnostic opens it",
            "Small orange rectangles move offshore on the globe. These illustrative vessels stay clear of mapped land and stop moving when reduced motion is enabled",
        ])]),
        ("ASK SHIPPY", [("Conversation navigation", [
            "Long conversations have a right-hand rail for returning to earlier questions in the drawer and the full assistant view",
        ])]),
    ]),
    ("1.56", "2026-12-03 22:22", "Keep the Voyages globe in perspective", "", [
        ("VOYAGES", [("Globe", [
            "The globe opens at the first loading port in the search list, currently Dampier, Australia. Country names are three times larger",
            "The selected port is orange. Other route cylinders keep their legend colors, including pink for the laden destination",
            "Route previews and fitted routes share an angled view through zoom, drag and recenter. Terrain detail stays consistent while dragging",
        ])]),
        ("ASK SHIPPY", [("Readability", [
            "Tables in Shippy answers and operator guide excerpts use the chat theme for readable headers and cells in dark and light mode",
        ])]),
    ]),
    ("1.55", "2026-12-03 21:38", "Ask Shippy about fleet rules and voyage results", "", [
        ("ASK SHIPPY", [("Operator guide", [
            "Shippy can explain the four vessel rules, the two All charters policies and what happens when a rule conflicts with an assignment pin",
            "Shippy can look up how to release plan edits, preview alternatives, investigate unassigned cargo, interpret lift and laycan displays, and read the Voyages map",
        ])]),
    ]),
    ("1.54", "2026-12-03 20:28", "Keep the voyage map focused on relevant ports", "", [
        ("VOYAGES", [("Ballast and laden legs", [
            "The crosshair returns to the selected port at the current zoom, even after panning to another route endpoint",
            "Nearby selected and route ports attract the camera while panning or zooming. Other map pins stay available to inspect",
            "Colored route cylinders fade to transparent at the tip like the gray pins, including ports with multiple route colors",
        ])]),
    ]),
    ("1.53", "2026-12-03 19:52", "Match port arrows to map direction", "", [
        ("VOYAGES", [("Port globe", [
            "The left arrow visits the nearest unvisited port to the west and the right arrow visits the nearest unvisited port to the east. The opposite arrow takes you back one hop",
        ])]),
    ]),
    ("1.52", "2026-12-03 19:38", "Explore neighboring ports and voyage routes", "", [
        ("VOYAGES", [("Port globe", [
            "Voyages opens at the Krishnapatnam coast. Scroll out for the wider globe",
            "The arrows visit the nearest unvisited port by great-circle distance. Reversing direction retraces the previous hop",
            "Country names float over the land in translucent white on the port and route maps",
        ]), ("Voyage results", [
            "Pan and zoom freely once cargo results are open. The port card shows route details and the cargo-opening action disappears",
            "Endpoint cylinders and route lines use the legend colors. Ports serving several roles show color bands",
        ])]),
    ]),
    ("1.51", "2026-12-03 19:09", "Sharper coasts and port-to-port navigation", "", [
        ("VOYAGES", [("Globe", [
            "Both zoom levels share the slate land and sea palette. A 4096-pixel Natural Earth coastline mask sharpens the wide view, and closer views show denser pentagonal columns",
            "After a drag or zoom, the nearest port settles in the center even if all ports started offscreen. The centered cylinder turns orange, and every cylinder fades at the tip and has a larger clickable area",
            "Escape and Back step through previous views, including from cargo results back to the port preview. Side navigation uses larger bare chevrons",
            "Hover or focus the question mark for guidance beside the icon, or tap it on a touchscreen",
        ])]),
    ]),
    ("1.50", "2026-12-03 18:39", "Preview ports on the orbital globe", "", [
        ("VOYAGES", [("Globe", [
            "The opening map shows a smooth slate globe below a starry navy sky. Zooming in raises five-sided land columns using the elevation map",
            "Port dots and cylinders are twice their previous size. Teal cargo beacons glow. A stronger magnetic pull helps centre nearby ports",
            "Click a port once to preview it. Click the same teal beacon again or choose View cargoes to open its cargo results. Gray ports stay in preview",
            "Back, recenter and zoom sit at the lower left, with coordinates and zoom at the lower right. Help stays at the upper left",
        ])]),
    ]),
    ("1.49", "2026-12-03 18:04", "Port close-ups on the Voyages globe", "", [
        ("VOYAGES", [("Explore ports", [
            "Select a port for an angled close-up of the coastline. Nearby terrain gains finer relief as the camera approaches, and the laden route glows pink in the close-up",
            "The side chevrons move between ports. Back to globe returns to the opening map. Dragging or scrolling near a port gently draws it toward the centre",
            "Teal beacons mark ports with open loading cargoes. Gray beacons mark the other ports. The sky is navy",
        ]), ("Map controls", [
            "Open How to use with the question mark at the upper left. The taller opening map moves Find a voyage lower, and the zoom icons are centred in their buttons",
        ])]),
    ]),
    ("1.48", "2026-12-03 17:38", "Edit the fleet plan and explore ports in relief", "", [
        ("OVERVIEW", [("Fleet plan", [
            "Charters can carry both committed and market cargoes by default. The planner covers as many commitments as possible before maximising contribution after hire",
            "Right-click a plan row or open its actions menu to replace an assignment, swap two ships or impose a rule. The assignment diagram supports dragging and clicking",
            "Alternatives opens with both charter policies, their commitment coverage and their contribution after hire. Infeasible options include the reason",
        ])]),
        ("ASK SHIPPY", [("Plan edits", [
            "Ask Shippy to assign cargo, swap vessels, impose or release rules, or restore the recommended plan. Overview reflects edits for the current session",
        ])]),
        ("VOYAGES", [("Port globe", [
            "The sculpted plaster globe uses raised terrain and pulsing port beacons. Hover for a port name and select a beacon to frame the port and see its details",
        ])]),
    ]),
    ("1.47", "2026-12-03 06:21", "A taller horizon for voyage search", "", [
        ("VOYAGES", [("Port globe", [
            "The taller opening map shows the curved upper edge of the globe, one zoom step back from its earlier view. Find a voyage and How to use sit below it",
            "Land uses `#9c7c38` with 20% thinner dark-gold outlines",
        ])]),
        ("GLOBAL", [("Month picker", [
            "Overview and Voyages use the same month button size. The year number sits between the navigation arrows",
        ])]),
    ]),
    ("1.46", "2026-12-03 06:05", "From port search to a voyage route", "", [
        ("VOYAGES", [("Port globe", [
            "Explore from a wider view on a square, edge-to-edge navy map with navy port markers and dark gold borders",
            "Ports without loading cargoes show a message beneath the centred search. Ports with cargo move the search left and the globe into the route panel",
            "The ranked voyage globe shows the laden leg and candidate ballast legs. Hover over an endpoint for its role, vessels and ballast speeds",
            "How to use sits higher, with the Search instructions first",
        ])]),
        ("GLOBAL", [("Layout", ["Aligned the laycan month button with the other voyage selectors"])]),
    ]),
    ("1.45", "2026-12-03 05:48", "A new month picker and port globe", "", [
        ("GLOBAL", [("Month picker", [
            "Browse twelve months at a time with year arrows. Use laycan month sits below the grid",
            "The Overview date button has room for its full label and wraps onto a new row on smaller screens",
        ])]),
        ("VOYAGES", [("Port globe", [
            "Gold land rises above a black sea with softly lit borders. Hover over a hot-pink port to see its name and pulse",
            "Click a port to centre it and see its loading cargoes. Use the zoom buttons to separate nearby ports",
        ])]),
    ]),
    ("1.44", "2026-12-03 05:30", "Explore voyage ports on a globe", "Choose a port directly from the map", [
        ("VOYAGES", [("Port search", [
            "Drag the full-width globe to rotate it, zoom to separate nearby ports and select a dot to see its loading cargoes",
            "The Find a voyage heading sits directly above the search field. The landing page opens with the map",
        ])]),
    ]),
    ("1.43", "2026-12-03 05:03", "Month picking and voyage search", "Choose bunker prices by month and year", [
        ("GLOBAL", [("Navigation", [
            "Page titles use the Recommended Plan heading size",
            "Overview, Voyages, Analytics, Reports and the assistant share a year and month picker. Choose Use laycan month to return to cargo-based pricing",
            "Months without bunker prices show a two-line message. Select another month to resume",
        ])]),
        ("VOYAGES", [("Search", [
            "Search and ranking start in the centre with How to use on the right, then slide into the results column. Compact screens stack the cards",
        ])]),
    ]),
    ("1.42", "2026-12-03 04:46", "Overview KPI layout restored", "The portfolio card has room for its full dollar value and voyage count", [
        ("OVERVIEW", [("Layout", ["Restored the wider portfolio contribution card, inline voyage count and previous responsive card layout"])]),
    ]),
    ("1.41", "2026-12-03 04:22", "Fleet chart readability and page controls", "Vessel comparisons keep their colours as filters change", [
        ("ANALYTICS", [("Changes", [
            "Vessel and cargo selection help follows the active theme and opens on hover or keyboard focus",
            "Each managed vessel has its own colour across both sensitivity charts. Monthly points are smaller and the lines draw from left to right on scroll",
            "Revenue to contribution grows from each step’s starting value. All chart animations respect reduced motion",
            "Freight and voyage-stage legends wrap by label. Stacked segments meet edge to edge",
        ])]),
        ("OVERVIEW", [("Layout", ["All five KPI cards share the same size, including portfolio contribution after hire"])]),
        ("NAVIGATION", [("Layout", ["Removed the voyage selectors from Fleet, Freight, Ports, Documents and Settings"])]),
    ]),
    ("1.40", "2026-12-03 03:34", "Fleet filter and portfolio divider", "Analytics opens on feasible pairings", [
        ("ANALYTICS", [("Changes", [
            "Feasible only starts selected and remembers your choice for the session",
            "Only coloured cost and voyage-stage segments grow on scroll. The grey contribution and chart labels stay in place",
        ])]),
        ("OVERVIEW", [("Changes", [
            "A full-height divider separates the portfolio title and dollar amount from the voyage count",
        ])]),
    ]),
    ("1.39", "2026-12-03 03:03", "Fleet walkthroughs and laptop layout", "Follow each comparison from its inputs to the report", [
        ("ANALYTICS", [("Changes", [
            "The tour starts at the four voyage selectors, visits the ranking, KPIs and each chart, and returns to Download report",
            "Hover the Vessels or Cargoes question mark for multi-select instructions. Lift basis now uses a plain label",
            "The freight revenue and voyage stage bars grow into view on scroll, respecting reduced-motion preferences",
        ])]),
        ("OVERVIEW", [("Changes", [
            "The tour covers Fleet timeline and Next availability before Ask Shippy",
            "Portfolio contribution after hire separates the dollar amount from its voyage count. Panels reflow when the available width narrows",
        ])]),
    ]),
    ("1.38", "2026-12-03 02:26", "Unassigned cargoes and partial coverage", "See why a cargo was left out of the fleet plan", [
        ("OVERVIEW", [("Fleet plan", [
            "Unassigned lists missed commitments and untaken market cargoes, with vessel checks or the cost of including a feasible cargo",
            "When full coverage is impossible, Overview identifies the best partial plan and checks whether extending an uncovered cargo’s laycan close would improve coverage",
            "Alternatives show when a change costs commitment coverage",
        ])]),
    ]),
    ("1.37", "2026-12-03 01:48", "Fleet comparison controls and failed pairings", "Contract maximum shows why a pairing fails", [
        ("ANALYTICS", [("Changes", [
            "Lift basis and Ranking objective use matching dropdowns. Vessels, Cargoes and Show share their height",
            "The heatmap gives each failed pairing a neutral tile. Hover its cross to see the failed checks, including when every pairing fails",
            "Feasible only keeps the total number of evaluated pairings in the KPI. Clearing a fleet filter now clears the comparison",
        ])]),
    ]),
    ("1.36", "2026-12-03 01:30", "First visit to Analytics", "Overview clears before Analytics starts loading", [
        ("ANALYTICS", [("Bug fixes", [
            "Switching from Overview clears its panels and chat drawer before rendering Analytics. Charts appear as their browser components finish loading, without flashing skeleton blocks",
        ])]),
    ]),
    ("1.35", "2026-12-01 05:46", "Laycan unit selector contrast", "Days and Hours follow the dashboard theme in Settings", [
        ("SETTINGS", [("Bug fixes", [
            "The selected laycan unit uses the same blue as Lift basis, and both labels stay readable in dark and light mode",
        ])]),
    ]),
    ("1.34", "2026-12-01 05:41", "Laycan units and Analytics controls", "Choose how to display arrival slack and compare the same risk colours on Overview and Analytics", [
        ("ANALYTICS", [("UI/UX", [
            "Vessels and Cargoes use joined multi-select buttons. The report label aligns with its download icon, and its tour highlight fits the button",
            "Tightest laycan slack uses red below three days, yellow at three days and green above three days",
        ])]),
        ("SETTINGS", [("Display", ["Choose Days or Hours for laycan slack in cards, charts and tables. The choice lasts for the session"])]),
        ("VOYAGES", [("Bug fixes", [
            "Leaving Overview hides its outgoing panels immediately. Opening a cargo with no lift resolves its suggestion in the same page load",
        ])]),
    ]),
    ("1.33", "2026-12-01 01:29", "Overview voyage count and laycan buffer", "The portfolio voyage count stands out and the tightest arrival buffer has a colour cue", [
        ("OVERVIEW", [("UI/UX", [
            "Portfolio contribution shows the voyage count in larger type beside its label",
            "Hover or focus Avg TCE for the curve-month prompt, or Tightest laycan slack for the arrival-buffer explanation",
            "The slack value is red below three days, yellow at three days and green above three days",
        ])]),
    ]),
    ("1.32", "2026-12-01 00:14", "Overview KPI spacing", "Overview details now appear on separate lines", [
        ("OVERVIEW", [("UI/UX", [
            "The pricing timestamp and KPI notes use line breaks in place of dot separators",
            "The gap between each KPI title and its value is reduced from 6 px to 3 px",
        ])]),
    ]),
    ("1.31", "2026-12-01 00:00", "Overview totals and fleet availability", "The fleet plan shows whole-dollar totals and separates location from the previous cargo", [
        ("OVERVIEW", [("UI/UX", [
            "Portfolio contribution and bunker cost show the engine totals rounded to the nearest dollar",
            "KPI cards use larger titles and values, with supporting details on the right where space allows",
            "The plan’s status badges align with the right edge of the Status heading",
            "Next availability lists Location and After in separate right-aligned columns for owned vessels and chartered redeliveries",
        ])]),
    ]),
    ("1.30", "2026-11-30 23:14", "Analytics filters and chart help", "Selected vessels and cargoes are easier to spot, and each chart has its own guide", [
        ("ANALYTICS", [("UI/UX", [
            "Selected vessels and cargoes use the same blue as the active lift basis in both themes",
            "Hover over the question mark beside any chart title, or focus it with Tab, to read how to interpret that chart",
        ])]),
    ]),
    ("1.29", "2026-11-30 22:40", "Voyages checks and vessel details", "The Checks dots explain feasibility and voyage details follow the focused vessel", [
        ("VOYAGES", [("Bug fixes", [
            "Hover or keyboard-focus a Checks dot to see the vessel’s failed checks and figures, or confirmation that it passes",
            "Fuel and draft diagnostics, economics, the timeline and full engine output open on the same vessel and lift as the route map. Selecting another vessel updates them together",
        ])]),
    ]),
    ("1.28", "2026-11-30 21:39", "Analytics table and report controls", "The pairings table follows the theme and the report sits beside the voyage selectors", [
        ("ANALYTICS", [("UI/UX", [
            "All pairings follows the light and dark theme switch, including its sortable headers",
            "Download report sits at the right of the vessel, cargo, lift and bunker-month selectors",
            "How to read the charts explains all seven charts, their units and the marks used for failed checks",
        ])]),
    ]),
    ("1.27", "2026-11-30 19:34", "Shared Analytics ranking controls", "The fleet charts and the selected cargo comparison use the same lift and ranking objective", [
        ("ANALYTICS", [("Calculations", [
            "Typing a lift applies that tonnage to the selected cargo ranking and the fleet comparison",
            "The heatmap and sensitivity charts follow contribution after hire, daily TCE or stressed contribution",
            "The bunker-month chart holds each pairing’s lift fixed while fuel prices change",
        ])]),
    ]),
    ("1.26", "2026-11-27 04:19", "Check dots, full-screen Voyages", "Voyages fits the screen and the checks read as dots with reasons", [
        ("VOYAGES", [("UI/UX", [
            ("Checks", ["The Checks column is a green or red dot and sits last in the specifications and feasibility table",
                        "Hovering or focusing a red dot lists every failed check with its figures, such as how late the laycan is missed"]),
            ("Layout", ["The search card, route map and specifications table fill the screen; the market strip and voyage details sit below",
                        "The table shows its top three ranks and scrolls inside for the rest; the map takes the remaining height",
                        "On shorter screens the panels grow so the first vessel card is never cut off"]),
            "The Selected voyage heading and its summary card are removed",
        ])]),
        ("SETTINGS", [("Bug fixes", ["The active policy and assumptions follow dark mode instead of showing on a light panel"])]),
        ("DOCUMENTS", [("Bug fixes", ["Inline code and the engine policy follow dark mode"])]),
    ]),
    ("1.25", "2026-11-27 03:38", "Database-ready data layer", "The app can read its data from a SQL database as well as the data-pack files", [
        ("GLOBAL", [("Data", [
            ("Database connection", ["The data can come from a SQL database instead of the CSV files, chosen in the app's secrets",
                                     "The database is re-read every 10 minutes by default, so new rows appear without a restart",
                                     "If the database is briefly unreachable, the app keeps the last good data",
                                     "`python -m voyage.db_load` creates the tables and loads them from the CSV files"]),
            "Database data passes the same checks as the files, and incomplete data is rejected with the problem named",
        ])]),
        ("AI ASSISTANT", [("UI/UX", [
            "The vessels, cargoes and price months the assistant accepts now come from the data, so new records work straight away",
        ])]),
        ("DOCUMENTS", [(None, ["New data sources guide in docs/data_sources.md"])]),
    ]),
    ("1.24", "2026-11-26 03:55", "Medal ranks, one-vessel ticker", "Ranks read at a glance and the ticker follows one vessel", [
        ("OVERVIEW", [("UI/UX", [
            "KPI values count up again each time you come back to Overview",
        ])]),
        ("VOYAGES", [("UI/UX", [
            ("Ranks", ["Rank 1, 2 and 3 are gold, silver and bronze; later ranks and Not ranked stay plain",
                       "The specifications and feasibility table shows each rank as a tag beside the vessel code"]),
            "The ticker board shows only the selected vessel, or the rank 1 vessel when none is selected",
        ])]),
        ("DOCUMENTS", [("UI/UX", [
            "Patch notes show one block per date with its version range and every change, without push times",
        ])]),
    ]),
    ("1.23", "2026-11-26 03:37", "Click to select, counting KPIs", "Whole cards and table rows select a vessel, and Overview KPIs count up", [
        ("GLOBAL", [("Bug fixes", [
            "Updating a page no longer blanks it for a moment; it stays in place while it updates",
        ])]),
        ("OVERVIEW", [("UI/UX", [
            "KPI values count up when they first show and count to the new figure when they change",
        ])]),
        ("VOYAGES", [("UI/UX", [
            ("Vessel selection", ["Clicking anywhere on a candidate card selects that vessel",
                                  "Clicking a row in the specifications and feasibility table selects that vessel"]),
        ])]),
    ]),
    ("1.22", "2026-11-26 00:18", "Steadier plan, vessel links", "Plan rows hold still while they update, and vessel codes on Voyages select the vessel", [
        ("OVERVIEW", [("Bug fixes", [
            "Picking a row in The plan no longer pushes the rows above and below while the page updates",
            "The map's view switcher stays in its corner while the map updates",
        ])]),
        ("VOYAGES", [("UI/UX", [
            ("Vessel links", ["Each vessel code in a candidate card is an underlined link that selects it, replacing Select vessel",
                              "Vessel codes in the specifications and feasibility table select the vessel too"]),
            "The line under Evaluated vessels is removed",
        ])]),
    ]),
    ("1.21", "2026-11-24 05:28", "Paged patch notes", "Patch notes are grouped by date and paged, five dates at a time", [
        ("DOCUMENTS", [("UI/UX", [
            ("Patch notes", ["Pushes made on the same date are combined into one note, with a row per push",
                             "Pages of five dates replace the version dropdown, with Newer and Older under the notes",
                             "Only the notes scroll; the back link, page range and pager stay in place",
                             "The back link is plain text instead of a button"]),
        ])]),
    ]),
    ("1.20", "2026-11-24 04:14", "Patch notes", "Every pushed change now has its own patch note, inside Documents", [
        ("DOCUMENTS", [(None, [
            ("Patch notes", ["A Patch notes button in Documents opens the full change history",
                             "Pick any version above the notes to read what changed in that push",
                             "Each patch lists its changes by page, with bug fixes called out separately"]),
        ])]),
    ]),
    ("1.19", "2026-11-23 20:14", "Native dialog and popover", "The tour and the Ask Shippy drawer now use the browser's own top layer", [
        ("GLOBAL", [("UI/UX", [
            ("Page tour", ["The tour panel is a dialog element, still non-modal so the page stays usable",
                           "It fades in from `@starting-style` and fades out before it is removed"]),
            ("Ask Shippy drawer", ["Opens in the top layer with a native backdrop instead of stacked layers",
                                   "Slides in and out with `allow-discrete` display and overlay transitions",
                                   "Clicking anywhere outside the drawer closes it"]),
            "The slash shortcut menu shows above the open drawer",
        ]), ("Stability", [
            "The separate backdrop element and sidebar veil are removed",
            "Browsers without popover support keep the previous slide-in drawer",
        ])]),
    ]),
    ("1.18", "2026-11-22 20:29", "Tours reset on restart", "Page tours show again every time the app restarts, but not on a browser refresh", [
        ("GLOBAL", [("UI/UX", [
            "Tour seen-state is tied to the current app run, so a refresh keeps tours dismissed",
            "Restarting the app shows every page tour again",
        ])]),
    ]),
    ("1.17", "2026-11-22 19:14", "Page tours and a clearer Voyages", "First-visit tours on four pages, explanations for every Voyages control and a cleaner Overview", [
        ("GLOBAL", [("UI/UX", [
            ("Page tours", ["Overview, Voyages, AI Assistant and Analytics each open a 3 to 5 step tour on first visit",
                            "Tour copy stays under 140 characters and says what you gain",
                            "Replay page tour in the profile menu shows it again"]),
        ]), ("Bug fixes", [
            "Fixed the profile Save button being unreadable in dark mode; it is now the primary button",
        ])]),
        ("OVERVIEW", [(None, [
            "Titled Recommended Plan, with the plan banner removed so every card moves up",
            "The voyage count now sits on the portfolio contribution tile",
            "The first voyage is focused on load, so the map shows one route; clearing it shows the whole plan",
        ])]),
        ("VOYAGES", [(None, [
            "The search card matches the width of the four selectors above it",
            "A What each control does guide sits beside it, and behind How this page works once a cargo is open",
            ("Search", ["Typos now find a match through fuzzy search",
                        "Exact codes and literal matches still rank first"]),
        ])]),
    ]),
    ("1.16", "2026-11-12 16:56", "Each vessel at its own best lift", "While the lift is the suggestion, every vessel is ranked at the lift that suits it best", [
        ("VOYAGES", [(None, [
            "Each vessel is ranked at its own best lift within the cargo tolerance, shown on its card and in the table",
            "A selected vessel's voyage uses that lift",
            "A typed lift still applies to every vessel",
            "The CSV export carries each row's lift",
        ])]),
    ]),
    ("1.15", "2026-11-12 16:18", "Suggested lift and rank method", "Pick a cargo and a rank method; the lift is filled in for you", [
        ("VOYAGES", [(None, [
            ("Suggested lift", ["Picking a cargo fills the lift box with the best lift within the cargo tolerance",
                                "The lift stays editable, and a typed lift is kept when the rank method or price month changes",
                                "Use suggested lift restores the suggestion"]),
            ("Rank by", ["Choose contribution after hire, TCE before hire or stressed contribution",
                         "Ranks, the top tag, the lead and the market strip follow the chosen objective",
                         "Shared with the Analytics ranking objective"]),
        ])]),
    ]),
    ("1.14", "2026-11-11 02:04", "Fleet allocation", "The plan now covers committed and market cargoes, chartering in where it pays", [
        ("ENGINE", [(None, [
            "Each owned vessel is planned onto a committed or market cargo",
            "Market vessels are chartered in where that covers a committed cargo more profitably",
            "Every combination is searched, ranking coverage of committed cargoes first and then total contribution",
        ])]),
        ("OVERVIEW", [(None, [
            ("Alternatives", ["A new view beside The plan prices dropping each pairing",
                              "It also prices swapping owned vessels and every other use of a focused voyage"]),
            "Days are spelled out, the plan header fill and timeline count are removed",
            "The heat map compacts when more than three cargoes show",
        ])]),
        ("GLOBAL", [(None, [
            "The top bar, Voyages, Analytics, search and Shippy's tools now cover all 15 vessels and 11 cargoes",
            "Map positions added for the market ports",
        ])]),
    ]),
    ("1.13", "2026-11-11 01:07", "Market hire and freight", "Market vessels and cargoes are priced from the data pack's FFA references", [
        ("ENGINE", [(None, [
            ("Market hire offers", ["5TC for the delivery month, adjusted for fuel use"]),
            ("Market freight quotes", ["The rate that pays a pack-average Capesize the C3, C5 or 5TC TCE"]),
            "The engine now prices every vessel and cargo pairing",
        ])]),
        ("DOCUMENTS", [(None, [
            "New Market rate assumptions document with the method, cross-checks and linked sources",
        ])]),
        ("ASK SHIPPY", [("Bug fixes", [
            "Engine briefings are no longer flagged as truncated when only the short commentary hit the token limit",
            "The response limit is raised to 8,192 tokens",
        ])]),
    ]),
    ("1.12", "2026-11-11 00:23", "Timeline card alignment", "The voyage timeline card lines up with the cards around it", [
        ("VOYAGES", [("UI/UX", [
            "The timeline card matches the width of the economics and expander cards",
            "The laycan track is inset so its first and last stops sit clear of the card edge",
        ])]),
    ]),
    ("1.11", "2026-11-10 21:35", "Sharper heat map focus", "Clearer focus on the heat map and a plainer computed stamp", [
        ("ANALYTICS", [("UI/UX", [
            "The focused heat map cell is ringed in the accent and its axis labels are coloured",
            "Failed-check notes wrap so they stay inside their cells",
        ])]),
        ("OVERVIEW", [("UI/UX", [
            "The bunker cost note names the pricing basis",
            "The computed time is plain text, with a Laycan month pricing placeholder",
        ])]),
    ]),
    ("1.10", "2026-11-10 20:20", "Analytics filter row", "All Analytics filters fit on one tidy row", [
        ("ANALYTICS", [("UI/UX", [
            "One 32px row holds lift basis, vessels, cargoes, Feasible only and Download report",
            "Download report stays greyed out until a cargo is chosen",
            "Lift basis is the only control using the accent; the other selections use a neutral surface",
            "Vessel and cargo codes stay in mono, as in the charts and table",
        ])]),
    ]),
    ("1.9", "2026-11-10 20:20", "One lift search everywhere", "Ranking and the Overview plan now agree on each vessel's largest lift", [
        ("ENGINE", [(None, [
            "The ranking adds each vessel's largest loadable lift to its 1,000 t grid",
            "Ranking and plan share one load-limit check, to the nearest 100 t",
        ]), ("Bug fixes", [
            "Fixed CC-01 ranking MF-01 first while the plan chose MF-04; MF-04 now ranks first at 169,100 t",
        ])]),
        ("DOCUMENTS", [(None, ["The 100 t rounding is recorded in Modelling assumptions"])]),
    ]),
    ("1.8", "2026-11-10 18:23", "Draft-limited lifts", "Draft headroom is shown beside the ranking status instead of replacing it", [
        ("ENGINE", [(None, [
            "Draft headroom is a qualifier next to the status, so Dominant, Trade-off and Objective-dependent reach you",
        ]), ("Bug fixes", [
            "Fixed every winner being labelled Qualified because the lift search fills each vessel to its draft limit",
        ]), ("Stability", [
            "New checks: ballast absorbed by laycan waiting, waiting fuel counted once, the runner-up dominance rule",
            "Every cargo and objective must return a recommendation",
        ])]),
    ]),
    ("1.7", "2026-11-10 18:12", "November voyage rules", "The engine follows the 2 November methodology and ranks by objective", [
        ("ENGINE", [(None, [
            ("Fuel plan", ["Buy the minimum by grade before ballast and at the loading port, with no added time or fees",
                           "Keep 300 t VLSFO and 25 t MGO on board through discharge"]),
            ("Timing", ["Arrival at or before laycan closing qualifies; loading can finish after it closes"]),
            ("Draft", ["0.30 m headroom against the summer limit and both port limits, at laden departure"]),
            ("Ranking", ["Compare a cargo by contribution, TCE or stressed contribution",
                         "Stress adds 20% to bunkers, 15% to port charges and three idle days at loading"]),
        ])]),
    ]),
    ("1.6", "2026-11-09 02:50", "Shippy shortcuts and fleet analytics", "Slash shortcuts for Shippy and a full fleet-by-cargo Analytics dashboard", [
        ("ASK SHIPPY", [(None, [
            ("Slash shortcuts", ["`/voyages` fills the inputs and opens Voyages",
                                 "`/compare` ranks the fleet on a cargo, or runs vessels across cargoes",
                                 "`/analytics` opens Analytics, `/help` lists them all",
                                 "Typing / shows the list above the chat box; Tab or click fills one in"]),
        ]), ("Bug fixes", [
            "Chat no longer rubber-bands when you scroll up",
            "The New chat label lines up with its icon",
        ])]),
        ("ANALYTICS", [(None, [
            "Rebuilt as a fleet-by-cargo dashboard with lift basis, vessel, cargo and feasibility filters",
            "KPI row, contribution heat map, TCE against laycan slack, revenue split and voyage time by stage",
            "Bunker-month and lift sensitivity, a focus waterfall and a sortable table with CSV export",
            "Colours checked for colour-vision deficiency in both themes",
        ])]),
        ("GLOBAL", [("Stability", [
            "A test now stops angle brackets in the stylesheet, which made the whole sheet disappear",
        ])]),
    ]),
    ("1.5", "2026-11-09 01:31", "Browser crash fix", "Leaving Overview after opening Ask Shippy no longer freezes the browser", [
        ("GLOBAL", [("Bug fixes", [
            "Fixed the browser freezing or crashing after leaving Overview with the Ask Shippy drawer used",
        ]), ("Performance", [
            "The Voyages ticker is a still strip that scrolls sideways instead of an endless animation",
            "The map's loading shimmer stops and is removed once the map is drawn",
        ])]),
    ]),
    ("1.4", "2026-11-08 23:45", "Faster pages and an English map", "Page changes are quicker and every map label is in English", [
        ("GLOBAL", [("Performance", [
            "Country outlines are served once as a cached file instead of 267 KB inside every map",
            "Data tables, the stylesheet and the map template are cached per process",
            "The outgoing page is removed as soon as the new one starts streaming",
        ]), ("UI/UX", [
            "Land is drawn from Natural Earth with no tile server, so every map label is English",
            "Loading shimmer for the map and for anything waiting on a slow rerun",
        ])]),
        ("OVERVIEW", [(None, [
            "Square highlights in the plan and timeline, with matching slack text",
            "Green KPI notes for met obligations and a TCE premium",
            "Plain month options under one Pricing label",
        ])]),
    ]),
    ("1.3", "2026-11-08 22:36", "Overview plan and Ask Shippy", "Overview is rebuilt around the fleet plan, and Shippy moves into a drawer", [
        ("OVERVIEW", [(None, [
            ("Fleet plan", ["Committed cargoes are assigned to owned vessels at the best feasible lift",
                            "KPIs, routes, timeline and availability all come from this plan"]),
            "Plan table with row focus and a route map showing Selected or All voyages",
            "Fleet timeline with laycan brackets and slack, plus next availability",
            "Amber marks a tight laycan or a draft at its limit",
        ])]),
        ("ASK SHIPPY", [(None, [
            "A right-side drawer over the dimmed dashboard; close it with X, Escape or the backdrop",
            "The conversation and any draft survive while it is closed",
            "Context chip, suggested questions and compact answer tables with Open in Voyages",
        ]), ("Bug fixes", ["Fixed collapsed user chat bubbles"])]),
        ("GLOBAL", [(None, ["Selections persist on pages without selector widgets"])]),
    ]),
    ("1.2", "2026-11-08 18:38", "TCE heat map", "A real heat map on Home, driven by the same engine as everything else", [
        ("OVERVIEW", [(None, [
            ("TCE heat map", ["A vessel-by-cargo grid coloured by engine TCE",
                              "Clicking a cell selects that voyage; failed checks are marked with a dot"]),
            "Fuzzy, ranked search for Track your ship",
        ])]),
        ("ASK SHIPPY", [(None, [
            "Typed questions set cargo, vessel, lift and month directly, so KPIs update even if the model call fails",
            "Voyage inputs collapse into one line above the prompt",
            "Chat reads like a document, with your messages as bubbles",
        ])]),
        ("GLOBAL", [("UI/UX", ["The dark sidebar uses the graphite tokens", "Hover tooltips are removed"])]),
    ]),
    ("1.1", "2026-11-08 18:00", "Home fits the desktop", "KingFish Home fills a desktop screen and chat results link through", [
        ("OVERVIEW", [("UI/UX", ["Home is laid out to fit a desktop screen without scrolling"])]),
        ("ASK SHIPPY", [(None, ["Voyage results in chat connect to Home and Voyages"])]),
    ]),
    ("1.0", "2026-11-08 17:40", "KingFish", "OceanFlow becomes KingFish, with a redesigned Home", [
        ("GLOBAL", [("UI/UX", [
            "The app is renamed KingFish",
            "Navigation stays visible as an icon rail when the sidebar is collapsed",
        ])]),
        ("OVERVIEW", [(None, ["Home is redesigned around the voyage map and fleet KPIs"])]),
    ]),
    ("0.20", "2026-11-03 05:18", "Voyages rebuilt", "Voyages becomes a candidate comparison for one cargo", [
        ("VOYAGES", [(None, [
            "Every managed vessel is evaluated for one cargo and lift; choosing a vessel is optional",
            ("Candidate cards", ["Ranked by TCE and contribution, with laycan slack, draft headroom and voyage-stage bars",
                                 "Select vessel sets it across the app"]),
            "Specification and feasibility table with CSV export and a feasible filter",
            "Market strip: contract freight, the matching Baltic route, bunker prices and the lead over the runner-up",
            "Load-port and cargo search",
        ])]),
        ("GLOBAL", [("UI/UX", [
            "Shared map with curved routes, ringed port pins, mono labels and a re-centre control",
        ])]),
    ]),
    ("0.19", "2026-11-01 08:16", "Graphite restyle", "A calmer graphite look, with the voyage pickers moved next to the assistant", [
        ("GLOBAL", [("UI/UX", [
            "Neutral graphite palette with one sea-blue accent in both themes, on a 4px grid",
            "The top bar is removed; profile and theme toggle move to the sidebar footer",
            "Fixed-height KPI cards, aligned panel headers and a taller route map",
        ])]),
        ("ASK SHIPPY", [(None, [
            "Vessel, cargo, lift and price-month pickers sit above the chat box and open upwards",
        ])]),
        ("VOYAGES", [(None, [
            "The voyage timeline draws the laycan window to scale, with slack to close",
            "Profit margin reads Feasible or Infeasible, and an infeasible margin is greyed",
        ])]),
    ]),
    ("0.18", "2026-10-30 01:37", "Report download", "Download an Analytics report, and a smoother sidebar", [
        ("ANALYTICS", [(None, ["Download a report of the current analysis"])]),
        ("GLOBAL", [("UI/UX", ["The sidebar collapses smoothly"])]),
    ]),
    ("0.17", "2026-10-30 01:15", "New logo", "The supplied crown replaces the sidebar logo", [
        ("GLOBAL", [("UI/UX", ["Sidebar logo replaced with the supplied crown"])]),
        ("DOCUMENTS", [(None, ["Image and map credits list the new logo"])]),
    ]),
    ("0.16", "2026-10-30 00:51", "Assistant stays on topic", "Off-topic questions are declined before any engine call", [
        ("ASK SHIPPY", [(None, [
            "A scope check runs before every answer and declines questions outside freight planning",
            "At most three model calls per question",
        ])]),
        ("GLOBAL", [("UI/UX", ["Smoother chat and map interaction"])]),
    ]),
    ("0.15", "2026-10-29 23:24", "Empty selections on start", "Nothing is pre-selected, so no vessel or cargo is assumed", [
        ("GLOBAL", [(None, ["Voyage selections start empty"])]),
        ("ASK SHIPPY", [("Bug fixes", ["The assistant stays available while nothing is selected"])]),
    ]),
    ("0.14", "2026-10-29 23:15", "New chat welcome", "Starting a new chat brings back the welcome screen", [
        ("ASK SHIPPY", [("Bug fixes", ["New chat returns to the empty welcome state"])]),
    ]),
    ("0.13", "2026-10-29 23:07", "Personal welcome", "The empty assistant greets you by name", [
        ("ASK SHIPPY", [(None, ["The empty assistant shows a personal welcome and a short prompt"])]),
    ]),
    ("0.12", "2026-10-29 22:18", "Chat drafts and captions", "Fixes for drafts carrying across pages and overlapping captions", [
        ("GLOBAL", [("Bug fixes", [
            "Chat drafts no longer carry over between pages",
            "Captions no longer overlap content",
        ]), ("Stability", ["A test checks that no API key is committed or logged"])]),
    ]),
    ("0.11", "2026-10-28 18:05", "Clarified planning assumptions", "The engine applies the clarified fuel purchase and draft rules", [
        ("ENGINE", [(None, [
            "Planning purchases cover fuel shortfalls without adding days or cost",
            "Draft margin of 0.3 m below summer draft; port draft limits are a separate report-only check",
            "Working policy lives in `config/modelling.toml`",
        ])]),
        ("DOCUMENTS", [(None, ["Assumption log with confirmed arithmetic and questions awaiting Cargill"])]),
    ]),
    ("0.10", "2026-10-28 05:40", "Fuel audit by stage", "Fuel is audited stage by stage, and late laycans are documented", [
        ("ENGINE", [(None, [
            "Fuel inventory is audited through each voyage stage, separately for VLSFO and MGO",
            "Purchase requirements are reported as needs, not as scheduled deliveries",
            "Combinations that arrive after laycan closes are excluded",
        ])]),
        ("DOCUMENTS", [(None, ["New Modelling assumptions document"])]),
    ]),
    ("0.9", "2026-10-27 05:13", "Streamlined controls", "Fewer controls, and the dashboard fits the window", [
        ("GLOBAL", [("UI/UX", ["The dashboard fits the window at desktop sizes", "Controls on the main pages are simplified"])]),
    ]),
    ("0.8", "2026-10-27 04:52", "Responsive layout", "The layout adapts to narrower windows", [
        ("GLOBAL", [("UI/UX", ["The layout adapts to narrower windows", "Sidebar navigation between pages"])]),
    ]),
    ("0.7", "2026-10-27 04:20", "Grounded analyst reports", "Reports where every figure comes from an engine calculation", [
        ("ASK SHIPPY", [(None, [
            "Analyst briefings are built from engine results, so every figure is calculated",
            "Answers can include charts",
        ])]),
        ("GLOBAL", [("UI/UX", ["The dashboard is aligned with the product layout"])]),
    ]),
    ("0.6", "2026-10-26 04:54", "Dashboard fits the screen", "A real route map, and the dashboard and chat fit the window", [
        ("GLOBAL", [("UI/UX", [
            "The dashboard and chat fit the browser window",
            "A real route map with port pins",
            "Profile menu",
        ])]),
        ("DOCUMENTS", [(None, ["New Image and map credits document"])]),
    ]),
    ("0.5", "2026-10-26 04:26", "OceanFlow dashboard", "The first dashboard, with dark mode", [
        ("GLOBAL", [("UI/UX", ["New OceanFlow dashboard with KPI cards, voyage results and chat", "Dark mode"])]),
        ("DOCUMENTS", [(None, ["New Metric coverage document mapping each project metric to where the app shows it"])]),
    ]),
    ("0.4", "2026-10-26 03:56", "API client tidy", "A small clean-up with no change in behaviour", [
        ("GLOBAL", [("Stability", ["Removed stray whitespace in the API client"])]),
    ]),
    ("0.3", "2026-10-26 03:55", "Voyage engine and assistant", "The voyage engine and a layered assistant on top of it", [
        ("ENGINE", [(None, [
            ("Voyage engine", ["Calculates every vessel and cargo pairing in Python from the data pack",
                               "Duration, fuel, revenue, costs, TCE and feasibility checks"]),
            "The assistant can only reach the engine through validated Python tools",
        ])]),
        ("ASK SHIPPY", [(None, [
            "The model reads the question, Python tools compute the numbers and the model explains them",
        ])]),
    ]),
    ("0.2", "2026-10-26 03:46", "Connection test fix", "The model connection test has room to answer", [
        ("GLOBAL", [("Bug fixes", ["The free-model connection test no longer stops before replying"])]),
    ]),
    ("0.1", "2026-10-26 03:35", "First commit", "A starter that checks the model API connection", [
        ("GLOBAL", [(None, [
            "Connection check for the OpenRouter model API",
            "API keys are read from Streamlit secrets and kept out of Git",
            "Setup and run steps in the README",
        ])]),
    ]),
]


DATES_PER_PAGE = 5


def _when(patch):
    return datetime.strptime(patch[1], "%Y-%m-%d %H:%M")


def days():
    """[(date, [patches on that date, newest first])], newest date first."""
    grouped = {}
    for patch in PATCHES:
        grouped.setdefault(patch[1][:10], []).append(patch)
    return list(grouped.items())


def pages():
    """The dated notes split into pages of DATES_PER_PAGE dates."""
    dated = days()
    return [dated[i:i + DATES_PER_PAGE] for i in range(0, len(dated), DATES_PER_PAGE)]


def _text(value):
    """Escape, then set `backticks` as code."""
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", html.escape(value))


def _items(items):
    rows = []
    for item in items:
        if isinstance(item, tuple):
            lead, details = item
            rows.append(f'<li><b>{_text(lead)}</b><ul>' + "".join(f"<li>{_text(d)}</li>" for d in details) + "</ul></li>")
        else:
            rows.append(f"<li>{_text(item)}</li>")
    return "<ul>" + "".join(rows) + "</ul>"


def _merge(patches):
    """One set of sections for the day: same-named sections and subsections are joined, newest first."""
    merged = {}
    for patch in patches:
        for name, groups in patch[4]:
            section = merged.setdefault(name, {})
            for sub, items in groups:
                section.setdefault(sub, []).extend(items)
    return merged


def day_html(date, patches):
    """One date's note: date heading, the versions it covers, then every change that day, merged."""
    day = datetime.strptime(date, "%Y-%m-%d")
    newest, oldest = patches[0][0], patches[-1][0]
    versions = f"v{oldest} to v{newest}" if len(patches) > 1 else f"v{newest}"
    parts = [f'<article class="pn"><h2 class="pn-date">{day:%B} {day.day}, {day:%Y}</h2>'
             f'<p class="pn-v">{html.escape(versions)}</p>']
    for name, groups in _merge(patches).items():
        parts.append(f'<section><h3 class="pn-section">{html.escape(name)}</h3>')
        for sub, items in groups.items():
            if sub:
                parts.append(f'<h4 class="pn-sub">{html.escape(sub)}</h4>')
            parts.append(_items(items))
        parts.append("</section>")
    parts.append("</article>")
    return "".join(parts)


def open_patch_notes():
    st.session_state.docs_view = "patch_notes"


def close_patch_notes():
    st.session_state.docs_view = "documents"


def _go(page):
    st.session_state.patch_page = page


def page():
    """Patch notes view inside Documents: a text back link, the notes for one page of dates in their own
    scroll panel, and the pager under it."""
    st.button("All documents", icon=":material/arrow_back:", key="patch_back", on_click=close_patch_notes, type="tertiary")
    book = pages()
    current = min(st.session_state.get("patch_page", 0), len(book) - 1)
    shown = book[current]
    first, last = (datetime.strptime(d, "%Y-%m-%d") for d in (shown[0][0], shown[-1][0]))
    pushes = sum(len(p) for _, p in shown)
    st.html(f'<p class="pn-count">{last:%d %b} to {first:%d %b %Y} · {len(shown)} dates, {pushes} pushes · '
            f'page {current + 1} of {len(book)}</p>')
    # Keyed by page, so a new page starts at the top of the panel.
    with st.container(key=f"patch_scroll_{current}"):
        st.html("".join(day_html(date, patches) for date, patches in shown))
    with st.container(key="patch_pager", horizontal=True):
        st.button("Newer", icon=":material/chevron_left:", key="patch_newer", type="tertiary",
                  disabled=current == 0, on_click=_go, args=(current - 1,))
        for n in range(len(book)):
            st.button(str(n + 1), key=f"patch_pg_{n}", type="tertiary", disabled=n == current, on_click=_go, args=(n,))
        st.button("Older", icon=":material/chevron_right:", icon_position="right", key="patch_older", type="tertiary",
                  disabled=current == len(book) - 1, on_click=_go, args=(current + 1,))
