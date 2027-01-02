# QuantLab — public research snapshot

A local, educational A-share quantitative research and virtual-paper replay project. AKShare and public issuer announcements provide data; Qlib/LightGBM provide historical feature/model research; BaoStock supports historical execution audits; Backtesting.py and VeighNa PaperAccount support earlier demonstrations. No broker/account integration or real trading is provided in this export. Historical results can be found in [aggregate report](docs/historical_summary.html) and [JSON](docs/historical_aggregates.json).

## Current research status (2027-01-02)

| Stage | Purpose | Evidence |
| --- | --- | --- |
| 2008–2026 | Historical data, factor development and chronological execution replay | [Aggregate results](docs/historical_summary.html) · [Machine-readable aggregates](docs/historical_aggregates.json) |
| V5 | Execution robustness, volatility controls and optional Rust parity | [Volatility research](research_v5/volatility/) · [Rust validation](research_v5/rust_validation/) |
| V6 | Continuous historical portfolios, without annual capital resets | [Replay and audit](research_v6/execution/) |
| V7 | Predeclared risk and ensemble comparisons | [Criteria](research_v7/robustness/v7_fixed_admission_criteria.json) · [Comparison](research_v7/robustness/v7_comparison.json) |
| AData shadow | Independent source-quality diagnostic (read-only references; no account or strategy writes) | [Module and test findings](adata_shadow/README.md) — 14 offline tests passed; non-trading-day network observations require market-hours validation |
| 2027 | Independent prospective paper-only test prepared outside this repository | No prospective results yet; not reproducible from this public snapshot |

The private forward evaluation separates daily and intraday simulated accounts, keeps the initial model and strategy rules frozen, and records new candidate research separately. Automated data collection, public-announcement observation, training, read-only monitoring and validated backup are operational responsibilities; none imply live investment execution. Private service configuration, addresses, credentials, state, live data and trained model artifacts are deliberately excluded. No private dashboard is linked here.

The V7 comparisons are diagnostic. They include both positive and negative years, drawdowns, fees, rolling-window results, a price-index reference and additional-cost stress tests. Passing a historical gate is not proof of a stable edge. The historical 2008–2026 interval was studied, so a later experiment against it is not genuinely new out-of-sample evidence.

## Layout

- Root `.py` files: historical ETF demonstrations, market-data processing, visualizations and local paper-only simulation.
- `history_2008/`: original point-in-time data/feature/replay research, V2 execution audit, V3 risk and turnover, V4 yearly train/replay.
- `research_v5/`: frozen historical scores, ATR sizing/close-trigger experiments, Rust conformance and synthetic boundaries.
- `research_v6/`: continuous 2008–2026 historical simulations, fixed factor signals, rolling ML, independent accounting/source audit.
- `research_v7/`: four fixed risk/ensemble/market-regime variants (ATR sizing, ATR brackets, dual-index gate, equal-weight factor ensemble). All completed the 2008–2026 chronological replay and passed independent accounting audits, with separate ATR risk audits for the two ATR variants. This is a historical diagnostic, not validated profitability.
- `adata_shadow/`: optional isolated AData 2.9.8 market/financial data quality checks, bounded sample collection, offline synthetic regression tests and limitations. No production integration.
- `talyx_reference/`: project-specific optional adapters only. Talyx source, binaries and datasets are **not** included. Install separately from its official repository, follow its license, and configure `TALYX_TERMINAL_ROOT` to the installed package root before running the reference experiments.

## Quick start

To inspect the public documentation, download [the summary HTML](docs/historical_summary.html) and open it in a browser, or inspect the matching [JSON aggregates](docs/historical_aggregates.json). Neither requires a data collector or a server.

For source-level research, from the QuantLab directory create an isolated environment for one dependency group:

```sh
python -m venv .venv-research
# Activate the environment with the command for your operating system.
# Inspect requirements-research.txt and verify Python/package compatibility first.
python -m pip install -r requirements-research.txt
```

Do not run the paper-account or collector entry points without reviewing prerequisites and data-provider terms. The demo and paper dependency sets are separate. For the optional AData diagnostic, read its [independent quick start and test findings](adata_shadow/README.md); use its separate pinned environment.

## Requirements and bring-your-own-data

This is a curated source/research snapshot, not a turnkey application. No downloaded data, model weights, signals, market caches, historical trade ledgers, detailed account state, credentials, logs or ongoing 2027 paper-account files are included. Create your own isolated virtual environments. See `requirements-research.txt`, `requirements-demo.txt`, `requirements-paper.txt` for observed package versions (not a complete tested cross-platform lockfile). Do not install incompatible groups into one environment. Use Python 3.12 for research; the optional native engine requires its own compatible installation. Code is mostly portable relative to repository location; a few historical demo/legacy assumptions may need adapting. Optional report font: `QUANTLAB_FONT`.

Bring lawfully sourced data yourself, subject to provider terms and rate limits. The scripts expect (relative to repository root):

1. `market/historical_qlib/` with Qlib A-share daily feature data, `calendars/day.txt` and `instruments/all.txt` (include historical delisted instruments, not only current constituents). Daily raw price/reference/volume must be verified independently. The calendar in the original research ended 2026-12-30 and replay explicitly included 2026-12-31.
2. `history_2008/public_events.sqlite` with timestamped `financial`, `announcements`, `event_tags`, `coverage` tables. `optimization_next/collect_public.py` and `history_2008/collect.py` contain public-source acquisition logic but endpoint availability and full coverage are not guaranteed. Do not download/redistribute disallowed data or bypass service limits. `history_2008/collect_indices.py` reconstructs public index reference data; `collect_macro.py` generates reference snapshots, not point-in-time signal inputs.
3. Run `history_2008/overnight_train.py`, `prepare_retrain_v4.py`, `retrain_v4.py` with verified inputs and isolated writable output. Historical execution verification fetches/cache raw BaoStock bars and issuer dividend data; source correction files are included for transparent public-data integrity. V4 output files (including `training_features.parquet`, archived model and signal files) are regenerated, not provided. Historical model versions and exact external input archives are not recoverable from this export alone; rerun results can differ.
4. V5 snapshot, volatility and optional Rust scripts consume generated V4 data, snapshots and archived historical trade records. V6 signal builders consume the V4 feature archive, and its continuous replay expects local verified bars/cache and a frozen prior-session signal file. V7 similarly consumes generated V6 research files. Review each script and `--help` before execution; some historical orchestration assumes specific paths/artifacts, dates and prerequisites. Do not run collectors or paper scripts without reviewing their behavior.

## Research limits

All figures are virtual/historical simulations, not investment advice. Stocks are algorithmically selected; no manually chosen recommendations. Known limitations include dated disclosures and revisions, historical coverage gaps, approximated costs and queueing, uncertain future liquidity, lot size/T+1/limit restrictions, corporate-action timing, and overfitting risk. Avoid treating studied 2008–2026 results as fresh out-of-sample evidence. Native Rust replay validates archived execution sequence only, not new stock-selection alpha. No 2027 forward model or live/simulated account state is included, and no strategy may be inferred as validated for real trading.

This export is strictly allowlisted and excludes third-party packages and raw data. The supplied source has been syntax-checked but the sanitized export has not been executed end to end. Do not blindly stage files beyond the allowlist. No license is assigned by this export; third-party packages retain their respective licenses.
