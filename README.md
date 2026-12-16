# Banking Treasury Liquidity, Net Interest Margin (NIM) & Rate-Shock Cockpit

[![Python 3.11](https://img.shields.io/badge/Python-3.11-blue.svg)](https://www.python.org/downloads/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Auth%20%26%20RLS%20v3.0-009688.svg)](api.py)
[![Docker](https://img.shields.io/badge/Docker-python%3A3.11--slim-2496ED.svg)](Dockerfile)
[![FDIC BankFind](https://img.shields.io/badge/FDIC%20BankFind-Multi--Quarter%20API-0F2942.svg)](bankkit/fdic_api.py)
[![PSI Drift](https://img.shields.io/badge/ALCO%20PSI%20Drift-0.1438%20Watch-D97706.svg)](bankkit/monitoring.py)
[![ruff](https://img.shields.io/badge/Lint-ruff%200%20errors-46A349.svg)](pyproject.toml)
[![sqlfluff](https://img.shields.io/badge/SQL-sqlfluff%20DuckDB%20clean-1D4ED8.svg)](.sqlfluff)
[![bandit](https://img.shields.io/badge/Security-bandit%200%20issues-16A34A.svg)](.github/workflows/ci.yml)
[![ALCO Portal](https://img.shields.io/badge/GitHub%20Pages-Live%20ALCO%20Portal-14B8A6.svg)](https://pritampalit-official.github.io/banking-nim-alm-rls-cockpit/)

A **Level 10 Production Asset-Liability Management (ALM)**, Net Interest Margin (NIM), Basel III IRRBB Curve-Shock (NII & EVE), Deposit-Beta stress, ALCO Population Stability Index (PSI) drift monitoring, and Dynamic Row-Level Security (RLS) analytics platform modeled after FDIC Call Reports across **80 regional banks** and **16 quarters (`2022-Q1` to `2025-Q4`)**.

- **Live Streamlit ALCO Cockpit:** https://cwgwpzcv2mvgmgwyrry85n.streamlit.app/
- **Live Tableau Public Dashboard:** https://public.tableau.com/app/profile/pritam.palit/viz/banking_nim_alm_cockpit/BankingTreasuryNIMALMCockpit
- **Interactive GitHub Pages ALCO Portal:** https://pritampalit-official.github.io/banking-nim-alm-rls-cockpit/
- **Architecture Decision Records:** [`docs/ADR.md`](docs/ADR.md)

![Banking NIM ALM & Dynamic RLS Cockpit Walkthrough](images/demo.gif)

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

## Basel III IRRBB Curve-Shock Suite (NII & EVE, `2025-Q4`)

Implemented in [`bankkit/alm_math.py`](bankkit/alm_math.py) (`compute_basel_curve_shock_summary`), exposed via `GET /scenarios/basel-iii` and Streamlit's **Basel III Curve Shocks (EVE & NII)** tab:

| Basel III Scenario | 2Y / 5Y / 10Y Shock | Enterprise NIM Delta | Enterprise EVE Delta | Retail-CASA NIM / EVE | Wholesale-Heavy NIM / EVE |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **`+200 bps Parallel`** | `+200 / +200 / +200` | `+18.81 bps` | `-28.65%` (`-$13,461.80M`) | `+59.45 bps` / `-1.40%` | `-25.93 bps` / `-96.66%` |
| **`-200 bps Parallel`** | `-200 / -200 / -200` | `-18.81 bps` | `+28.65%` (`+$13,461.80M`) | `-59.45 bps` / `+1.40%` | `+25.93 bps` / `+96.66%` |
| **`2s10s Bear Flattener`** | `+250 / +150 / +50` | `-17.35 bps` | `-0.88%` (`-$412.28M`) | `+44.29 bps` / `+4.70%` | `-85.05 bps` / `-14.98%` |
| **`2s10s Bull Steepener`** | `-250 / -150 / -50` | `+17.35 bps` | `+0.88%` (`+$412.28M`) | `-44.29 bps` / `-4.70%` | `+85.05 bps` / `+14.98%` |

---

## Star Schema Architecture (`1:*` Single-Direction) & Power BI TOM (`powerbi/model.bim`)

![FDIC Call Report & ALM Rate-Shock Star Schema](docs/star_schema_diagram.png)

| Table | Role | Rows | Key / Relationship |
| :--- | :--- | :---: | :--- |
| `FactCallReports` | Fact (`Bank x Quarter x AssetClass`) | `6,400` | `CallReportLineID` PK; FKs to `DimBank`, `DimQuarter`, `DimAssetClass`, `DimSecurityMap` |
| `DimBank` | FDIC Institution Dimension | `80` | `BankID` (`1:*`), `FDICCertID`, `PeerGroup`, `CharterType`, `AssetTier`, `FundingArchetype` |
| `DimQuarter` | Calendar & Fed Funds Dimension | `16` | `QuarterID` (`1:*`), `QuarterLabel`, `QuarterIndex` (`1..16`), `FedFundsPct` |
| `DimAssetClass` | Balance-Sheet & Beta Dimension | `5` | `AssetClassID` (`1:*`), `BalanceSheetSide`, `FDICSchedule`, `RepricingBeta` (`0.25` to `0.80`) |
| `DimSecurityMap` | Dynamic RLS Bridge | `4` | `PeerGroup` (`1:*`), `TreasuryEmail`, `GroupCROEmail` (`cro@bank.in`) |

- **Power BI Tabular Model JSON:** [`powerbi/model.bim`](powerbi/model.bim) (`compatibilityLevel: 1600`) provides the complete TOM schema, all `25` DAX measures synced with [`dax/alm_nim_rls.dax`](dax/alm_nim_rls.dax), the `"ALM Rate Shock & Trend"` Calculation Group synced with [`dax/calc_group_rate_shocks.csx`](dax/calc_group_rate_shocks.csx), and the `Treasury_Dynamic_RLS` security role.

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

## Multi-Quarter Live FDIC BankFind Persistence (`bankkit/fdic_api.py` & `scripts/refresh_fdic.py`)

Fetches multi-quarter institutional Call Reports (`2024-Q4` through `2025-Q4`) from `https://banks.data.fdic.gov/api/financials` with `httpx` exponential retry backoff, Pydantic v2 validation, and deterministic offline `MockTransport` fallback (`data/export/fdic_multi_quarter_snapshot.json`):

- **Live Snapshot Observed:** `5` quarters persisted (`20241231` to `20251231`), `400` total records, `84` unique FDIC institutions, `2,000` mapped `FactCallReports` rows (`$20,434,672.07M` total assets and `316.11 bps` weighted NIM in `2025-Q4`).

```powershell
# Refresh 5-quarter historical FDIC snapshot (live API with offline MockTransport fallback)
.\.venv\Scripts\python.exe scripts/refresh_fdic.py --live --offline-fallback
```

---

## Hardened FastAPI Microservice (`api.py`) + Observability & Docker

Structured JSON logging (`X-Request-ID`, `X-Process-Time-Ms`), HMAC-SHA256 bearer token auth, and container health/metrics probes:

| Method & Endpoint | Purpose | Auth / Behavior |
| :--- | :--- | :--- |
| `GET /health` | Readiness probe & warehouse counts | Open |
| `GET /metrics` | Request counts, avg latency, PSI status & FDIC snapshot telemetry | Open |
| `POST /auth/token` | Issues HMAC-SHA256 bearer token bound to `DimSecurityMap` | `401` on unknown email |
| `GET /rls/portfolio` | Protected `USERPRINCIPALNAME()` isolation | Requires `Authorization: Bearer ...` or `X-Manager-Email` (`401`/`403`) |
| `GET /rls/{manager_email}` | Regional isolation view | `404` on unknown email |
| `GET /scenarios/basel-iii` | Basel III `+200`/`-200`/Flattener/Steepener NII & EVE suite | Optional Bearer / `X-Manager-Email` / `manager_email` |
| `GET /summary` | Enterprise, Peer Group & Archetype NIM shock deltas | Open |
| `POST /shock/simulate` | Custom CASA vs Wholesale deposit-beta & mix-shift what-if | Optional `manager_email` RLS |

```powershell
# Run FastAPI locally or via Docker
.\.venv\Scripts\uvicorn.exe api:app --host 0.0.0.0 --port 8000
docker build -t banking-nim-alm-api .
docker run -p 8000:8000 banking-nim-alm-api
```

---

## Scale Benchmark (`scripts/benchmark_scale.py`)

Measured directly via `assets/benchmark_results.json` (ALM summary + 4 Basel III curve shocks + Dynamic RLS + DuckDB Star Schema materialization):

| Institutions | Quarters | `FactCallReports` Rows | Total Runtime (ms) | Throughput (rows/s) |
| :---: | :---: | :---: | :---: | :---: |
| `80` | `16` | `6,400` | `204.40 ms` | `31,311.1` |
| `500` | `16` | `40,000` | `252.87 ms` | `158,184.2` |
| `2,000` | `16` | `160,000` | `528.27 ms` | `302,874.2` |

---

## ALCO Balance-Sheet & Deposit-Beta PSI Drift Monitor (`2025-Q4` vs `2024` Baseline)

![ALCO Balance-Sheet & Deposit-Beta PSI Drift Monitor](images/alco_psi_drift_monitor.png)

## Visual Analytics

- **Quarterly NIM Trajectory vs Fed Funds:** [`images/nim_trajectory_by_peer.png`](images/nim_trajectory_by_peer.png)
- **`+100 Bps` & `+200 Bps` Rate-Shock NIM Sensitivity:** [`images/rate_shock_nim_impact.png`](images/rate_shock_nim_impact.png)
- **Bank-Level Blended Deposit Beta vs `+200 Bps` NIM Delta:** [`images/deposit_beta_vs_nim_delta.png`](images/deposit_beta_vs_nim_delta.png)
- **Balance Sheet Asset & Funding Mix Across RLS Domains:** [`images/balance_sheet_composition_rls.png`](images/balance_sheet_composition_rls.png)

---

## Quickstart & Verification

```powershell
# 1. Run end-to-end ALM pipeline, FDIC multi-quarter refresh, and scale benchmark
.\.venv\Scripts\python.exe -m bankkit.pipeline
.\.venv\Scripts\python.exe scripts/refresh_fdic.py --live --offline-fallback
.\.venv\Scripts\python.exe scripts/benchmark_scale.py

# 2. Lint Python, DuckDB SQL & security scan
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\sqlfluff.exe lint sql/bank_alm_warehouse.sql
.\.venv\Scripts\bandit.exe -r bankkit api.py app.py scripts -ll

# 3. Run automated pytest suite with coverage (>= 85% enforced)
.\.venv\Scripts\pytest.exe -v --cov=bankkit --cov-report=term-missing

# 4. Launch Streamlit ALCO cockpit
.\.venv\Scripts\streamlit.exe run app.py
```
