# Ask Shippy guide

## Impose rules

In Overview, open a plan row's actions menu or right-click it, then choose **Impose**. The vessel name and **All charters** are separate scopes.

| Vessel rule | What the planner can do with that vessel |
| --- | --- |
| Any cargo | Consider committed cargoes (CC) and market cargoes (MC), subject to the charter policy and any assignment pin. This clears the vessel's individual restriction. |
| Committed only | Consider CC cargoes or leave the vessel idle. The planner chooses which commitment to carry. |
| Market only | Consider MC cargoes or leave the vessel idle. |
| Idle | Exclude the vessel from all cargo assignments until its rule changes. Other vessels can take its former cargo. |

**All charters** applies to every chartered-in market vessel (MV). Its two choices are **Any cargo** and **Committed only**. Managed vessels (MF) keep their own rules. The default allows either fleet to carry either cargo type. Restricting charters is an optional desk decision.

Both scopes must permit the pairing. For example, an MV set to **Market only** while **All charters** is **Committed only** has no eligible cargo and stays idle. Setting that MV to **Any cargo** makes committed cargoes eligible again. Existing pins and voyage feasibility checks still apply. If a new rule conflicts with a pin, the edit fails and the current plan stays in place.

## Assignment pins, swaps and reset

**Replace** or `assign MF-02 to CC-01` requests one specific vessel–cargo pairing. A successful edit pins it and reoptimises the remaining fleet. Each vessel can take at most one cargo, and each cargo can be allocated once. The pairing must be feasible at an allowed lift and comply with both rule scopes.

**Swap** exchanges two vessels' current assignments and pins both outcomes. If one was idle, the other becomes pinned idle. At least one vessel must have an assignment, and both new outcomes must pass validation.

| What you want to release | Example to send Shippy | Effect |
| --- | --- | --- |
| One assignment lock, including a pin to idle | `unpin MF-02` | The optimiser can reassign the vessel under its existing rules. |
| One vessel's cargo restriction or Idle rule | `allow MF-02 to carry any cargo` | Its pin and the charter policy still apply. |
| The fleet-wide charter restriction | `allow charters to carry any cargo` | MV vessels keep their own rules and pins. |
| All plan edits | `reset plan edits` | Clears all pins and vessel rules and restores the unrestricted charter policy for this session. |

Examples of explicit edits include `impose committed cargo only on MF-02`, `keep MF-02 idle`, `restrict all charters to committed cargo only`, and `swap MF-01 and MF-02`. Resolve a conflicting pin before applying the rule. Overview and Shippy edit the same session plan.

## Fleet coverage, alternatives and unassigned cargo

Overview first maximises the number of committed cargoes covered, then total voyage contribution after hire among plans with that coverage. An extra commitment can take priority even if it loses money. Idle contributes zero. The plan sums one voyage per assigned vessel over its own duration. A vessel's top-ranked voyage for one cargo may displace a more valuable assignment elsewhere.

To preview a change, open **Overview → Alternatives**. **Charter policy** compares both policies using the displayed plan's pins and vessel rules. Read commitments covered first, then total contribution and the change against the displayed plan. Selecting a plan row shows other uses for that vessel and other carriers for its cargo. Viewing alternatives leaves the current plan in place.

**Unassigned** distinguishes an uncovered commitment from an omitted market opportunity. A physically feasible cargo can still be excluded by a rule, a pin, lost commitment coverage or lower fleet contribution. Expand the cargo to see displacements, ties or failed checks at the contract minimum. For an uncovered commitment, a later laycan close is shown as a possible recovery only if lateness alone blocks a candidate and the extension improves coverage.

## Analytics filters, lift and rankings

The top selectors focus a vessel, cargo, lift and price month. In Analytics, the local Vessels and Cargoes controls select the comparison set. Fleet Analytics compares managed vessels. Voyages can show managed and chartered-in candidates. Shippy's single-cargo comparison includes managed vessels by default and can include market vessels when requested. Standalone rankings screen the voyage itself. Overview also enforces fleet rules, pins and competing assignments.

**Contract minimum**, **Contract quantity** and **Contract maximum** apply the same contract amount for a given cargo to each vessel. **Selected lift** uses the entered tonnes. **Best feasible lift** lets each vessel use its own permitted lift for the ranking objective. The ranking search tries a 1,000 t grid from minimum, contract endpoints, nominal quantity and any freight threshold. It also tests a vessel-specific load limit, using 100 t resolution when the maximum fails draft or deadweight.

