"""DuckDB Star Schema materialization and Power BI CSV exporter."""

from __future__ import annotations

from pathlib import Path
from typing import Dict

import duckdb
import pandas as pd

from bankkit.config import EXPORT_DIR


def export_star_schema_csvs(
    fact_call_reports: pd.DataFrame,
    dim_bank: pd.DataFrame,
    dim_quarter: pd.DataFrame,
    dim_asset_class: pd.DataFrame,
    dim_security_map: pd.DataFrame,
    bank_quarter_summary: pd.DataFrame,
    export_dir: Path = EXPORT_DIR,
) -> Dict[str, Path]:
    """Export all Star Schema tables and pre-aggregated ALM summary to CSV for Power BI ingestion."""
    export_dir.mkdir(parents=True, exist_ok=True)
    outputs = {
        "FactCallReports": fact_call_reports,
        "DimBank": dim_bank,
        "DimQuarter": dim_quarter,
        "DimAssetClass": dim_asset_class,
        "DimSecurityMap": dim_security_map,
        "BankQuarterNIMSummary": bank_quarter_summary,
    }
    written: Dict[str, Path] = {}
    for name, frame in outputs.items():
        out_path = export_dir / f"{name}.csv"
        frame.to_csv(out_path, index=False)
        written[name] = out_path
    return written


def build_duckdb_warehouse(
    fact_call_reports: pd.DataFrame,
    dim_bank: pd.DataFrame,
    dim_quarter: pd.DataFrame,
    dim_asset_class: pd.DataFrame,
    dim_security_map: pd.DataFrame,
    db_path: Path | None = None,
) -> duckdb.DuckDBPyConnection:
    """Materialize Star Schema tables & analytical ALM views in DuckDB."""
    conn = duckdb.connect(str(db_path) if db_path else ":memory:")
    conn.register("_dim_bank", dim_bank)
    conn.register("_dim_quarter", dim_quarter)
    conn.register("_dim_asset_class", dim_asset_class)
    conn.register("_dim_security_map", dim_security_map)
    conn.register("_fact_call_reports", fact_call_reports)

    conn.execute("CREATE OR REPLACE TABLE DimBank AS SELECT * FROM _dim_bank;")
    conn.execute("CREATE OR REPLACE TABLE DimQuarter AS SELECT * FROM _dim_quarter;")
    conn.execute("CREATE OR REPLACE TABLE DimAssetClass AS SELECT * FROM _dim_asset_class;")
    conn.execute("CREATE OR REPLACE TABLE DimSecurityMap AS SELECT * FROM _dim_security_map;")
    conn.execute("CREATE OR REPLACE TABLE FactCallReports AS SELECT * FROM _fact_call_reports;")

    # Build the analytical views from sql/bank_alm_warehouse.sql (view definitions only)
    conn.execute(
        """
        CREATE OR REPLACE VIEW vw_bank_quarter_alm AS
        WITH base_agg AS (
            SELECT
                f.BankID,
                b.FDICCertID,
                b.BankName,
                f.PeerGroup,
                b.CharterType,
                b.AssetTier,
                b.FundingArchetype,
                f.QuarterID,
                q.QuarterLabel,
                q.Year,
                q.QuarterNum,
                q.QuarterIndex,
                q.FedFundsPct,
                SUM(CASE WHEN a.BalanceSheetSide = 'Asset' THEN f.AverageBalanceUSD_M ELSE 0.0 END) AS EarningAssets_M,
                SUM(CASE WHEN a.BalanceSheetSide = 'Liability' THEN f.AverageBalanceUSD_M ELSE 0.0 END) AS InterestBearingLiab_M,
                SUM(CASE WHEN a.AssetClass = 'Retail CASA Deposits' THEN f.AverageBalanceUSD_M ELSE 0.0 END) AS RetailCASA_M,
                SUM(CASE WHEN a.AssetClass = 'Wholesale Term Deposits' THEN f.AverageBalanceUSD_M ELSE 0.0 END) AS WholesaleTerm_M,
                SUM(CASE WHEN a.BalanceSheetSide = 'Asset' THEN f.AverageBalanceUSD_M * f.RepricingBeta ELSE 0.0 END) AS WeightedAssetBetaNum,
                SUM(CASE WHEN a.BalanceSheetSide = 'Liability' THEN f.AverageBalanceUSD_M * f.RepricingBeta ELSE 0.0 END) AS WeightedLiabBetaNum,
                SUM(f.SignedAnnualNIIUSD_M) AS NII_Base_M,
                SUM(
                    CASE
                        WHEN a.BalanceSheetSide = 'Asset'
                        THEN f.AverageBalanceUSD_M * GREATEST(0.0, f.BaseRatePct + f.RepricingBeta * 1.0) / 100.0
                        ELSE -f.AverageBalanceUSD_M * GREATEST(0.0, f.BaseRatePct + f.RepricingBeta * 1.0) / 100.0
                    END
                ) AS NII_Plus100_M,
                SUM(
                    CASE
                        WHEN a.BalanceSheetSide = 'Asset'
                        THEN f.AverageBalanceUSD_M * GREATEST(0.0, f.BaseRatePct + f.RepricingBeta * 2.0) / 100.0
                        ELSE -f.AverageBalanceUSD_M * GREATEST(0.0, f.BaseRatePct + f.RepricingBeta * 2.0) / 100.0
                    END
                ) AS NII_Plus200_M
            FROM FactCallReports f
            JOIN DimBank b ON f.BankID = b.BankID
            JOIN DimQuarter q ON f.QuarterID = q.QuarterID
            JOIN DimAssetClass a ON f.AssetClassID = a.AssetClassID
            GROUP BY
                f.BankID, b.FDICCertID, b.BankName, f.PeerGroup, b.CharterType, b.AssetTier,
                b.FundingArchetype, f.QuarterID, q.QuarterLabel, q.Year, q.QuarterNum,
                q.QuarterIndex, q.FedFundsPct
        ),
        with_ratios AS (
            SELECT
                *,
                (NII_Base_M / NULLIF(EarningAssets_M, 0.0)) * 10000.0 AS NIM_Base_Bps,
                (NII_Plus100_M / NULLIF(EarningAssets_M, 0.0)) * 10000.0 AS NIM_Plus100_Bps,
                (NII_Plus200_M / NULLIF(EarningAssets_M, 0.0)) * 10000.0 AS NIM_Plus200_Bps,
                WeightedAssetBetaNum / NULLIF(EarningAssets_M, 0.0) AS BlendedAssetBeta,
                WeightedLiabBetaNum / NULLIF(InterestBearingLiab_M, 0.0) AS BlendedDepositBeta,
                (RetailCASA_M / NULLIF(InterestBearingLiab_M, 0.0)) * 100.0 AS CASASharePct
            FROM base_agg
        )
        SELECT
            *,
            (NIM_Plus100_Bps - NIM_Base_Bps) AS NIM_Delta_Plus100_Bps,
            (NIM_Plus200_Bps - NIM_Base_Bps) AS NIM_Delta_Plus200_Bps,
            NIM_Base_Bps - LAG(NIM_Base_Bps, 1) OVER (PARTITION BY BankID ORDER BY QuarterIndex) AS NIM_QoQ_Bps_Change,
            NIM_Base_Bps - LAG(NIM_Base_Bps, 4) OVER (PARTITION BY BankID ORDER BY QuarterIndex) AS NIM_YoY_Bps_Change
        FROM with_ratios;
        """
    )
    return conn
