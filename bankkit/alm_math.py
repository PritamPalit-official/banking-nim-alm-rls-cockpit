"""ALM Balance Sheet, Deposit Beta Rate-Shock & Dynamic RLS calculation engine."""

from __future__ import annotations

import numpy as np
import pandas as pd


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
