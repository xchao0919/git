# AData shadow data-quality checks (PAPER_ONLY)

A standalone, manually invoked diagnostic for A-share data-provider reliability. It does not trade, write any paper ledger, generate investment decisions, or replace the frozen research pipeline. The upstream SDK is [AData](https://github.com/1nchaos/adata) ([PyPI](https://pypi.org/project/adata/)); the SDK and data providers remain subject to their respective terms.

## Run locally
Use Python 3.12 in an independent virtual environment. From this directory, inspect the pinned versions and install only if compatible with your platform.

```sh
python -m venv .venv
# Activate the virtual environment for your operating system.
python -m pip install -r requirements.lock.txt
python -m pip check
python -B -m unittest -v test_shadow
```

The tests are offline and use synthetic fixtures. To run a small manual, network-enabled diagnostic against historical dates (subject to data-provider terms):

```sh
python -B shadow.py collect --controls-only --start 2026-12-29 --end 2026-12-31
```

Supply a local reference root with `--reference-root` if available. Remove `--controls-only` only when a verified local `market/universe.csv` exists; the selection is a deterministic stratified QA sample, never a stock recommendation. The optional reference archives are read-only and not included here. The collector writes only to its own `reports/` directory. The ignored reports can contain source data; do not commit them or redistribute data without permission.

## Local test findings (2027-01-02, market closed)

| Check | Outcome |
| --- | --- |
| Offline regression | 14/14 tests passed; dependency check passed |
| Sina/Tencent snapshots | Prices matched for 11 QA instruments across two tests; two STAR Market volume readings differed by about 100× |
| EastMoney historical daily bars | One earlier three-day sample matched locally archived raw OHLC fields; later 11 sample requests were empty and one separate HTTPS test disconnected. Cause unverified. Tests were on a non-trading day; these observations do not establish market-hours reliability |
| Financial schema | 123 rows returned per test, 120 passed date/identity checks; exact disclosure timestamps and revision vintage unverified |

Source overlaps mean that numerical agreement is **not** independent corroboration. Snapshots lack an exchange event timestamp; a date field or local receipt time does not establish freshness. No quote or financial row is eligible for simulation execution or historical training. Empty responses are unknown, not evidence of market inactivity; the revised collector stops daily requests after three consecutive failures. Volume inconsistencies are flagged rather than silently corrected. Historical or live-provider access may change: repeat bounded samples during market hours, validate timestamps, volume/amount units, coverage and corporate-action adjustments before reconsidering admission.

Only the isolated diagnostic and synthetic offline tests are published. Raw API responses, local reference archives, live accounts, trained models, cloud/host details, secrets and deployment artifacts are excluded. This is educational data-quality research, not a trading strategy or investment advice.
