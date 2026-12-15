"""ALM Balance Sheet, Deposit Beta Rate-Shock, Basel III Curve Shock & Dynamic RLS engine."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

BASEL_CURVE_SCENARIOS: tuple[dict[str, Any], ...] = (
    {
        "scenario": "+200 bps Parallel",
        "short_bps": 200,
        "mid_bps": 200,
        "long_bps": 200,
        "description": "Basel III IRRBB parallel up shock (+200 bps across 2Y/5Y/10Y)",
    },
    {
        "scenario": "-200 bps Parallel",
        "short_bps": -200,
        "mid_bps": -200,
        "long_bps": -200,
        "description": "Basel III IRRBB parallel down shock (-200 bps across 2Y/5Y/10Y)",
    },
    {
        "scenario": "2s10s Bear Flattener",
        "short_bps": 250,
        "mid_bps": 150,
        "long_bps": 50,
        "description": "Short-end tightening (+250 bps 2Y / +150 bps 5Y / +50 bps 10Y)",
    },
    {
        "scenario": "2s10s Bull Steepener",
        "short_bps": -250,
        "mid_bps": -150,
        "long_bps": -50,
        "description": "Front-end easing (-250 bps 2Y / -150 bps 5Y / -50 bps 10Y)",
    },
)

ASSET_CLASS_CURVE_SPECS: dict[str, dict[str, Any]] = {
    "Commercial Loans": {"nii_tenor": "short", "eve_tenor": "short", "duration_years": 1.25},
    "Mortgage Loans": {"nii_tenor": "long", "eve_tenor": "long", "duration_years": 5.50},
    "Treasury Securities": {"nii_tenor": "mid", "eve_tenor": "mid", "duration_years": 3.80},
    "Retail CASA Deposits": {"nii_tenor": "short", "eve_tenor": "mid", "duration_years": 4.20},
    "Wholesale Term Deposits": {"nii_tenor": "short", "eve_tenor": "short", "duration_years": 0.75},
}


def compute_shock_interest_flow(
    balance_usd_m: pd.Series,
    base_rate_pct: pd.Series,
    repricing_beta: pd.Series,
    balance_sheet_side: pd.Series,
    shock_bps: int,
) -> pd.Series:
    """Compute signed annualized NII contribution ($M) under a parallel rate shock in bps."""
    shock_pct = shock_bps / 100.0
    shocked_rate_pct = (base_rate_pct + repricing_beta * shock_pct).clip(lower=0.0)
    flow = balance_usd_m * (shocked_rate_pct / 100.0)
    sign = np.where(balance_sheet_side == "Asset", 1.0, -1.0)
    return flow * sign


def compute_bank_quarter_alm_summary(
    fact_call_reports: pd.DataFrame,
    dim_bank: pd.DataFrame,
    dim_quarter: pd.DataFrame,
    dim_asset_class: pd.DataFrame,
) -> pd.DataFrame:
    """Aggregate Call Report lines into bank-quarter NIM, Deposit Beta & Rate-Shock metrics."""
    df = (
        fact_call_reports.merge(
            dim_asset_class[["AssetClassID", "AssetClass", "BalanceSheetSide"]],
            on="AssetClassID",
            how="left",
        )
        .merge(
            dim_bank[["BankID", "FDICCertID", "BankName", "CharterType", "AssetTier", "FundingArchetype"]],
            on="BankID",
            how="left",
        )
        .merge(
            dim_quarter[["QuarterID", "QuarterLabel", "Year", "QuarterNum", "QuarterIndex", "FedFundsPct"]],
            on="QuarterID",
            how="left",
        )
    )

    is_asset = df["BalanceSheetSide"] == "Asset"
    is_liab = df["BalanceSheetSide"] == "Liability"
    is_casa = df["AssetClass"] == "Retail CASA Deposits"
    is_wholesale = df["AssetClass"] == "Wholesale Term Deposits"
    is_loan = df["AssetClass"].isin(["Commercial Loans", "Mortgage Loans"])

    df["EarningAssets_M"] = np.where(is_asset, df["AverageBalanceUSD_M"], 0.0)
    df["InterestBearingLiab_M"] = np.where(is_liab, df["AverageBalanceUSD_M"], 0.0)
    df["TotalLoans_M"] = np.where(is_loan, df["AverageBalanceUSD_M"], 0.0)
    df["RetailCASA_M"] = np.where(is_casa, df["AverageBalanceUSD_M"], 0.0)
    df["WholesaleTerm_M"] = np.where(is_wholesale, df["AverageBalanceUSD_M"], 0.0)

    df["InterestIncome_M"] = np.where(is_asset, df["AnnualizedInterestFlowUSD_M"], 0.0)
    df["InterestExpense_M"] = np.where(is_liab, df["AnnualizedInterestFlowUSD_M"], 0.0)

    df["WeightedAssetBeta_Num"] = np.where(is_asset, df["AverageBalanceUSD_M"] * df["RepricingBeta"], 0.0)
    df["WeightedLiabBeta_Num"] = np.where(is_liab, df["AverageBalanceUSD_M"] * df["RepricingBeta"], 0.0)

    df["NII_Base_M"] = df["SignedAnnualNIIUSD_M"]
    df["NII_Plus100_M"] = compute_shock_interest_flow(
        df["AverageBalanceUSD_M"], df["BaseRatePct"], df["RepricingBeta"], df["BalanceSheetSide"], 100
    )
    df["NII_Plus200_M"] = compute_shock_interest_flow(
        df["AverageBalanceUSD_M"], df["BaseRatePct"], df["RepricingBeta"], df["BalanceSheetSide"], 200
    )

    group_cols = [
        "BankID", "FDICCertID", "BankName", "PeerGroup", "CharterType",
        "AssetTier", "FundingArchetype", "QuarterID", "QuarterLabel",
        "Year", "QuarterNum", "QuarterIndex", "FedFundsPct",
    ]
    agg_cols = [
        "EarningAssets_M", "InterestBearingLiab_M", "TotalLoans_M",
        "RetailCASA_M", "WholesaleTerm_M", "InterestIncome_M", "InterestExpense_M",
        "WeightedAssetBeta_Num", "WeightedLiabBeta_Num",
        "NII_Base_M", "NII_Plus100_M", "NII_Plus200_M",
    ]
    summary = df.groupby(group_cols, as_index=False)[agg_cols].sum()

    # Core ALM Ratios & NIM (annualized %) and bps
    summary["AssetYieldPct"] = (summary["InterestIncome_M"] / summary["EarningAssets_M"]) * 100.0
    summary["FundingCostPct"] = (summary["InterestExpense_M"] / summary["InterestBearingLiab_M"]) * 100.0
    summary["NIM_Base_Pct"] = (summary["NII_Base_M"] / summary["EarningAssets_M"]) * 100.0
    summary["NIM_Plus100_Pct"] = (summary["NII_Plus100_M"] / summary["EarningAssets_M"]) * 100.0
    summary["NIM_Plus200_Pct"] = (summary["NII_Plus200_M"] / summary["EarningAssets_M"]) * 100.0

    summary["NIM_Base_Bps"] = summary["NIM_Base_Pct"] * 100.0
    summary["NIM_Plus100_Bps"] = summary["NIM_Plus100_Pct"] * 100.0
    summary["NIM_Plus200_Bps"] = summary["NIM_Plus200_Pct"] * 100.0

    summary["NIM_Delta_Plus100_Bps"] = summary["NIM_Plus100_Bps"] - summary["NIM_Base_Bps"]
    summary["NIM_Delta_Plus200_Bps"] = summary["NIM_Plus200_Bps"] - summary["NIM_Base_Bps"]
    summary["NII_Delta_Plus100_M"] = summary["NII_Plus100_M"] - summary["NII_Base_M"]
    summary["NII_Delta_Plus200_M"] = summary["NII_Plus200_M"] - summary["NII_Base_M"]

    summary["BlendedAssetBeta"] = summary["WeightedAssetBeta_Num"] / summary["EarningAssets_M"]
    summary["BlendedDepositBeta"] = summary["WeightedLiabBeta_Num"] / summary["InterestBearingLiab_M"]
    summary["NetRepricingGapBeta"] = (
        summary["WeightedAssetBeta_Num"] - summary["WeightedLiabBeta_Num"]
    ) / summary["EarningAssets_M"]

    summary["CASASharePct"] = (summary["RetailCASA_M"] / summary["InterestBearingLiab_M"]) * 100.0
    summary["WholesaleSharePct"] = (summary["WholesaleTerm_M"] / summary["InterestBearingLiab_M"]) * 100.0
    summary["LoanToDepositRatioPct"] = (summary["TotalLoans_M"] / summary["InterestBearingLiab_M"]) * 100.0

    # QoQ and YoY Bps Change per bank
    summary = summary.sort_values(["BankID", "QuarterIndex"]).reset_index(drop=True)
    summary["NIM_QoQ_Bps_Change"] = summary.groupby("BankID")["NIM_Base_Bps"].diff(1)
    summary["NIM_YoY_Bps_Change"] = summary.groupby("BankID")["NIM_Base_Bps"].diff(4)

    return summary


def compute_peer_group_shock_summary(bank_quarter_summary: pd.DataFrame, quarter_label: str = "2025-Q4") -> pd.DataFrame:
    """Compute Earning-Asset-weighted Peer Group NIM & Rate-Shock summary for a given quarter."""
    q_df = bank_quarter_summary[bank_quarter_summary["QuarterLabel"] == quarter_label].copy()
    agg = q_df.groupby("PeerGroup", as_index=False).agg(
        BankCount=("BankID", "nunique"),
        EarningAssets_M=("EarningAssets_M", "sum"),
        InterestBearingLiab_M=("InterestBearingLiab_M", "sum"),
        RetailCASA_M=("RetailCASA_M", "sum"),
        WholesaleTerm_M=("WholesaleTerm_M", "sum"),
        WeightedAssetBeta_Num=("WeightedAssetBeta_Num", "sum"),
        WeightedLiabBeta_Num=("WeightedLiabBeta_Num", "sum"),
        NII_Base_M=("NII_Base_M", "sum"),
        NII_Plus100_M=("NII_Plus100_M", "sum"),
        NII_Plus200_M=("NII_Plus200_M", "sum"),
    )
    agg["NIM_Base_Bps"] = (agg["NII_Base_M"] / agg["EarningAssets_M"]) * 10000.0
    agg["NIM_Plus100_Bps"] = (agg["NII_Plus100_M"] / agg["EarningAssets_M"]) * 10000.0
    agg["NIM_Plus200_Bps"] = (agg["NII_Plus200_M"] / agg["EarningAssets_M"]) * 10000.0
    agg["NIM_Delta_Plus100_Bps"] = agg["NIM_Plus100_Bps"] - agg["NIM_Base_Bps"]
    agg["NIM_Delta_Plus200_Bps"] = agg["NIM_Plus200_Bps"] - agg["NIM_Base_Bps"]
    agg["BlendedAssetBeta"] = agg["WeightedAssetBeta_Num"] / agg["EarningAssets_M"]
    agg["BlendedDepositBeta"] = agg["WeightedLiabBeta_Num"] / agg["InterestBearingLiab_M"]
    agg["CASASharePct"] = (agg["RetailCASA_M"] / agg["InterestBearingLiab_M"]) * 100.0
    return agg.sort_values("PeerGroup").reset_index(drop=True)


def compute_archetype_shock_summary(bank_quarter_summary: pd.DataFrame, quarter_label: str = "2025-Q4") -> pd.DataFrame:
    """Compute Funding Archetype NIM & Rate-Shock summary showing CASA expansion vs Wholesale compression."""
    q_df = bank_quarter_summary[bank_quarter_summary["QuarterLabel"] == quarter_label].copy()
    agg = q_df.groupby("FundingArchetype", as_index=False).agg(
        BankCount=("BankID", "nunique"),
        EarningAssets_M=("EarningAssets_M", "sum"),
        InterestBearingLiab_M=("InterestBearingLiab_M", "sum"),
        RetailCASA_M=("RetailCASA_M", "sum"),
        WholesaleTerm_M=("WholesaleTerm_M", "sum"),
        WeightedAssetBeta_Num=("WeightedAssetBeta_Num", "sum"),
        WeightedLiabBeta_Num=("WeightedLiabBeta_Num", "sum"),
        NII_Base_M=("NII_Base_M", "sum"),
        NII_Plus100_M=("NII_Plus100_M", "sum"),
        NII_Plus200_M=("NII_Plus200_M", "sum"),
    )
    agg["NIM_Base_Bps"] = (agg["NII_Base_M"] / agg["EarningAssets_M"]) * 10000.0
    agg["NIM_Plus100_Bps"] = (agg["NII_Plus100_M"] / agg["EarningAssets_M"]) * 10000.0
    agg["NIM_Plus200_Bps"] = (agg["NII_Plus200_M"] / agg["EarningAssets_M"]) * 10000.0
    agg["NIM_Delta_Plus100_Bps"] = agg["NIM_Plus100_Bps"] - agg["NIM_Base_Bps"]
    agg["NIM_Delta_Plus200_Bps"] = agg["NIM_Plus200_Bps"] - agg["NIM_Base_Bps"]
    agg["BlendedAssetBeta"] = agg["WeightedAssetBeta_Num"] / agg["EarningAssets_M"]
    agg["BlendedDepositBeta"] = agg["WeightedLiabBeta_Num"] / agg["InterestBearingLiab_M"]
    agg["CASASharePct"] = (agg["RetailCASA_M"] / agg["InterestBearingLiab_M"]) * 100.0
    return agg


def apply_rls_filter(
    df: pd.DataFrame,
    user_principal_name: str,
    dim_security_map: pd.DataFrame,
) -> pd.DataFrame:
    """Simulate Power BI Dynamic RLS: [TreasuryEmail] = USERPRINCIPALNAME() || [GroupCROEmail] = USERPRINCIPALNAME()."""
    normalized_upn = user_principal_name.strip().lower()
    sec = dim_security_map.copy()
    sec["_treasury"] = sec["TreasuryEmail"].astype(str).str.strip().str.lower()
    sec["_cro"] = sec["GroupCROEmail"].astype(str).str.strip().str.lower()

    allowed_peers = sec.loc[
        (sec["_treasury"] == normalized_upn) | (sec["_cro"] == normalized_upn),
        "PeerGroup",
    ].unique()

    if len(allowed_peers) == 0:
        return df.iloc[0:0].copy()

    return df[df["PeerGroup"].isin(allowed_peers)].copy()


def _resolve_tenor_shocks(
    asset_classes: pd.Series,
    scenario_cfg: dict[str, Any],
    tenor_key: str,
) -> np.ndarray:
    tenor_map = {
        "short": int(scenario_cfg["short_bps"]),
        "mid": int(scenario_cfg["mid_bps"]),
        "long": int(scenario_cfg["long_bps"]),
    }
    return np.array(
        [tenor_map[ASSET_CLASS_CURVE_SPECS[str(cls)][tenor_key]] for cls in asset_classes],
        dtype=float,
    )


def compute_basel_curve_shock_bank_frame(
    fact_call_reports: pd.DataFrame,
    dim_bank: pd.DataFrame,
    dim_quarter: pd.DataFrame,
    dim_asset_class: pd.DataFrame,
    quarter_label: str = "2025-Q4",
    scenario_name: str = "+200 bps Parallel",
) -> pd.DataFrame:
    """Compute bank-level NII, NIM & Economic Value of Equity (EVE) impacts under a Basel III curve scenario."""
    scenario_map = {s["scenario"]: s for s in BASEL_CURVE_SCENARIOS}
    if scenario_name not in scenario_map:
        raise ValueError(f"Unknown Basel III curve scenario: {scenario_name!r}")
    scenario_cfg = scenario_map[scenario_name]

    q_match = dim_quarter.loc[dim_quarter["QuarterLabel"] == quarter_label, "QuarterID"]
    if q_match.empty:
        raise ValueError(f"Unknown quarter label: {quarter_label!r}")
    quarter_id = int(q_match.iloc[0])

    q_fact = (
        fact_call_reports[fact_call_reports["QuarterID"] == quarter_id]
        .merge(dim_asset_class[["AssetClassID", "AssetClass", "BalanceSheetSide"]], on="AssetClassID", how="left")
        .merge(dim_bank[["BankID", "FDICCertID", "BankName", "FundingArchetype"]], on="BankID", how="left")
    )
    if q_fact.empty:
        raise ValueError(f"No Call Report rows found for quarter {quarter_label!r}.")

    nii_shock_bps = _resolve_tenor_shocks(q_fact["AssetClass"], scenario_cfg, "nii_tenor")
    eve_shock_bps = _resolve_tenor_shocks(q_fact["AssetClass"], scenario_cfg, "eve_tenor")
    durations = np.array(
        [float(ASSET_CLASS_CURVE_SPECS[str(cls)]["duration_years"]) for cls in q_fact["AssetClass"]],
        dtype=float,
    )

    is_asset = q_fact["BalanceSheetSide"] == "Asset"
    shock_pct = nii_shock_bps / 100.0
    shocked_rate_pct = np.clip(
        q_fact["BaseRatePct"].to_numpy(dtype=float)
        + q_fact["RepricingBeta"].to_numpy(dtype=float) * shock_pct,
        0.0,
        None,
    )
    bal = q_fact["AverageBalanceUSD_M"].to_numpy(dtype=float)
    sign = np.where(is_asset, 1.0, -1.0)

    q_fact["EarningAssets_M"] = np.where(is_asset, bal, 0.0)
    q_fact["InterestBearingLiab_M"] = np.where(~is_asset, bal, 0.0)
    q_fact["NII_Base_M"] = q_fact["SignedAnnualNIIUSD_M"].to_numpy(dtype=float)
    q_fact["NII_Shocked_M"] = bal * (shocked_rate_pct / 100.0) * sign

    # Modified duration PV sensitivity: Delta_PV = -Balance * D_mod * (Delta_r_bps / 10000)
    # Delta_EVE = Delta_PV_Assets - Delta_PV_Liabilities = sum(sign * Delta_PV_line)
    delta_pv_line = -bal * durations * (eve_shock_bps / 10000.0)
    q_fact["EVE_Delta_M"] = delta_pv_line * sign

    agg = q_fact.groupby(
        ["BankID", "FDICCertID", "BankName", "PeerGroup", "FundingArchetype"],
        as_index=False,
    ).agg(
        EarningAssets_M=("EarningAssets_M", "sum"),
        InterestBearingLiab_M=("InterestBearingLiab_M", "sum"),
        NII_Base_M=("NII_Base_M", "sum"),
        NII_Shocked_M=("NII_Shocked_M", "sum"),
        EVE_Delta_M=("EVE_Delta_M", "sum"),
    )
    agg["Scenario"] = scenario_name
    agg["NII_Delta_M"] = agg["NII_Shocked_M"] - agg["NII_Base_M"]
    agg["NIM_Base_Bps"] = (agg["NII_Base_M"] / agg["EarningAssets_M"]) * 10000.0
    agg["NIM_Shocked_Bps"] = (agg["NII_Shocked_M"] / agg["EarningAssets_M"]) * 10000.0
    agg["NIM_Delta_Bps"] = agg["NIM_Shocked_Bps"] - agg["NIM_Base_Bps"]
    agg["EVE_Base_M"] = (agg["EarningAssets_M"] - agg["InterestBearingLiab_M"]).clip(lower=1.0)
    agg["EVE_Delta_Pct"] = (agg["EVE_Delta_M"] / agg["EVE_Base_M"]) * 100.0
    return agg


def compute_basel_curve_shock_summary(
    fact_call_reports: pd.DataFrame,
    dim_bank: pd.DataFrame,
    dim_quarter: pd.DataFrame,
    dim_asset_class: pd.DataFrame,
    quarter_label: str = "2025-Q4",
) -> dict[str, Any]:
    """Compute Enterprise & Funding-Archetype NII, NIM and EVE deltas across all 4 Basel III curve shocks."""
    scenarios_out: list[dict[str, Any]] = []
    for cfg in BASEL_CURVE_SCENARIOS:
        bank_df = compute_basel_curve_shock_bank_frame(
            fact_call_reports=fact_call_reports,
            dim_bank=dim_bank,
            dim_quarter=dim_quarter,
            dim_asset_class=dim_asset_class,
            quarter_label=quarter_label,
            scenario_name=str(cfg["scenario"]),
        )
        ea = float(bank_df["EarningAssets_M"].sum())
        liab = float(bank_df["InterestBearingLiab_M"].sum())
        nii_base = float(bank_df["NII_Base_M"].sum())
        nii_shock = float(bank_df["NII_Shocked_M"].sum())
        nim_base = (nii_base / ea) * 10000.0
        nim_shock = (nii_shock / ea) * 10000.0
        eve_base = max(ea - liab, 1.0)
        eve_delta = float(bank_df["EVE_Delta_M"].sum())

        arch_df = bank_df.groupby("FundingArchetype", as_index=False).agg(
            BankCount=("BankID", "nunique"),
            EarningAssets_M=("EarningAssets_M", "sum"),
            InterestBearingLiab_M=("InterestBearingLiab_M", "sum"),
            NII_Base_M=("NII_Base_M", "sum"),
            NII_Shocked_M=("NII_Shocked_M", "sum"),
            EVE_Delta_M=("EVE_Delta_M", "sum"),
        )
        archetype_rows: list[dict[str, Any]] = []
        for _, row in arch_df.sort_values("FundingArchetype").iterrows():
            a_ea = float(row["EarningAssets_M"])
            a_liab = float(row["InterestBearingLiab_M"])
            a_nii_base = float(row["NII_Base_M"])
            a_nii_shock = float(row["NII_Shocked_M"])
            a_nim_base = (a_nii_base / a_ea) * 10000.0
            a_nim_shock = (a_nii_shock / a_ea) * 10000.0
            a_eve_base = max(a_ea - a_liab, 1.0)
            a_eve_delta = float(row["EVE_Delta_M"])
            archetype_rows.append(
                {
                    "funding_archetype": str(row["FundingArchetype"]),
                    "bank_count": int(row["BankCount"]),
                    "nii_base_m": round(a_nii_base, 2),
                    "nii_shocked_m": round(a_nii_shock, 2),
                    "nii_delta_m": round(a_nii_shock - a_nii_base, 2),
                    "nim_base_bps": round(a_nim_base, 2),
                    "nim_shocked_bps": round(a_nim_shock, 2),
                    "nim_delta_bps": round(a_nim_shock - a_nim_base, 2),
                    "eve_base_m": round(a_eve_base, 2),
                    "eve_delta_m": round(a_eve_delta, 2),
                    "eve_delta_pct": round((a_eve_delta / a_eve_base) * 100.0, 2),
                }
            )

        scenarios_out.append(
            {
                "scenario": str(cfg["scenario"]),
                "short_bps": int(cfg["short_bps"]),
                "mid_bps": int(cfg["mid_bps"]),
                "long_bps": int(cfg["long_bps"]),
                "description": str(cfg["description"]),
                "bank_count": int(bank_df["BankID"].nunique()),
                "enterprise": {
                    "earning_assets_usd_m": round(ea, 2),
                    "nii_base_m": round(nii_base, 2),
                    "nii_shocked_m": round(nii_shock, 2),
                    "nii_delta_m": round(nii_shock - nii_base, 2),
                    "nim_base_bps": round(nim_base, 2),
                    "nim_shocked_bps": round(nim_shock, 2),
                    "nim_delta_bps": round(nim_shock - nim_base, 2),
                    "eve_base_m": round(eve_base, 2),
                    "eve_delta_m": round(eve_delta, 2),
                    "eve_delta_pct": round((eve_delta / eve_base) * 100.0, 2),
                },
                "archetypes": archetype_rows,
            }
        )

    return {
        "quarter": quarter_label,
        "scenarios": scenarios_out,
    }
