"""Deterministic FDIC Call Report data loader & generator for the ALM Star Schema."""

from __future__ import annotations

from pathlib import Path
from typing import Tuple

import numpy as np
import pandas as pd

from bankkit.config import (
    ASSET_CLASSES,
    BANKS_PER_PEER,
    NUM_BANKS,
    PEER_GROUPS,
    QUARTERS,
    RAW_DATA_DIR,
    SECURITY_ROLES,
    SEED,
)

_REGION_NAME_PREFIXES: dict[str, tuple[str, ...]] = {
    "West": (
        "Pacific", "Cascade", "Sierra", "Golden State", "Columbia",
        "Bay Area", "Puget", "Sonoran", "Redwood", "Willamette",
        "Olympic", "Mojave", "Sequoia", "Coastal", "Rainier",
        "Klamath", "Catalina", "Tahoe", "Sacramento", "Oregon",
    ),
    "Northeast": (
        "Hudson", "Atlantic", "Beacon", "Liberty", "Chesapeake",
        "Keystone", "Berkshire", "Empire", "Harbor", "Delaware",
        "Potomac", "Allegheny", "Mohawk", "Plymouth", "Adirondack",
        "Granite", "Narragansett", "Champlain", "Penn", "Metro",
    ),
    "Midwest": (
        "Heartland", "Great Lakes", "Prairie", "Wabash", "Superior",
        "Cornbelt", "Badger", "Buckeye", "Hoosier", "Northstar",
        "Gateway", "Mississippi", "Ozark", "Huron", "Michigan",
        "Dakota", "Lincoln", "Illini", "Riverfront", "Centennial",
    ),
    "South": (
        "Sunbelt", "Piedmont", "Magnolia", "Lone Star", "Gulf Coast",
        "Blue Ridge", "Palmetto", "Peachtree", "Brazos", "Shenandoah",
        "Cumberland", "Bayou", "Cypress", "Trinity", "Carolina",
        "Savannah", "Cherokee", "Delta", "Live Oak", "Suwannee",
    ),
}

_BANK_SUFFIXES: tuple[str, ...] = (
    "National Bank",
    "Bancorp",
    "Commercial Bank",
    "Trust & Savings",
    "Community Bank",
)

_ARCHETYPE_COUNTS_BY_PEER: dict[str, list[str]] = {
    "West": ["Retail-CASA Core"] * 5 + ["Balanced Funding"] * 7 + ["Wholesale-Heavy"] * 8,
    "Northeast": ["Retail-CASA Core"] * 3 + ["Balanced Funding"] * 7 + ["Wholesale-Heavy"] * 10,
    "Midwest": ["Retail-CASA Core"] * 11 + ["Balanced Funding"] * 6 + ["Wholesale-Heavy"] * 3,
    "South": ["Retail-CASA Core"] * 9 + ["Balanced Funding"] * 7 + ["Wholesale-Heavy"] * 4,
}


def build_dim_quarter() -> pd.DataFrame:
    """Build the 16-quarter calendar & macro Fed Funds dimension table."""
    df = pd.DataFrame(QUARTERS)
    df["QuarterIndex"] = np.arange(1, len(df) + 1)
    df["QuarterStartDate"] = pd.to_datetime(
        df["Year"].astype(str) + "-" + ((df["QuarterNum"] - 1) * 3 + 1).astype(str).str.zfill(2) + "-01"
    ).dt.strftime("%Y-%m-%d")
    return df[
        ["QuarterID", "QuarterLabel", "Year", "QuarterNum", "QuarterIndex", "QuarterStartDate", "FedFundsPct"]
    ]


def build_dim_asset_class() -> pd.DataFrame:
    """Build the balance-sheet asset/liability dimension with FDIC schedule & repricing betas."""
    rows = [
        {
            "AssetClassID": spec.asset_class_id,
            "AssetClass": spec.name,
            "BalanceSheetSide": spec.balance_sheet_side,
            "FDICSchedule": spec.fdic_schedule,
            "RepricingBeta": spec.repricing_beta,
            "BaseSpreadPct": spec.base_spread_pct,
            "RateSensitivityBucket": spec.rate_sensitivity_bucket,
        }
        for spec in ASSET_CLASSES
    ]
    return pd.DataFrame(rows)


