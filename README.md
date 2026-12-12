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
| [Fleet planning](voyage/plan.py) | Searches feasible assignments, prioritising coverage of committed cargoes and then total contribution. Reuses charter options for repeated sets of uncovered cargoes. |
| [Assistant](voyage/tools.py) | Validates tool inputs before running Python calculations. The model explains results and the dashboard plots the underlying numbers directly. |
| [Interface](app.py) | Streamlit, Plotly and an [interactive route map](voyage/route_map.html). The calculator works without an API key. |

The case uses fixed prices and assumptions. See [metric coverage](docs/metric_coverage.md), [market rates](docs/market_rates.md), [data sources](docs/data_sources.md) and [asset credits](docs/asset_credits.md).

## Run locally

From the repository root on macOS or Linux, run the following commands.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

### Windows PowerShell

Requires Python 3.11+ (developed with 3.12).

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Copy `.streamlit/secrets.example.toml` to `.streamlit/secrets.toml` only if missing. Add your key locally. Do not overwrite a saved key or commit it. `OPENROUTER_API_KEY` and `OPENROUTER_MODEL` environment variables can override the file.

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1
```

Open http://localhost:8501 or use **Terminal > Run Task > Start Streamlit chatbot**. The Voyage calculator needs no API calls. Example chat: **Compare the managed vessels for CC-02 at 164,000 tonnes.**

## Verify

On macOS or Linux, run `python -m unittest discover -s tests -v` in the activated environment. On Windows, use the commands below.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe check_openrouter.py
.\.venv\Scripts\python.exe check_openrouter.py --chat
```

Tests mock model replies and do not use API quota. The connection check authenticates; `--chat` sends one real free-model request. Chat checks relevance first. An off-topic question uses one request and returns a fixed freight-support greeting; a conceptual answer uses up to two requests, and a tool-based answer uses up to three. Free providers can be rate limited or unavailable; failed requests may consume quota too.

## Scope

The catalog contains 15 vessels and 11 cargoes. Calculations currently cover four managed vessels and three committed cargoes. Python checks quantity, laycan, draft and deadweight, and returns TCE before hire and contribution after hire. Source files are preserved in `data/raw/`; the app can read the same tables from a SQL database instead (see `docs/data_sources.md`). The single supplied validation row is regression tested; MF-02's comparison is derived, not a second official reference.

The Overview plan allocates owned and chartered vessels across committed and market cargoes, using the stated market rate assumptions. This version compares specified alternatives without automatically calculating switch thresholds. For the calculation rules, see the [case assumptions](docs/assumptions.md). No live prices replace frozen data.

## Secrets and deployment

The local secrets file, virtual environment and logs are ignored by Git. Only the blank example is committed. API calls run server-side. Chat and requested tool results are sent to OpenRouter/model providers.

Future Streamlit Community Cloud deployment can use this repository, branch `main`, entry point `app.py`, and Cloud Secrets. The app is currently local, not publicly deployed.