Contribution measures total USD after hire. TCE measures USD per voyage day before hire. Stressed contribution tests a downside scenario and requires both base and stress eligibility. **Feasible only** starts on. If the chart is empty at contract maximum, clear that filter and inspect the failed checks in **All pairings**, then compare the same vessels at **Best feasible lift**. A blank cell gives no earnings value. The bunker-month sensitivity chart holds each displayed lift fixed while varying the price month.

## Laycan slack, display units and pricing month

Slack is the time from arrival at the loading port to laycan close. Arrival exactly at close passes timing. Negative slack means the vessel arrives late. The three-day buffer is a planning indicator. A positive two-day buffer can pass timing while the KPI is red. Red means below three days, yellow means exactly three, and green means above.

Settings can display slack in days or hours. Both use the underlying unrounded duration. For example, 10.4 hours displays as 0.4 days at one decimal place. Switching units changes the display only.

**Use laycan month** prices bunkers using the cargo's laycan opening month. Choosing a curve month changes the bunker price scenario. The vessel's availability, cargo dates and physical fuel purchases come from the voyage inputs. The pricing location is the loading port's regional proxy. A missing curve month has no price data for that scenario.

## Fuel diagnostics, draft and market assumptions

The opening-fuel diagnostic follows the vessel's starting fuel with no purchases. A shortfall there can coexist with a feasible voyage. Under the default operating policy, the vessel can buy fuel by grade before ballast departure and on arrival at the loading port. The operating ledger checks reserves through discharge. Read the failed checks to see whether fuel actually excludes the pairing.

Fuel carried when leaving the loading port counts toward both deadweight and sailing draft. The default draft screen requires 0.30 m headroom under the vessel's summer draft and both port limits. A ship can pass deadweight and still fail draft. The stress scenario separately tests higher bunker prices, higher port costs and extra idle time at loading. That extra time serves a different purpose from the laycan planning buffer.

Managed-vessel hire and committed-cargo freight use the supplied terms. Chartered-vessel hire and market-cargo freight use modelled rates anchored to the FFA references. In Overview, Next availability shows when a managed ship is free at its discharge port, or its original availability and location if idle. Market vessels used by the plan are shown separately for redelivery.

## Voyages map and route legend

The globe opens over the first loading port in the search list. The first click on a loading port previews it. Click the beacon again or choose **View cargoes** to open results. The left and right chevrons visit nearby ports to the west and east. Escape or Back restores the previous view.

The small orange rectangles moving offshore are illustrative vessels. They show simulated movement and carry no vessel IDs, cargo assignments or live positions. The orange cylinder marks the selected port.

Panning and zooming preserve each ship's track. Zoom in to see more local tracks and small-country labels. Country names stay at geographic anchors, so a close-up of a coast can leave its country's name offscreen. Island groups share one label.

In results, ballast connects the focused vessel's current port to the loading port. Laden connects loading to discharge. Other feasible routes show alternative vessel origins. The selected cylinder is orange. Other route cylinders share their route colors, including pink for the laden destination. Unselected ports serving multiple roles show color bands. Nearby route ports can attract the map. The crosshair returns to the last selected port at the current zoom, initially the cargo's loading port for a direct cargo selection. The lines illustrate the legs. Use the voyage calculation for distances and transit times.

## Chat shortcuts

On a Voyages result, the right-hand rail jumps to Find a Voyage, Specifications and feasibility, or Voyage details. Voyage details starts with the selected vessel’s diagnostics. A conversation with four or more questions also has a question rail when the history overflows. Hover, use the keyboard, or tap the list button to see the labels. Selecting a question scrolls back to that turn.

`/help` lists the shortcuts. `/voyages MC-01` and `/analytics CC-03 Apr 2026` open those pages with the named inputs. `/compare CC-02` compares managed vessels on the named cargo at contract quantity. Add an explicit lift, for example `/compare CC-02 164,000 t`, to test the same tonnes across ships. `/compare MF-01` compares one vessel across committed cargoes. These shortcuts run locally. For an optimised lift or a stressed ranking, ask Shippy for that objective in words.