def build_dim_security_map() -> pd.DataFrame:
    """Build the 1:* RLS security dimension mapping PeerGroup to Treasury Heads and Group CRO."""
    return pd.DataFrame(SECURITY_ROLES)[
        ["SecurityID", "PeerGroup", "TreasuryEmail", "GroupCROEmail", "RoleTitle", "CRORoleTitle"]
    ]


def _build_dim_bank(rng: np.random.Generator) -> pd.DataFrame:
    """Build 80 regional banks evenly split across the 4 Regional Peer Groups."""
    rows: list[dict[str, object]] = []
    charter_types = ("National Bank", "State Member", "State Nonmember")
    bank_id = 1
    for peer_idx, peer in enumerate(PEER_GROUPS):
        prefixes = _REGION_NAME_PREFIXES[peer]
        archetypes = list(_ARCHETYPE_COUNTS_BY_PEER[peer])
        rng.shuffle(archetypes)
        for i in range(BANKS_PER_PEER):
            archetype = archetypes[i]
            # Base earning assets in $M, skewed across Community / Regional / Super-Regional tiers
            tier_roll = rng.random()
            if tier_roll < 0.45:
                base_ea = float(rng.uniform(450.0, 950.0))
                asset_tier = "Community (<$1B)"
            elif tier_roll < 0.85:
                base_ea = float(rng.uniform(1200.0, 8500.0))
                asset_tier = "Regional ($1B-$10B)"
            else:
                base_ea = float(rng.uniform(11000.0, 32000.0))
                asset_tier = "Super-Regional (>$10B)"

            suffix = _BANK_SUFFIXES[(bank_id - 1) % len(_BANK_SUFFIXES)]
            rows.append(
                {
                    "BankID": bank_id,
                    "FDICCertID": 10000 + peer_idx * 100 + (i + 1),
                    "BankName": f"{prefixes[i]} {suffix}",
                    "PeerGroup": peer,
                    "CharterType": charter_types[bank_id % len(charter_types)],
                    "AssetTier": asset_tier,
                    "FundingArchetype": archetype,
                    "BaseEarningAssetsUSD_M": round(base_ea, 2),
                }
            )
            bank_id += 1
    return pd.DataFrame(rows)


