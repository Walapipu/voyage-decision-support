# KingFish | Capesize freight planning

**Which vessel should carry each cargo, and what does the next-best choice cost?** KingFish compares voyage earnings, checks operational constraints and assigns vessels to cargoes using a fixed dataset from a Cargill case project.

[Calculation engine](voyage/engine.py) · [Fleet allocation](voyage/plan.py) · [Validation tests](tests/test_engine.py) · [Architecture](docs/architecture.md)

## Try a decision

> Compare the managed vessels for CC-02 at 164,000 tonnes.

1. **Check feasibility.** The engine checks cargo quantity, loading dates, vessel draft and deadweight.
2. **Compare earnings.** Time charter equivalent (TCE) measures daily earnings before hire. Contribution shows how much remains after hire. A vessel can lead on one measure and trail on the other.
3. **Check the fleet impact.** Force a vessel–cargo pairing or exclude it, then compare the revised assignments and total contribution with the original plan.

## How it works

| Component | Implementation |
| --- | --- |
| [Voyage calculations](voyage/engine.py) | Python decimal arithmetic for voyage time, fuel, revenue and costs. A [regression test](tests/test_engine.py) checks the supplied reference at its published precision. |
| [Fleet planning](voyage/plan.py) | Uses bitmask dynamic programming to maximise committed cargo coverage first and total contribution second. Recalculates assignments under [fuel, cost and delay scenarios](voyage/scenarios.py). |
| [Assistant](voyage/tools.py) | Validates tool inputs before running Python calculations. The model explains results and the dashboard plots the underlying numbers directly. |
| [Interface](app.py) | Streamlit, Plotly and an [interactive route map](voyage/route_map.html) and a [3D globe](voyage/port_globe.js). The calculator works without an API key. |

The case uses fixed prices and assumptions. See [metric coverage](docs/metric_coverage.md), [market rates](docs/market_rates.md), [data sources](docs/data_sources.md) and [asset credits](docs/asset_credits.md).

## Run locally

Use Python 3.12 or later.

From the repository root on macOS or Linux, run the following commands.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

### Windows PowerShell

Requires Python 3.12 or later (also runs on 3.14). The pinned packages (numpy 2.5.4, pandas 3.1.0) have no Python 3.11 builds, so `pip install` fails on 3.11. On Windows, create the environment with the `py` launcher so the right version is used even if another Python is the default:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Copy `.streamlit/secrets.example.toml` to `.streamlit/secrets.toml` only if missing. Add your key locally. Do not overwrite a saved key or commit it. `OPENROUTER_API_KEY` and `OPENROUTER_MODEL` environment variables can override the file.

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1
```

Open http://localhost:8501 or use **Terminal > Run Task > Start Streamlit chatbot**. The Voyage calculator needs no API calls. Example chat: **Compare the managed vessels for CC-02 at 164,000 tonnes.**

## Reproduce Cargill's validation case

No API key is needed for this. Start the app, open **Voyages**, choose cargo **CC-02** and set the lift to **164000**. MF-02 ranks first and should match Cargill's Round 2 feasible case:

| Field | Cargill (Clarifications - Round 2) | KingFish |
|---|---|---|
| Ballast / laden distance | 2,525 / 3,525 nm | 2,525 / 3,525 nm |
| Voyage duration | 29.1246 days | 29.12 days |
| Bunker expense | USD 453,201.46 | $453,201 |
| TCE before hire | USD 21,612.05/day | $21,612/day |
| Contribution after hire | USD 186,748.50 | $186,749 |

MF-01 ranks second on the same screen and matches `data/raw/validation_example.csv` (CHECK-01; 33.5 days, TCE $16,681, contribution $141,762). For the rejection case, choose cargo **MC-06** at **154800**: Feasible (0) of 15, every vessel failing the port draft at Mangalore. The Overview shows the recommended plan ($5,654,557 over 9 voyages at laycan-month prices), and its Scenarios view runs Cargill's fuel and delay stress tests. **Export CSV** and **Inputs CSV** on the Voyages page download the ranked results and their inputs.

## Verify

On macOS or Linux, run `python -m unittest discover -s tests -v` in the activated environment. On Windows, use the commands below.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe check_openrouter.py
.\.venv\Scripts\python.exe check_openrouter.py --chat
```

Tests mock model replies and do not use API quota. The connection check authenticates; `--chat` sends one real free-model request. Chat checks relevance first. An off-topic question uses one request and returns a fixed freight-support greeting; a conceptual answer uses up to two requests, and a tool-based answer uses up to three. Free providers can be rate limited or unavailable; failed requests may consume quota too.

## Scope

The catalog and voyage calculator cover 15 vessels and 11 cargoes. Python checks quantity, laycan, draft and deadweight, and returns TCE before hire and contribution after hire. Source files are preserved in `data/raw/`. The app can read the same tables from a SQL database. The single supplied validation row is regression tested. See [data sources](docs/data_sources.md).

The Overview plan allows owned and chartered vessels to carry either cargo type by default. The planner covers as many commitments as possible, then maximises total contribution after hire using the stated market rates. Use the plan editor or Shippy to restrict charters, set vessel rules, pin assignments or swap voyages. Right-click a Plan row or use its actions button. In Ask Shippy, try `impose committed cargo only on MF-02` for one vessel or `restrict all charters to committed cargo only` for the whole charter fleet. The plan, alternatives and unassigned cargo explanations update with session edits. See the [modelling assumptions](docs/assumptions.md). The case uses fixed prices, not live market feeds.

## Secrets and deployment

The local secrets file, virtual environment and logs are ignored by Git. Only the blank example is committed. API calls run server-side. Chat and requested tool results are sent to OpenRouter/model providers.

Future Streamlit Community Cloud deployment can use this repository, branch `main`, entry point `app.py`, and Cloud Secrets. The app is currently local, not publicly deployed.
