# Banking Treasury Liquidity, Net Interest Margin (NIM) & Rate-Shock Cockpit

An Asset-Liability Management (ALM), Net Interest Margin (NIM), Deposit Beta rate-shock, and Dynamic Row-Level Security (RLS) analytics platform modeled after FDIC Call Reports across **80 regional banks** and **16 quarters (`2022-Q1` to `2025-Q4`)**. Built with a **Python + DuckDB** Star Schema pipeline, **Power BI PL-300** artifacts (Power Query M, DAX Measures, Tabular Editor 2 Calculation Group, Dynamic `USERPRINCIPALNAME()` RLS), and an interactive **Streamlit** ALCO simulator.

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

## Dynamic Row-Level Security (`USERPRINCIPALNAME()`) Verification

Implemented in [`dax/alm_nim_rls.dax`](dax/alm_nim_rls.dax) under role `Treasury_Dynamic_RLS` on `DimSecurityMap`:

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

---

## Repository Structure

```text
banking-nim-alm-rls-cockpit/
├── .github/workflows/ci.yml            # GitHub Actions CI (Python 3.11 + pytest)
├── assets/readout_snapshot.json        # Deterministic 2025-Q4 metrics & RLS verification snapshot
├── bankkit/
│   ├── config.py                       # FDIC schedules, asset/deposit betas, RLS principals
│   ├── generator.py                    # Raw CSV loader or deterministic 80-bank Call Report generator
│   ├── alm_math.py                     # NII/NIM shock math, QoQ/YoY deltas, USERPRINCIPALNAME() filter
│   ├── warehouse.py                    # DuckDB warehouse & Power BI CSV exporter
│   ├── charts.py                       # Star Schema diagram & 4 ALCO charts
│   └── pipeline.py                     # End-to-end orchestrator
├── dax/
│   ├── alm_nim_rls.dax                 # Core NIM, Deposit Beta, Shock, QoQ/YoY & RLS DAX
│   └── calc_group_rate_shocks.csx      # Tabular Editor 2 Calculation Group ("ALM Rate Shock & Trend")
├── docs/star_schema_diagram.png        # PL-300 1:* Star Schema architecture diagram
├── images/                             # 4 ALCO executive charts
├── powerbi/banking_nim_powerbi_spec.md # Power BI Desktop + Tabular Editor 2 build guide
├── powerquery/etl_fdic_call_reports.m  # Power Query (M) ETL & wide-to-long unpivot helper
├── sql/bank_alm_warehouse.sql          # DuckDB Star Schema DDL & analytical views
├── tests/test_banking_alm.py           # 6 pytest unit & integration tests
├── app.py                              # Interactive Streamlit ALCO & Dynamic RLS simulator
├── pytest.ini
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

# 3. Run the automated pytest verification suite
.\.venv\Scripts\pytest.exe -v

# 4. Launch the interactive Streamlit ALCO & Dynamic RLS Simulator
.\.venv\Scripts\streamlit.exe run app.py
```

### Automated Test Output

```text
6 passed in 4.47s
- test_star_schema_dimensions_and_referential_integrity PASSED
- test_deposit_beta_constants_and_shock_formula PASSED
- test_nim_compression_wholesale_vs_casa_expansion PASSED
- test_dynamic_rls_userprincipalname_isolation PASSED
- test_duckdb_warehouse_parity_with_python PASSED
- test_pipeline_end_to_end_outputs PASSED
```