def _generate_synthetic_fact_rows(
    dim_bank: pd.DataFrame,
    dim_quarter: pd.DataFrame,
    dim_asset_class: pd.DataFrame,
    rng: np.random.Generator,
) -> pd.DataFrame:
    """Generate 16 quarterly Call Report snapshots for 80 banks x 5 balance-sheet classes."""
    # Target weights by FundingArchetype
    asset_weights_map = {
        "Retail-CASA Core": {"Commercial Loans": 0.52, "Mortgage Loans": 0.23, "Treasury Securities": 0.25},
        "Balanced Funding": {"Commercial Loans": 0.38, "Mortgage Loans": 0.37, "Treasury Securities": 0.25},
        "Wholesale-Heavy": {"Commercial Loans": 0.20, "Mortgage Loans": 0.58, "Treasury Securities": 0.22},
    }
    deposit_share_map = {
        "Retail-CASA Core": {"Retail CASA Deposits": 0.75, "Wholesale Term Deposits": 0.25, "liab_to_ea": 0.86},
        "Balanced Funding": {"Retail CASA Deposits": 0.52, "Wholesale Term Deposits": 0.48, "liab_to_ea": 0.90},
        "Wholesale-Heavy": {"Retail CASA Deposits": 0.22, "Wholesale Term Deposits": 0.78, "liab_to_ea": 0.94},
    }

    asset_spec_by_name = {row["AssetClass"]: row for _, row in dim_asset_class.iterrows()}
    records: list[dict[str, object]] = []
    fact_id = 1

    for _, bank in dim_bank.iterrows():
        bank_id = int(bank["BankID"])
        peer = str(bank["PeerGroup"])
        archetype = str(bank["FundingArchetype"])
        base_ea = float(bank["BaseEarningAssetsUSD_M"])

        # Bank-level idiosyncratic nuances
        bank_growth_q = float(rng.uniform(0.004, 0.014))
        bank_yield_alpha = float(rng.normal(0.0, 0.14))
        bank_cost_alpha = float(rng.normal(0.0, 0.08))
        bank_mix_jitter = float(rng.normal(0.0, 0.025))

        a_weights = asset_weights_map[archetype]
        d_config = deposit_share_map[archetype]

        for _, qtr in dim_quarter.iterrows():
            q_id = int(qtr["QuarterID"])
            q_idx = int(qtr["QuarterIndex"])
            fed_funds = float(qtr["FedFundsPct"])

            # Macro deposit migration: higher Fed Funds pulls ~4-6% CASA into Wholesale Term Deposits
            migration_shift = min(0.06, max(0.0, (fed_funds - 1.5) * 0.012))
            casa_share = np.clip(d_config["Retail CASA Deposits"] - migration_shift + bank_mix_jitter, 0.12, 0.85)
            wholesale_share = 1.0 - casa_share

            # Earning asset mix with tiny quarter-to-quarter drift
            comm_w = np.clip(a_weights["Commercial Loans"] + bank_mix_jitter, 0.12, 0.65)
            mort_w = np.clip(a_weights["Mortgage Loans"] - 0.5 * bank_mix_jitter, 0.15, 0.68)
            tsy_w = max(0.10, 1.0 - comm_w - mort_w)
            w_sum = comm_w + mort_w + tsy_w
            comm_w, mort_w, tsy_w = comm_w / w_sum, mort_w / w_sum, tsy_w / w_sum

            ea_q = base_ea * ((1.0 + bank_growth_q) ** (q_idx - 1)) * float(rng.normal(1.0, 0.008))
            liab_q = ea_q * d_config["liab_to_ea"] * float(rng.normal(1.0, 0.006))

            balances = {
                "Commercial Loans": ea_q * comm_w,
                "Mortgage Loans": ea_q * mort_w,
                "Treasury Securities": ea_q * tsy_w,
                "Retail CASA Deposits": liab_q * casa_share,
                "Wholesale Term Deposits": liab_q * wholesale_share,
            }

            # Historical yield / funding cost responds to Fed Funds delta vs 2022-Q1 baseline (0.50%)
            ff_delta = fed_funds - 0.50
            for class_name, bal_m in balances.items():
                spec = asset_spec_by_name[class_name]
                beta = float(spec["RepricingBeta"])
                spread = float(spec["BaseSpreadPct"])
                side = str(spec["BalanceSheetSide"])

                if side == "Asset":
                    # Fixed-rate mortgages carry legacy coupon base + lagged beta pass-through
                    base_anchor = 3.20 if class_name == "Commercial Loans" else (3.85 if class_name == "Mortgage Loans" else 1.85)
                    rate_pct = max(0.50, base_anchor + beta * ff_delta + bank_yield_alpha + float(rng.normal(0.0, 0.04)))
                    annualized_interest_m = bal_m * (rate_pct / 100.0)
                    signed_annual_nii_m = annualized_interest_m
                else:
                    base_anchor = 0.20 if class_name == "Retail CASA Deposits" else 0.75
                    rate_pct = max(0.05, base_anchor + beta * ff_delta + bank_cost_alpha + float(rng.normal(0.0, 0.03)))
                    annualized_interest_m = bal_m * (rate_pct / 100.0)
                    signed_annual_nii_m = -annualized_interest_m

                records.append(
                    {
                        "CallReportLineID": fact_id,
                        "BankID": bank_id,
                        "QuarterID": q_id,
                        "AssetClassID": int(spec["AssetClassID"]),
                        "PeerGroup": peer,
                        "AverageBalanceUSD_M": round(float(bal_m), 4),
                        "BaseRatePct": round(float(rate_pct), 4),
                        "RepricingBeta": round(beta, 4),
                        "AnnualizedInterestFlowUSD_M": round(float(annualized_interest_m), 4),
                        "QuarterlyInterestFlowUSD_M": round(float(annualized_interest_m / 4.0), 4),
                        "SignedAnnualNIIUSD_M": round(float(signed_annual_nii_m), 4),
                        "SignedQuarterlyNIIUSD_M": round(float(signed_annual_nii_m / 4.0), 4),
                    }
                )
                fact_id += 1

    return pd.DataFrame(records)


