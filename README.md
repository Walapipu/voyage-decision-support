# KingFish · Capesize freight planner

**Which vessel should carry each cargo, and when would a change in fuel prices reverse that decision?** KingFish answers both questions for a Cargill freight planning case. Planners can ask **Shippy** to change a charter rule in plain English and see the entire fleet reoptimised against loading windows, vessel capacity and port limits.

**Python · Streamlit · Plotly · Three.js · SQLAlchemy · OpenRouter**

[See Shippy in action](#ask-shippy) · [Explore the optimiser](voyage/plan.py) · [Check the benchmarks](tests/test_round2.py) · [Run locally](#run-locally) · [Review the architecture](docs/architecture.md)

![KingFish Overview showing the recommended fleet assignments, voyage routes, timeline and remaining time before loading windows close](docs/screenshots/overview.png)

*The base plan covers all 3 committed cargoes across 9 voyages, with $5,654,557 in modelled contribution after vessel hire. The tightest loading window has just 0.4 days to spare. These results use fixed case assumptions and prices.*

## When does the best vessel change?

For cargo **MC-02**, the answer depends on the price of fuel. Both vessels remain feasible, but their operating costs respond differently.

| Fuel price | MF-01 contribution | MV-06 contribution | Better choice |
| :--- | ---: | ---: | :--- |
| Base price | $1,045,414 | $1,035,916 | **MF-01** by $9.5k |
| 10% higher | $912,965 | $936,576 | **MV-06** by $23.6k |

The [switch-point calculation](voyage/decision.py) puts the crossover at approximately **2.9% above the base fuel price**. This comparison uses each vessel’s largest permitted load. The fleet optimiser then considers the other cargoes competing for those ships. Figures are rounded independently.

## From a single voyage to a fleet plan

### 1. Screen the vessels

Choose a cargo and load in **Voyages**. KingFish checks the contract quantity, loading window (laycan), deadweight and port draft for each vessel. Compare daily earnings before hire, known as time charter equivalent (TCE), with total contribution after hire. The 3D globe traces the route from the vessel’s starting position through loading and discharge.

![Voyages comparing ships for CC-02 at 164,000 tonnes alongside the 3D route globe and feasibility checks](docs/screenshots/voyages.png)

### 2. Allocate the fleet

The [Python optimiser](voyage/plan.py) uses exact dynamic programming to assign **15 vessels across 11 candidate cargoes**. It maximises the number of committed cargoes covered first, then maximises contribution. A bitmask tracks which cargoes are already assigned, so the solver can keep the best partial plan for each set of cargoes.

The plan editor and **Ask Shippy** share the same session. Pin a pairing, swap ships or restrict chartered vessels to committed cargoes from either interface. KingFish checks each change and reoptimises the remaining assignments.

### 3. Stress-test the recommendation

**Overview → Scenarios** reruns the fleet plan across 19 stress tests. Apply fuel or port cost changes to one vessel or the entire fleet. A delay before arrival can close a loading window, while a delay at discharge can require extra fuel that changes the ship’s draft. The [scenario engine](voyage/scenarios.py) rechecks feasibility and reports changes to earnings, assignments and cargo coverage.

![Scenarios showing fleet contribution, changes from the base plan and cargo reassignments for fuel and delay cases](docs/screenshots/scenarios.png)

Use **Analytics** to investigate rankings, **Dataset** to inspect vessel, cargo and port inputs, and **Reports** to export a comparison. The model uses [fixed market rates](docs/market_rates.md) and [documented assumptions](docs/assumptions.md). Each ship can take one voyage per plan, so the objective does not account for earnings from subsequent voyages.

## Ask Shippy

**Shippy reoptimises the entire fleet from a natural-language instruction.** It translates a planner’s request into constraints, checks them against existing rules and passes them to the [dynamic programming optimiser](voyage/plan.py). The updated plan appears in Overview with the change in earnings and cargo coverage.

### Change a fleet-wide policy

> Restrict all charters to committed cargo only

In the Cargill case, this one instruction changed assignments for **7 vessels**. Five switched cargoes and two became idle. All three committed cargoes remained covered.

| Fleet metric | Original plan | Restricted charters |
| :--- | ---: | ---: |
| Assigned voyages | 9 | 7 |
| Committed cargoes covered | 3 of 3 | 3 of 3 |
| Contribution after hire | $5,654,557 | $4,697,193 |

The restriction reduced modelled contribution by **$957,364**. Type `reset plan edits` to restore the original assignments under the default pricing assumptions. The [session tests](tests/test_plan_session.py) check that the change appears in both chat and Overview and that reset restores the original result.

### Replace one vessel and replan the rest

> Which vessel can replace the current ship on MC-05 with at least 3 days of laycan slack?

In the base plan, MF-03 has just **0.4 days** before the loading window closes. Shippy finds six replacements that meet the requested buffer. For each candidate, it reassigns the remaining ships, checks that existing commitments stay covered and ranks the options by their effect on total fleet contribution.

[![Ask Shippy ranks six replacement vessels by fleet impact, lists affected assignments and offers buttons to apply a replacement](docs/screenshots/shippy.png)](docs/screenshots/shippy.png)

Selecting **Use MF-01** moves MF-03 to CC-01 and MF-04 to MC-02. Overview updates immediately.

| Decision metric | Original plan | After selecting MF-01 |
| :--- | ---: | ---: |
| Loading buffer for MC-05 | 0.4 days | 11.5 days |
| Committed cargoes covered | 3 of 3 | 3 of 3 |
| Fleet contribution after hire | $5,654,557 | $5,504,301 |

The extra buffer on MC-05 costs **$150,256** in modelled fleet contribution. The three-day requirement applies to this cargo only. The tightest buffer elsewhere in the revised fleet is 1.6 days.

### What Shippy can do

- **Explain a decision.** The [assistant context](voyage/plan_insight.py) includes the selected voyage, current assignments, changes from the recommended plan, active scenario conditions and alerts about close alternatives. Suggested questions change with the plan.
- **Edit the plan in plain language.** Try `restrict all charters to committed cargo only` or `keep MF-02 idle`. Shippy distinguishes questions from edit requests. If an edit in a batch fails validation, the [session keeps the previous plan](tests/test_plan_session.py). Use `reset plan edits` to clear the changes.
- **Compare and navigate.** Type `/compare CC-02 164,000 t` to rank managed vessels at the same load, or `/analytics CC-03 Apr 2026` to open Analytics with the inputs filled in.
- **Answer follow-ups.** The LLM can consult the [operator guide](docs/shippy_guide.md), request voyage calculations and explain cost differences. If commentary fails after a calculation, the [computed results remain available](tests/test_chat.py).

The replacement example, recognised edit commands and slash shortcuts run locally without an API key. Open-ended conversation uses OpenRouter. Plan changes affect the current session only.

[Replacement tests](tests/test_replacements.py) · [Command parser](voyage/plan_requests.py) · [Chat orchestration](voyage/chat.py) · [Calculation tools](voyage/tools.py)

## Reproduce the case results

Run the app and open **Voyages**. Select **CC-02**, enter **164000** tonnes and keep the default pricing. **MF-02** ranks first. The [Round 2 tests](tests/test_round2.py) check the engine against the following Cargill reference values before the interface rounds them for display.

| Metric | Reference | KingFish display |
| :--- | ---: | ---: |
| Empty / loaded distance | 2,525 / 3,525 nm | 2,525 / 3,525 nm |
| Voyage duration | 29.1246 days | 29.12 days |
| Fuel cost | $453,201.46 | $453,201 |
| TCE before hire | $21,612.05/day | $21,612/day |
| Contribution after hire | $186,748.50 | $186,749 |

Two further checks show how the engine handles different outcomes.

- **Alternative vessel** — MF-01 ranks second for the same load and matches the [original validation example](data/raw/data/validation_example.csv).
- **Infeasible cargo** — Select MC-06 at 154,800 tonnes. All 15 vessels fail the discharge draft constraint at Mangalore.

## Run locally

Use **Python 3.12 or later**. The planner, calculator and visualisations run without an API key.

```bash
git clone https://github.com/Walapipu/voyage-decision-support.git
cd voyage-decision-support
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run app.py --server.address 127.0.0.1
```

Open [localhost:8501](http://localhost:8501).

<details>
<summary>Windows PowerShell</summary>

From the cloned repository root, run these commands using an installed Python 3.12 interpreter or adjust the version accordingly.

```powershell
py -3.12 -m venv .venv
.\\.venv\\Scripts\\Activate.ps1
python -m pip install -r requirements.txt
python -m streamlit run app.py --server.address 127.0.0.1
```

</details>

<details>
<summary>Optional AI assistant and privacy</summary>

Copy `.streamlit/secrets.example.toml` to `.streamlit/secrets.toml` only if the local file does not exist. Add your OpenRouter key locally. The environment variables `OPENROUTER_API_KEY` and `OPENROUTER_MODEL` override file settings. Never commit keys. For Streamlit Community Cloud, use `app.py` and Cloud Secrets.

For model-backed requests, chat messages, relevant plan context and requested tool results go to OpenRouter and model providers. A tool-based answer can use up to three model requests. Providers may rate-limit requests and failed calls can consume quota. Use `python check_openrouter.py` to check authentication. Adding `--chat` sends a real model request.

</details>

## Tests and technical references

The merged version passed **260 Python tests and 2 JavaScript tests**. The Python suite mocks model replies. The [globe tests](tests/globe-geography.test.cjs) require Node.js.

```bash
python -m unittest discover -s tests -v
node --test tests/globe-geography.test.cjs
```

[Voyage engine](voyage/engine.py) · [Allocation tests](tests/test_allocation.py) · [Scenario tests](tests/test_scenarios.py) · [CSV and SQL data sources](docs/data_sources.md) · [Metric coverage](docs/metric_coverage.md) · [Asset credits](docs/asset_credits.md)
