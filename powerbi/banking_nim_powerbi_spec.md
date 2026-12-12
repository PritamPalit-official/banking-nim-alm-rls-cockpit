# Power BI PL-300 Build Specification: Banking Treasury NIM, Liquidity & Rate-Shock Cockpit

## 1. Star Schema Data Model (`1:*` Single-Direction)

All dimension tables join **one-to-many (`1:*`)** with single-direction cross-filtering into `FactCallReports`:

| Dimension Table | Cardinality | Join Key (`1` -> `*`) | Purpose |
| :--- | :---: | :--- | :--- |
| `DimBank` | `1:*` | `BankID` -> `FactCallReports[BankID]` | 80 FDIC institutions, `FDICCertID`, `CharterType`, `AssetTier`, `FundingArchetype` |
| `DimQuarter` | `1:*` | `QuarterID` -> `FactCallReports[QuarterID]` | 16 quarters (`2022-Q1` to `2025-Q4`), `QuarterIndex` (1..16), `FedFundsPct` |
| `DimAssetClass` | `1:*` | `AssetClassID` -> `FactCallReports[AssetClassID]` | 5 balance-sheet classes (`Commercial Loans`, `Mortgage Loans`, `Treasury Securities`, `Retail CASA Deposits`, `Wholesale Term Deposits`) & Repricing Betas |
| `DimSecurityMap` | `1:*` | `PeerGroup` -> `FactCallReports[PeerGroup]` | 4 Regional Peer Groups mapped to Regional Treasury Heads & Group CRO for Dynamic RLS |

![Star Schema Diagram](../docs/star_schema_diagram.png)

## 2. Power Query (M) ETL (`powerquery/etl_fdic_call_reports.m`)

1. Set parameter `pExportFolder` to the local `data/export/` folder (generated via `python -m bankkit.pipeline`).
2. `DimBank`, `DimQuarter`, `DimAssetClass`, `DimSecurityMap`, and `FactCallReports` enforce explicit column typing (`Int64.Type`, `type number`, `type date`, `type text`), email normalization (`Text.Lower(Text.Trim(_))`), and non-negative balance validation.
3. `fnUnpivotQuarterlyCallReports` provides a reusable wide-to-long unpivot transform if raw wide FFIEC Call Report extracts are dropped into `data/raw/`.

## 3. DAX Measures & Tabular Editor 2 Calculation Group

- **Measures (`dax/alm_nim_rls.dax`)**:
  - Core Balances & Margin: `[Earning Assets ($M)]`, `[Base NII ($M)]`, `[Base NIM (%)]`, `[Base NIM (Bps)]`, `[CASA Share (%)]`.
  - Deposit & Asset Betas: `[Blended Deposit Beta]` (`0.25` CASA vs `0.75` Wholesale Term), `[Blended Asset Beta]`, `[Net Repricing Gap Beta]`.
  - Rate Shocks: `[NII +100 Bps Shock ($M)]`, `[NII +200 Bps Shock ($M)]`, `[NIM +100 Bps Shock (Bps)]`, `[NIM +200 Bps Shock (Bps)]`, `[NIM Delta +100 Bps (Bps)]`, `[NIM Delta +200 Bps (Bps)]`.
  - Time-Intelligence: `[NIM QoQ Bps Change]` (`QuarterIndex - 1`), `[NIM YoY Bps Change]` (`QuarterIndex - 4`).
- **Calculation Group (`dax/calc_group_rate_shocks.csx`)**:
  - Run inside **Tabular Editor 2** (`External Tools -> Tabular Editor -> C# Script -> Run`) to create `"ALM Rate Shock & Trend"` with 5 calculation items:
    1. `Actual`
    2. `QoQ Bps Change`
    3. `YoY Bps Change`
    4. `+100 Bps Shock`
    5. `+200 Bps Shock`

## 4. Dynamic Row-Level Security (RLS) Setup

1. Open **Modeling -> Manage Roles** in Power BI Desktop.
2. Create role **`Treasury_Dynamic_RLS`**.
3. On **`DimSecurityMap`**, add DAX filter expression:
   ```dax
   [TreasuryEmail] = USERPRINCIPALNAME() || [GroupCROEmail] = USERPRINCIPALNAME()
   ```
4. Validate via **Modeling -> View as**:
   - `west.treasury@bank.in` -> isolates `West` (`20` banks)
   - `northeast.treasury@bank.in` -> isolates `Northeast` (`20` banks)
   - `midwest.treasury@bank.in` -> isolates `Midwest` (`20` banks)
   - `south.treasury@bank.in` -> isolates `South` (`20` banks)
   - `cro@bank.in` -> enterprise Group CRO view (`80` banks across all `4` Regional Peer Groups)

## 5. Recommended 4-Page ALCO Executive Report Layout

1. **Page 1 — ALCO Executive NIM Overview**: KPI cards (`Base NII ($M)`, `Base NIM (Bps)`, `QoQ/YoY Bps Change`, `Blended Deposit Beta`), Peer Group NIM trajectory line chart (`2022-Q1` to `2025-Q4`), and `[Active RLS User]` banner.
2. **Page 2 — Rate-Shock Matrix (`+100 Bps` / `+200 Bps`)**: Matrix with `FundingArchetype` / `PeerGroup` on rows, `ALM Rate Shock & Trend[ALM Scenario]` calculation group on columns, and conditional formatting on negative NIM deltas (red for wholesale-heavy compression).
3. **Page 3 — Deposit Beta & Liquidity Dispersion**: Scatter chart (`Blended Deposit Beta` vs `NIM Delta +200 Bps (Bps)`) sized by `Earning Assets ($M)` with drill-through to individual FDIC CERT bank profiles.
4. **Page 4 — Balance Sheet & Funding Governance**: 100% stacked bar charts of Earning Asset mix (`Commercial Loans`, `Mortgage Loans`, `Treasury Securities`) and Deposit mix (`Retail CASA Deposits` vs `Wholesale Term Deposits`), plus RLS coverage audit table.