def _load_raw_csvs(raw_files: list[Path]) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Load pre-supplied FDIC Call Report CSV(s) from data/raw/ into Star Schema tables."""
    frames = [pd.read_csv(f) for f in sorted(raw_files)]
    raw_df = pd.concat(frames, ignore_index=True)

    required_cols = {
        "BankID", "FDICCertID", "BankName", "PeerGroup", "QuarterID",
        "AssetClass", "AverageBalanceUSD_M", "BaseRatePct",
    }
    missing = required_cols - set(raw_df.columns)
    if missing:
        raise ValueError(f"Raw FDIC CSV missing required columns: {sorted(missing)}")

    dim_quarter = build_dim_quarter()
    dim_asset_class = build_dim_asset_class()
    dim_security_map = build_dim_security_map()

    bank_cols = [c for c in ["BankID", "FDICCertID", "BankName", "PeerGroup", "CharterType", "AssetTier", "FundingArchetype"] if c in raw_df.columns]
    dim_bank = raw_df[bank_cols].drop_duplicates(subset=["BankID"]).sort_values("BankID").reset_index(drop=True)
    if "CharterType" not in dim_bank.columns:
        dim_bank["CharterType"] = "National Bank"
    if "AssetTier" not in dim_bank.columns:
        dim_bank["AssetTier"] = "Regional ($1B-$10B)"
    if "FundingArchetype" not in dim_bank.columns:
        dim_bank["FundingArchetype"] = "Balanced Funding"

    merged = raw_df.merge(
        dim_asset_class[["AssetClassID", "AssetClass", "BalanceSheetSide", "RepricingBeta"]],
        on="AssetClass",
        how="left",
        suffixes=("", "_dim"),
    )
    if merged["AssetClassID"].isna().any():
        unknown = merged.loc[merged["AssetClassID"].isna(), "AssetClass"].unique().tolist()
        raise ValueError(f"Unrecognized AssetClass values in raw CSV: {unknown}")

    beta_col = "RepricingBeta" if "RepricingBeta" in merged.columns else "RepricingBeta_dim"
    merged["RepricingBeta"] = merged[beta_col].astype(float)
    merged["AnnualizedInterestFlowUSD_M"] = merged["AverageBalanceUSD_M"] * (merged["BaseRatePct"] / 100.0)
    merged["QuarterlyInterestFlowUSD_M"] = merged["AnnualizedInterestFlowUSD_M"] / 4.0
    sign = np.where(merged["BalanceSheetSide"] == "Asset", 1.0, -1.0)
    merged["SignedAnnualNIIUSD_M"] = merged["AnnualizedInterestFlowUSD_M"] * sign
    merged["SignedQuarterlyNIIUSD_M"] = merged["QuarterlyInterestFlowUSD_M"] * sign
    merged["CallReportLineID"] = np.arange(1, len(merged) + 1)

    fact_cols = [
        "CallReportLineID", "BankID", "QuarterID", "AssetClassID", "PeerGroup",
        "AverageBalanceUSD_M", "BaseRatePct", "RepricingBeta",
        "AnnualizedInterestFlowUSD_M", "QuarterlyInterestFlowUSD_M",
        "SignedAnnualNIIUSD_M", "SignedQuarterlyNIIUSD_M",
    ]
    fact_call_reports = merged[fact_cols].copy()
    return fact_call_reports, dim_bank, dim_quarter, dim_asset_class, dim_security_map


def load_or_generate_call_reports(
    raw_dir: Path = RAW_DATA_DIR,
    seed: int = SEED,
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, str]:
    """Auto-load FDIC Call Report CSVs from data/raw/ if present, else generate deterministic dataset."""
    raw_files = list(raw_dir.glob("*.csv")) if raw_dir.exists() else []
    if raw_files:
        fact, d_bank, d_qtr, d_asset, d_sec = _load_raw_csvs(raw_files)
        return fact, d_bank, d_qtr, d_asset, d_sec, f"raw_csv:{','.join(f.name for f in sorted(raw_files))}"

    rng = np.random.default_rng(seed)
    dim_quarter = build_dim_quarter()
    dim_asset_class = build_dim_asset_class()
    dim_security_map = build_dim_security_map()
    dim_bank = _build_dim_bank(rng)
    fact_call_reports = _generate_synthetic_fact_rows(dim_bank, dim_quarter, dim_asset_class, rng)

    if len(dim_bank) != NUM_BANKS:
        raise RuntimeError(f"Expected {NUM_BANKS} banks, got {len(dim_bank)}")

    return fact_call_reports, dim_bank, dim_quarter, dim_asset_class, dim_security_map, "synthetic_seed_42"
