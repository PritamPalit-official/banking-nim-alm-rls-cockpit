# Banking Treasury Liquidity, Net Interest Margin (NIM) & Rate-Shock Cockpit

[![Python 3.11](https://img.shields.io/badge/Python-3.11-blue.svg)](https://www.python.org/downloads/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Rate--Shock%20%26%20RLS-009688.svg)](api.py)
[![Docker](https://img.shields.io/badge/Docker-python%3A3.11--slim-2496ED.svg)](Dockerfile)
[![FDIC BankFind](https://img.shields.io/badge/FDIC%20BankFind-Live%20API%20Connector-0F2942.svg)](bankkit/fdic_api.py)
[![PSI Drift](https://img.shields.io/badge/ALCO%20PSI%20Drift-0.1438%20Watch-D97706.svg)](bankkit/monitoring.py)
[![ruff](https://img.shields.io/badge/Lint-ruff%200%20errors-46A349.svg)](pyproject.toml)
[![sqlfluff](https://img.shields.io/badge/SQL-sqlfluff%20DuckDB%20clean-1D4ED8.svg)](.sqlfluff)
[![Coverage](https://img.shields.io/badge/Coverage-94.93%25-brightgreen.svg)](tests/test_banking_alm.py)

A **Level 5 Production Asset-Liability Management (ALM)**, Net Interest Margin (NIM), Deposit-Beta rate-shock, ALCO Population Stability Index (PSI) drift monitoring, and Dynamic Row-Level Security (RLS) analytics platform modeled after FDIC Call Reports across **80 regional banks** and **16 quarters (`2022-Q1` to `2025-Q4`)**. Built with a **Python + DuckDB** Star Schema pipeline, **FDIC BankFind API** (`httpx` + Pydantic v2) connector, **FastAPI + Docker** microservice, **Power BI PL-300** artifacts (Power Query M, DAX Measures, Tabular Editor 2 Calculation Group, Dynamic `USERPRINCIPALNAME()` RLS), and an interactive **Streamlit** ALCO simulator.

> Architecture decisions and ALM/RLS trade-offs are documented in [`docs/ADR.md`](docs/ADR.md).

---

## Executive Snapshot (`2025-Q4`, Seed 42)

Measured directly from [`assets/readout_snapshot.json`](assets/readout_snapshot.json):

- **Coverage:** `80` FDIC institutions across `4` Regional Peer Groups (`20` banks per region), `16` quarters (`2022-Q1` to `2025-Q4`), `5` balance-sheet classes, `6,400` `FactCallReports` rows, and `1,280` `vw_bank_quarter_alm` DuckDB view rows.
- **Enterprise Earning Assets & Liabilities:** `$466,312.21M` Earning Assets vs `$419,323.17M` Interest-Bearing Liabilities (`0.5207` blended deposit beta).
- **Enterprise NII & NIM Trajectory Under Parallel Shocks:**
  - **Base (`0 Bps`):** `$13,868.51M` annualized NII | `297.41 bps` NIM
  - **`+100 Bps` Shock:** `$14,307.09M` NII | `306.81 bps` NIM (`+9.41 bps` delta)
  - **`+200 Bps` Shock:** `$14,745.69M` NII | `316.22 bps` NIM (`+18.81 bps` delta)
- **Divergence Across Funding Archetypes (`+200 Bps` Shock):**
  - **Retail-CASA Core (`28` banks, `71.87%` CASA share, `0.3907` deposit beta):** `365.31 bps` Base NIM expands to `424.76 bps` (`+59.45 bps`).
  - **Balanced Funding (`27` banks, `48.96%` CASA share, `0.5052` deposit beta):** `307.64 bps` Base NIM expands to `331.01 bps` (`+23.37 bps`).
  - **Wholesale-Heavy (`25` banks, `19.24%` CASA share, `0.6538` deposit beta):** `219.20 bps` Base NIM compresses to `193.27 bps` (`-25.93 bps`).
  - Under `+200 Bps`, **`25` banks compress** while **`55` banks expand**.
- **ALCO PSI Drift (`2025-Q4` vs `2024 Q1–Q4` Baseline):** `Max PSI = 0.1438` (**Watch**) driven by Fed Funds easing shifting banks from `30%-50%` (`-8.44pp`) into `50%-65%` (`+8.44pp`) CASA buckets; `Funding Archetype` (`0.0000`) and `Blended Deposit Beta` (`0.0439`) remain **Stable**.

---

## Star Schema Architecture (`1:*` Single-Direction)

![FDIC Call Report & ALM Rate-Shock Star Schema](docs/star_schema_diagram.png)

| Table | Role | Rows | Key / Relationship |
| :--- | :--- | :---: | :--- |
| `FactCallReports` | Fact (`Bank x Quarter x AssetClass`) | `6,400` | `CallReportLineID` PK; FKs to `DimBank`, `DimQuarter`, `DimAssetClass`, `DimSecurityMap` |
| `DimBank` | FDIC Institution Dimension | `80` | `BankID` (`1:*`), `FDICCertID`, `PeerGroup`, `CharterType`, `AssetTier`, `FundingArchetype` |
| `DimQuarter` | Calendar & Fed Funds Dimension | `16` | `QuarterID` (`1:*`), `QuarterLabel`, `QuarterIndex` (`1..16`), `FedFundsPct` |
| `DimAssetClass` | Balance-Sheet & Beta Dimension | `5` | `AssetClassID` (`1:*`), `BalanceSheetSide`, `FDICSchedule`, `RepricingBeta` (`0.25` to `0.80`) |
| `DimSecurityMap` | Dynamic RLS Bridge | `4` | `PeerGroup` (`1:*`), `TreasuryEmail`, `GroupCROEmail` (`cro@bank.in`) |

---

## Deposit Beta & Rate-Shock Results (`2025-Q4`)

### By Funding Archetype

| Funding Archetype | Banks | CASA Share (%) | Blended Deposit Beta | Base NIM (bps) | `+100 Bps` NIM (bps) | `+200 Bps` NIM (bps) | `+100` Delta (bps) | `+200` Delta (bps) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Retail-CASA Core** | 28 | 71.87% | 0.3907 | 365.31 | 395.04 | 424.76 | +29.72 | +59.45 |
| **Balanced Funding** | 27 | 48.96% | 0.5052 | 307.64 | 319.33 | 331.01 | +11.69 | +23.37 |
| **Wholesale-Heavy** | 25 | 19.24% | 0.6538 | 219.20 | 206.23 | 193.27 | -12.96 | -25.93 |

### By Regional Peer Group

| Peer Group | Banks | CASA Share (%) | Blended Deposit Beta | Base NIM (bps) | `+100 Bps` NIM (bps) | `+200 Bps` NIM (bps) | `+100` Delta (bps) | `+200` Delta (bps) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **West** | 20 | 52.89% | 0.4855 | 320.94 | 336.06 | 351.19 | +15.12 | +30.25 |
| **Midwest** | 20 | 50.69% | 0.4965 | 310.98 | 324.24 | 337.49 | +13.25 | +26.51 |
| **South** | 20 | 45.85% | 0.5207 | 287.05 | 296.48 | 305.91 | +9.43 | +18.86 |
| **Northeast** | 20 | 34.28% | 0.5786 | 274.33 | 274.11 | 273.88 | -0.23 | -0.45 |

---

## ALCO Balance-Sheet & Deposit-Beta PSI Drift Monitor (`2025-Q4` vs `2024` Baseline)

Measured by [`bankkit/monitoring.py`](bankkit/monitoring.py) (`PSI < 0.10` Stable | `0.10 <= PSI < 0.25` Watch | `PSI >= 0.25` Drift):

| Monitored ALM Driver | PSI (`2025-Q4` vs `2024`) | Status | Key Shift Driver |
| :--- | :---: | :---: | :--- |
| **Funding Archetype (Liability $ Share)** | `0.0000` | `Stable` | Negligible liability mix shift (`-0.10pp` Balanced, `+0.13pp` Wholesale-Heavy) |
| **CASA Share (%) Buckets** | `0.1438` | `Watch` | Rate easing shifted `8.44%` of banks from `30%-50%` into `50%-65%` CASA |
| **Blended Deposit Beta Buckets** | `0.0439` | `Stable` | Moderate shift from `0.50-0.60` (`-8.44pp`) into `<0.50` beta tiers |

![ALCO Balance-Sheet & Deposit-Beta PSI Drift Monitor](images/alco_psi_drift_monitor.png)

---

## Visual Analytics

### 1. Quarterly NIM Trajectory vs Fed Funds (`2022-Q1` to `2025-Q4`)
![Quarterly NIM Trajectory Across Regional Peer Groups](images/nim_trajectory_by_peer.png)

### 2. `+100 Bps` & `+200 Bps` Rate-Shock NIM Sensitivity
![Rate-Shock NIM Impact by Archetype and Peer Group](images/rate_shock_nim_impact.png)

### 3. Bank-Level Blended Deposit Beta vs `+200 Bps` NIM Delta
![Bank-Level Deposit Beta vs NIM Delta](images/deposit_beta_vs_nim_delta.png)

### 4. Balance Sheet Asset & Funding Mix Across RLS Regional Domains
![Balance Sheet Composition by Peer Group](images/balance_sheet_composition_rls.png)

---

## FastAPI Rate-Shock & RLS Service (`api.py`) + Docker

Start the REST microservice locally or inside a slim container (`python:3.11-slim`):

| Method & Endpoint | Purpose | Example |
| :--- | :--- | :--- |
| `GET /health` | Readiness probe & warehouse counts | `curl http://localhost:8000/health` |
| `GET /summary?quarter=2025-Q4&shock_bps=200` | Enterprise, Peer Group & Archetype NIM shock deltas | `curl "http://localhost:8000/summary?quarter=2025-Q4&shock_bps=200"` |
| `GET /rls/{manager_email}?shock_bps=100` | Enforces `USERPRINCIPALNAME()` isolation (`404` on unknown email) | `curl "http://localhost:8000/rls/west.treasury@bank.in?shock_bps=100"` |
| `POST /shock/simulate` | Custom CASA vs Wholesale deposit-beta & mix-shift what-if | `{"quarter":"2025-Q4","shock_bps":200,"casa_beta":0.45,"wholesale_beta":0.85,"casa_shift_pp":5.0}` |

```powershell
# Run FastAPI locally
.\.venv\Scripts\uvicorn.exe api:app --host 0.0.0.0 --port 8000

# Or build & run via Docker
docker build -t banking-nim-alm-api .
docker run -p 8000:8000 banking-nim-alm-api
```

---

## Live Open Public FDIC BankFind Connector (`bankkit/fdic_api.py`)

Fetches live institutional Call Report financials from `https://banks.data.fdic.gov/api/financials` with `httpx` exponential retry backoff, validates records with Pydantic v2, and maps them into `FactCallReports` & `DimBank`:

```powershell
# Fetch & map 40 live FDIC institutions (dry summary)
.\.venv\Scripts\python.exe -m bankkit.fdic_api --live --limit 40

# Persist mapped live FDIC CSV into data/raw/ for pipeline ingestion
.\.venv\Scripts\python.exe -m bankkit.fdic_api --live --limit 80 --save
```

---

## Dynamic Row-Level Security (`USERPRINCIPALNAME()`) Verification

Implemented in [`dax/alm_nim_rls.dax`](dax/alm_nim_rls.dax) under role `Treasury_Dynamic_RLS` on `DimSecurityMap` and mirrored in both `app.py` and `api.py`:

```dax
[TreasuryEmail] = USERPRINCIPALNAME() || [GroupCROEmail] = USERPRINCIPALNAME()
```

Verified isolation results (`assets/readout_snapshot.json`):

| `USERPRINCIPALNAME()` | Visible Banks | Visible Peer Groups |
| :--- | :---: | :--- |
| `west.treasury@bank.in` | 20 | `West` |
| `northeast.treasury@bank.in` | 20 | `Northeast` |
| `midwest.treasury@bank.in` | 20 | `Midwest` |
| `south.treasury@bank.in` | 20 | `South` |
| `cro@bank.in` | 80 | `Midwest`, `Northeast`, `South`, `West` |
| `unknown.user@bank.in` | 0 (`HTTP 404` in API) | None (Access Denied) |

---

## Repository Structure

```text
banking-nim-alm-rls-cockpit/
├── .github/workflows/ci.yml            # Scheduled (Mon 06:00 UTC) + push CI (ruff, sqlfluff, pipeline, pytest-cov)
├── assets/readout_snapshot.json        # Deterministic 2025-Q4 metrics, RLS & PSI drift snapshot
├── bankkit/
│   ├── config.py                       # FDIC schedules, asset/deposit betas, RLS principals
│   ├── generator.py                    # Raw CSV loader or deterministic 80-bank Call Report generator
│   ├── fdic_api.py                     # Public FDIC BankFind API connector (httpx + Pydantic v2 + retry backoff)
│   ├── alm_math.py                     # NII/NIM shock math, QoQ/YoY deltas, USERPRINCIPALNAME() filter
│   ├── monitoring.py                   # ALCO PSI drift monitor & chart generator
│   ├── warehouse.py                    # DuckDB warehouse & Power BI CSV exporter
│   ├── charts.py                       # Star Schema diagram & 4 ALCO charts
│   └── pipeline.py                     # End-to-end orchestrator
├── dax/
│   ├── alm_nim_rls.dax                 # Core NIM, Deposit Beta, Shock, QoQ/YoY & RLS DAX
│   └── calc_group_rate_shocks.csx      # Tabular Editor 2 Calculation Group ("ALM Rate Shock & Trend")
├── docs/
│   ├── ADR.md                          # Architecture Decision Records (Star Schema, Beta, FDIC API, PSI, FastAPI)
│   └── star_schema_diagram.png         # PL-300 1:* Star Schema architecture diagram
├── images/                             # 5 ALCO executive & PSI governance charts
├── powerbi/banking_nim_powerbi_spec.md # Power BI Desktop + Tabular Editor 2 build guide
├── powerquery/etl_fdic_call_reports.m  # Power Query (M) ETL & wide-to-long unpivot helper
├── sql/bank_alm_warehouse.sql          # DuckDB Star Schema DDL & analytical views (sqlfluff clean)
├── tests/test_banking_alm.py           # 10 pytest unit & integration tests (94.93% coverage)
├── api.py                              # FastAPI Rate-Shock & RLS microservice
├── app.py                              # Interactive Streamlit ALCO, RLS & PSI Drift cockpit
├── Dockerfile                          # Multi-stage python:3.11-slim container for uvicorn api:app
├── pyproject.toml                      # ruff & pytest/coverage (>=85%) configuration
├── .sqlfluff                           # sqlfluff DuckDB SQL lint rules
└── requirements.txt
```

---

## Quickstart & Verification

```powershell
# 1. Create Python 3.11 virtual environment & install dependencies
py -3.11 -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt

# 2. Run the end-to-end FDIC Call Report ALM pipeline (exports CSVs to data/export/, builds charts & snapshot)
.\.venv\Scripts\python.exe -m bankkit.pipeline

# 3. Lint Python & DuckDB SQL
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\sqlfluff.exe lint sql/bank_alm_warehouse.sql

# 4. Run the automated pytest verification suite with coverage (>= 85% enforced)
.\.venv\Scripts\pytest.exe -v --cov=bankkit --cov-report=term-missing

# 5. Launch the interactive Streamlit cockpit or FastAPI service
.\.venv\Scripts\streamlit.exe run app.py
.\.venv\Scripts\uvicorn.exe api:app --reload
```

### Automated Test Output

```text
10 passed in 9.45s | Total coverage: 94.93% (threshold: 85.0%)
- test_star_schema_dimensions_and_referential_integrity PASSED
- test_deposit_beta_constants_and_shock_formula PASSED
- test_nim_compression_wholesale_vs_casa_expansion PASSED
- test_dynamic_rls_userprincipalname_isolation PASSED
- test_duckdb_warehouse_parity_with_python PASSED
- test_pipeline_end_to_end_outputs PASSED
- test_raw_csv_auto_ingestion PASSED
- test_fdic_api_mocked_retry_and_fact_mapping PASSED
- test_alco_psi_drift_monitor PASSED
- test_fastapi_endpoints_and_rls PASSED
```
