# Architecture Decision Records (ADR) — Banking Treasury ALM & RLS Cockpit

## ADR-001: Star Schema Grain & Single-Direction `1:*` RLS Bridge
- **Status:** Accepted
- **Context:** Power BI PL-300 enterprise ALM semantic models require strict single-direction `1:*` filtering from dimensions (`DimBank`, `DimQuarter`, `DimAssetClass`, `DimSecurityMap`) to `FactCallReports` without bidirectional filter ambiguity or many-to-many bridges on large fact tables.
- **Decision:** Model `FactCallReports` at the grain `BankID x QuarterID x AssetClassID` (6,400 rows across 80 institutions, 16 quarters, 5 balance-sheet classes) with `PeerGroup` denormalized cleanly as a foreign key to `DimSecurityMap(PeerGroup)`. Enforce Dynamic Row-Level Security (`Treasury_Dynamic_RLS`) on `DimSecurityMap` using `[TreasuryEmail] = USERPRINCIPALNAME() || [GroupCROEmail] = USERPRINCIPALNAME()`.
- **Trade-offs:**
  - *Pros:* Sub-millisecond filter propagation in Power BI VertiPaq, DuckDB SQL, and FastAPI/Streamlit (`apply_rls_filter`), zero bidirectional security propagation risks, and clean failover (unknown principals receive 0 rows / HTTP `404`).
  - *Cons:* Adding a new Regional Peer Group requires inserting a row into `DimSecurityMap` and maintaining `PeerGroup` consistency on `FactCallReports`.

## ADR-002: Linear Pass-Through Deposit-Beta Rate-Shock Model (`+100` / `+200` Bps)
- **Status:** Accepted
- **Context:** ALCO committees evaluate instantaneous parallel yield-curve shocks (`+100 bps`, `+200 bps`) across earning assets and interest-bearing deposits.
- **Decision:** Parameterize each FDIC schedule class with an empirically grounded repricing beta (`Commercial Loans: 0.80`, `Mortgage Loans: 0.35`, `Treasury Securities: 0.55`, `Retail CASA Deposits: 0.25`, `Wholesale Term Deposits: 0.75`) and compute shocked annualized interest flow as `Balance * max(0, BaseRatePct + RepricingBeta * ShockPct) / 100`. Expose custom what-if overrides (`casa_beta`, `wholesale_beta`, `casa_shift_pp`) via `POST /shock/simulate`.
- **Trade-offs:**
  - *Pros:* Exact analytical parity across Python (`bankkit/alm_math.py`), DuckDB SQL (`sql/bank_alm_warehouse.sql`), and Power BI DAX/Tabular Editor Calculation Groups (`dax/calc_group_rate_shocks.csx`), plus full transparency for ALCO governance audits.
  - *Cons:* Linear beta assumptions do not capture non-linear convexity (mortgage prepayment acceleration) or deposit run-off cliffs above extreme rate thresholds (`>300 bps`), which is why `POST /shock/simulate` supports custom `casa_shift_pp` stress overrides.

## ADR-003: Dual-Mode Ingestion — Deterministic Seeded Warehouse + Live FDIC BankFind API
- **Status:** Accepted
- **Context:** CI/CD pipelines and offline financial model audits must remain 100% deterministic, while production treasury workflows need live regulatory Call Report ingestion.
- **Decision:** Maintain deterministic `synthetic_seed_42` generation (`bankkit/generator.py`) and local CSV auto-loading (`data/raw/*.csv`) as the offline-safe default, paired with an explicit `httpx` + Pydantic v2 connector (`bankkit/fdic_api.py`) targeting `https://banks.data.fdic.gov/api/financials` (following HTTP 301 redirects to `api.fdic.gov/banks/financials` with exponential retry backoff on `429/5xx`).
- **Trade-offs:**
  - *Pros:* Zero flaky network calls in CI (`pytest` uses `httpx.MockTransport`), while `python -m bankkit.fdic_api --live` validates and maps real FDIC institutions into `FactCallReports` and `DimBank`.
  - *Cons:* Live FDIC Call Reports report YTD cumulative interest flows (`INTINC`, `EINTEXP`), requiring quarter-based annualization (`4 / QuarterNum`) and sub-schedule normalization when granular RC-C/RC-E breakouts are sparse.

## ADR-004: ALCO Population Stability Index (PSI) Drift Governance
- **Status:** Accepted
- **Context:** Rapid Fed Funds shifts induce deposit migration between sticky Retail CASA (`0.25` beta) and rate-sensitive Wholesale Term funding (`0.75` beta). Static deposit betas become stale if the underlying funding mix drifts materially.
- **Decision:** Implement Quarter-over-Quarter PSI monitoring (`bankkit/monitoring.py`) comparing current quarters against the `2024 (Q1-Q4)` baseline across `Funding Archetype` (liability dollar share), `CASA Share` buckets, and `Blended Deposit Beta` buckets, governed by standard banking model-risk thresholds (`PSI < 0.10` Stable, `0.10 <= PSI < 0.25` Watch, `PSI >= 0.25` Drift / Re-calibration trigger).
- **Trade-offs:**
  - *Pros:* Early quantitative warning (e.g., `2025-Q4` `CASA Share` PSI = `0.1438` `Watch` as Fed Funds easing shifts balances from `30%-50%` into `50%-65%`) before NII forecasts miss ALCO tolerance.
  - *Cons:* Fixed bucket boundaries (`30%`, `50%`, `65%`) can exhibit step jumps when institutions cluster near a boundary; mitigated by monitoring `Blended Deposit Beta` PSI and `Funding Archetype` dollar-share PSI in parallel.

## ADR-005: FastAPI Stateless Microservice & Containerized Deployment
- **Status:** Accepted
- **Context:** Downstream treasury apps and CI smoke checks require programmatic REST access to rate-shock summaries, RLS-filtered bank slices, and custom beta simulations without booting a full Streamlit session.
- **Decision:** Expose `api.py` (FastAPI + Pydantic v2 response schemas + `@lru_cache` warehouse state) packaged in a multi-stage `python:3.11-slim` `Dockerfile` running as non-root `appuser` on port `8000`.
- **Trade-offs:**
  - *Pros:* Strict OpenAPI schema validation, sub-10ms in-memory query latency, and HTTP `404` enforcement for unknown RLS principals.
  - *Cons:* In-memory cache assumes static/batch-refreshed Call Report snapshots; horizontal scaling with live intraday updates would require externalized DuckDB/Parquet object storage and cache invalidation hooks.
