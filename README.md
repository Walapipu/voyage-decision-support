# Voyage Decision Support

Streamlit chat and calculator for the frozen Capesize case. OpenRouter interprets a question, Python tools calculate the voyage, and a second model call explains it. The model writes an analyst briefing; an interactive Plotly dashboard in the same reply reads Python results directly.

KingFish Home starts with voyage KPIs and the interactive TCE map, followed by vessel search and the assistant. Select a vessel, committed cargo and lift to model a voyage. Pricing defaults to the cargo's laycan opening month. The moon button switches themes, and the sidebar collapses to an icon rail. See [asset credits](docs/asset_credits.md) for map and icon sources.

Ask the assistant to compare a cargo and lift for earnings, cost drivers and voyage-duration charts. The assistant starts with a centred greeting and empty voyage selections; New chat clears them. Profit margins use a red-to-green scale around break-even.

See [metric coverage](docs/metric_coverage.md) for the reference-to-project audit. Unsupported live operational KPIs are marked unavailable. TCE, contribution, cost drivers and commercial constraints are added explicitly. Analytics ranks vessels by contribution, TCE or stressed contribution, with an optional search over permitted lifts.

See [the architecture and Mermaid diagram](docs/architecture.md) for the four layers, assumptions and current boundaries.

## Run locally in VS Code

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

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe check_openrouter.py
.\.venv\Scripts\python.exe check_openrouter.py --chat
```

Tests mock model replies and do not use API quota. The connection check authenticates; `--chat` sends one real free-model request. Chat checks relevance first. An off-topic question uses one request and returns a fixed freight-support greeting; a conceptual answer uses up to two requests, and a tool-based answer uses up to three. Free providers can be rate limited or unavailable; failed requests may consume quota too.

## Scope

The catalog and voyage calculator cover 15 vessels and 11 cargoes. Python checks quantity, laycan, draft and deadweight, and returns TCE before hire and contribution after hire. Source files are preserved in `data/raw/`. The app can read the same tables from a SQL database. The single supplied validation row is regression tested. See [data sources](docs/data_sources.md).

The Overview plan allows owned and chartered vessels to carry either cargo type by default. The planner covers as many commitments as possible, then maximises total contribution after hire using the stated market rates. Use the plan editor or Shippy to restrict charters, set vessel rules, pin assignments or swap voyages. Right-click a Plan row or use its actions button. In Ask Shippy, try `impose committed cargo only on MF-02` for one vessel or `restrict all charters to committed cargo only` for the whole charter fleet. The plan, alternatives and unassigned cargo explanations update with session edits. See the [modelling assumptions](docs/assumptions.md).

## Secrets and deployment

The local secrets file, virtual environment and logs are ignored by Git. Only the blank example is committed. API calls run server-side. Chat and requested tool results are sent to OpenRouter/model providers.

Future Streamlit Community Cloud deployment can use this repository, branch `main`, entry point `app.py`, and Cloud Secrets. The app is currently local, not publicly deployed.
