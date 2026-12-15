"""FastAPI Rate-Shock & Dynamic RLS Microservice for Banking ALM Cockpit."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from bankkit.alm_math import (
    apply_rls_filter,
    compute_bank_quarter_alm_summary,
    compute_shock_interest_flow,
)
from bankkit.generator import load_or_generate_call_reports


class HealthResponse(BaseModel):
    status: str
    service: str
    version: str
    source_mode: str
    latest_quarter: str
    banks_loaded: int
    fact_rows: int


class EnterpriseSummary(BaseModel):
    earning_assets_usd_m: float
    interest_bearing_liab_usd_m: float
    nii_base_usd_m: float
    nii_shocked_usd_m: float
    nim_base_bps: float
    nim_shocked_bps: float
    nim_delta_bps: float
    blended_deposit_beta: float
    casa_share_pct: float
    banks_compressing: int
    banks_expanding: int


class PeerGroupSummary(BaseModel):
    peer_group: str
    bank_count: int
    casa_share_pct: float
    blended_deposit_beta: float
    nim_base_bps: float
    nim_shocked_bps: float
    nim_delta_bps: float


class FundingArchetypeSummary(BaseModel):
    funding_archetype: str
    bank_count: int
    casa_share_pct: float
    blended_deposit_beta: float
    nim_base_bps: float
    nim_shocked_bps: float
    nim_delta_bps: float


class SummaryResponse(BaseModel):
    quarter: str
    shock_bps: int
    enterprise: EnterpriseSummary
    peer_groups: list[PeerGroupSummary]
    funding_archetypes: list[FundingArchetypeSummary]


class BankRLSItem(BaseModel):
    bank_id: int
    fdic_cert_id: int
    bank_name: str
    peer_group: str
    funding_archetype: str
    earning_assets_usd_m: float
    casa_share_pct: float
    blended_deposit_beta: float
    nim_base_bps: float
    nim_shocked_bps: float
    nim_delta_bps: float


class RLSResponse(BaseModel):
    principal_email: str
    quarter: str
    shock_bps: int
    visible_peer_groups: list[str]
    visible_bank_count: int
    portfolio_nim_base_bps: float
    portfolio_nim_shocked_bps: float
    portfolio_nim_delta_bps: float
    banks: list[BankRLSItem]


class ShockSimulateRequest(BaseModel):
    quarter: str = Field(default="2025-Q4", description="Reporting quarter label (e.g. 2025-Q4)")
    shock_bps: int = Field(default=200, ge=-500, le=500, description="Parallel rate shock in bps")
    casa_beta: float = Field(default=0.25, ge=0.0, le=1.5, description="Custom Retail CASA repricing beta")
    wholesale_beta: float = Field(default=0.75, ge=0.0, le=1.5, description="Custom Wholesale Term repricing beta")
    casa_shift_pp: float = Field(
        default=0.0,
        ge=-40.0,
        le=40.0,
        description="Optional liability mix shift (+pp into Retail CASA from Wholesale Term)",
    )
    manager_email: str | None = Field(default=None, description="Optional USERPRINCIPALNAME() RLS filter")


class ShockSimulateResponse(BaseModel):
    quarter: str
    shock_bps: int
    casa_beta: float
    wholesale_beta: float
    casa_shift_pp: float
    scoped_peer_groups: list[str]
    bank_count: int
    baseline_nim_bps: float
    baseline_shocked_nim_bps: float
    baseline_nim_delta_bps: float
    simulated_nim_shocked_bps: float
    simulated_nim_delta_bps: float
    simulated_blended_deposit_beta: float
    simulated_casa_share_pct: float
    delta_vs_baseline_shock_bps: float
    archetypes: list[FundingArchetypeSummary]


@lru_cache(maxsize=1)
def _load_state() -> dict[str, Any]:
    fact, dim_bank, dim_quarter, dim_asset_class, dim_security_map, source_mode = load_or_generate_call_reports()
    summary = compute_bank_quarter_alm_summary(
        fact_call_reports=fact,
        dim_bank=dim_bank,
        dim_quarter=dim_quarter,
        dim_asset_class=dim_asset_class,
    )
    latest_quarter = str(dim_quarter.sort_values("QuarterIndex").iloc[-1]["QuarterLabel"])
    return {
        "fact": fact,
        "dim_bank": dim_bank,
        "dim_quarter": dim_quarter,
        "dim_asset_class": dim_asset_class,
        "dim_security_map": dim_security_map,
        "summary": summary,
        "source_mode": source_mode,
        "latest_quarter": latest_quarter,
    }


def _resolve_quarter_id(dim_quarter: pd.DataFrame, quarter_label: str) -> int:
    match = dim_quarter.loc[dim_quarter["QuarterLabel"] == quarter_label, "QuarterID"]
    if match.empty:
        valid = dim_quarter.sort_values("QuarterIndex")["QuarterLabel"].tolist()
        raise HTTPException(status_code=404, detail=f"Unknown quarter '{quarter_label}'. Valid: {valid}")
    return int(match.iloc[0])


def _compute_custom_shock_bank_frame(
    fact_df: pd.DataFrame,
    dim_asset_class: pd.DataFrame,
    summary_q: pd.DataFrame,
    quarter_id: int,
    shock_bps: int,
    casa_beta: float | None = None,
    wholesale_beta: float | None = None,
    casa_shift_pp: float = 0.0,
) -> pd.DataFrame:
    q_fact = fact_df[fact_df["QuarterID"] == quarter_id].merge(
        dim_asset_class[["AssetClassID", "AssetClass", "BalanceSheetSide"]],
        on="AssetClassID",
        how="left",
    )

    if casa_beta is not None:
        q_fact.loc[q_fact["AssetClass"] == "Retail CASA Deposits", "RepricingBeta"] = float(casa_beta)
    if wholesale_beta is not None:
        q_fact.loc[q_fact["AssetClass"] == "Wholesale Term Deposits", "RepricingBeta"] = float(wholesale_beta)

    if casa_shift_pp != 0.0:
        shift_frac = casa_shift_pp / 100.0
        liab_totals = (
            q_fact[q_fact["BalanceSheetSide"] == "Liability"]
            .groupby("BankID")["AverageBalanceUSD_M"]
            .sum()
        )
        for bank_id, total_liab in liab_totals.items():
            delta_m = total_liab * shift_frac
            casa_mask = (q_fact["BankID"] == bank_id) & (q_fact["AssetClass"] == "Retail CASA Deposits")
            whol_mask = (q_fact["BankID"] == bank_id) & (q_fact["AssetClass"] == "Wholesale Term Deposits")
            orig_casa = float(q_fact.loc[casa_mask, "AverageBalanceUSD_M"].iloc[0])
            orig_whol = float(q_fact.loc[whol_mask, "AverageBalanceUSD_M"].iloc[0])
            new_casa = float(np.clip(orig_casa + delta_m, 0.0, total_liab))
            new_whol = max(0.0, total_liab - new_casa)
            q_fact.loc[casa_mask, "AverageBalanceUSD_M"] = new_casa
            q_fact.loc[whol_mask, "AverageBalanceUSD_M"] = new_whol
            # Adjust base signed NII proportionally to shifted balances
            if orig_casa > 0:
                q_fact.loc[casa_mask, "SignedAnnualNIIUSD_M"] *= new_casa / orig_casa
            if orig_whol > 0:
                q_fact.loc[whol_mask, "SignedAnnualNIIUSD_M"] *= new_whol / orig_whol

    q_fact["NII_Shocked_M"] = compute_shock_interest_flow(
        q_fact["AverageBalanceUSD_M"],
        q_fact["BaseRatePct"],
        q_fact["RepricingBeta"],
        q_fact["BalanceSheetSide"],
        int(shock_bps),
    )
    q_fact["WeightedLiabBeta_Num"] = np.where(
        q_fact["BalanceSheetSide"] == "Liability",
        q_fact["AverageBalanceUSD_M"] * q_fact["RepricingBeta"],
        0.0,
    )
    q_fact["RetailCASA_M"] = np.where(
        q_fact["AssetClass"] == "Retail CASA Deposits",
        q_fact["AverageBalanceUSD_M"],
        0.0,
    )
    q_fact["InterestBearingLiab_M"] = np.where(
        q_fact["BalanceSheetSide"] == "Liability",
        q_fact["AverageBalanceUSD_M"],
        0.0,
    )

    agg = q_fact.groupby("BankID", as_index=False).agg(
        NII_Shocked_M=("NII_Shocked_M", "sum"),
        Sim_WeightedLiabBeta_Num=("WeightedLiabBeta_Num", "sum"),
        Sim_RetailCASA_M=("RetailCASA_M", "sum"),
        Sim_InterestBearingLiab_M=("InterestBearingLiab_M", "sum"),
    )
    merged = summary_q.merge(agg, on="BankID", how="inner")
    merged["NIM_Shocked_Bps"] = (merged["NII_Shocked_M"] / merged["EarningAssets_M"]) * 10000.0
    merged["NIM_Delta_Shocked_Bps"] = merged["NIM_Shocked_Bps"] - merged["NIM_Base_Bps"]
    merged["Sim_BlendedDepositBeta"] = merged["Sim_WeightedLiabBeta_Num"] / merged["Sim_InterestBearingLiab_M"]
    merged["Sim_CASASharePct"] = (merged["Sim_RetailCASA_M"] / merged["Sim_InterestBearingLiab_M"]) * 100.0
    return merged


def _build_group_summaries(df: pd.DataFrame, group_col: str) -> list[dict[str, Any]]:
    grouped = df.groupby(group_col, as_index=False).agg(
        bank_count=("BankID", "nunique"),
        EarningAssets_M=("EarningAssets_M", "sum"),
        Sim_InterestBearingLiab_M=("Sim_InterestBearingLiab_M", "sum"),
        Sim_RetailCASA_M=("Sim_RetailCASA_M", "sum"),
        Sim_WeightedLiabBeta_Num=("Sim_WeightedLiabBeta_Num", "sum"),
        NII_Base_M=("NII_Base_M", "sum"),
        NII_Shocked_M=("NII_Shocked_M", "sum"),
    )
    rows: list[dict[str, Any]] = []
    for _, r in grouped.sort_values(group_col).iterrows():
        ea = float(r["EarningAssets_M"])
        liab = float(r["Sim_InterestBearingLiab_M"])
        nim_base = (float(r["NII_Base_M"]) / ea) * 10000.0
        nim_shock = (float(r["NII_Shocked_M"]) / ea) * 10000.0
        rows.append(
            {
                group_col: str(r[group_col]),
                "bank_count": int(r["bank_count"]),
                "casa_share_pct": round((float(r["Sim_RetailCASA_M"]) / liab) * 100.0, 2),
                "blended_deposit_beta": round(float(r["Sim_WeightedLiabBeta_Num"]) / liab, 4),
                "nim_base_bps": round(nim_base, 2),
                "nim_shocked_bps": round(nim_shock, 2),
                "nim_delta_bps": round(nim_shock - nim_base, 2),
            }
        )
    return rows


app = FastAPI(
    title="Banking Treasury NIM, Rate-Shock & Dynamic RLS API",
    description="REST microservice exposing FDIC Call Report ALM rate-shock simulations and USERPRINCIPALNAME() RLS enforcement.",
    version="2.0.0",
)


@app.get("/health", response_model=HealthResponse, tags=["Operations"])
def get_health() -> HealthResponse:
    """Service health & warehouse readiness probe."""
    state = _load_state()
    return HealthResponse(
        status="ok",
        service="banking-nim-alm-rls-api",
        version="2.0.0",
        source_mode=state["source_mode"],
        latest_quarter=state["latest_quarter"],
        banks_loaded=int(len(state["dim_bank"])),
        fact_rows=int(len(state["fact"])),
    )


@app.get("/summary", response_model=SummaryResponse, tags=["ALM Analytics"])
def get_summary(
    quarter: str = Query(default="2025-Q4", description="Reporting quarter label"),
    shock_bps: int = Query(default=200, ge=-500, le=500, description="Parallel rate shock in bps"),
) -> SummaryResponse:
    """Return Enterprise, Peer Group & Funding Archetype NIM shock deltas for a given quarter."""
    state = _load_state()
    quarter_id = _resolve_quarter_id(state["dim_quarter"], quarter)
    summary_q = state["summary"][state["summary"]["QuarterLabel"] == quarter].copy()
    bank_df = _compute_custom_shock_bank_frame(
        state["fact"], state["dim_asset_class"], summary_q, quarter_id=quarter_id, shock_bps=shock_bps
    )

    total_ea = float(bank_df["EarningAssets_M"].sum())
    total_liab = float(bank_df["Sim_InterestBearingLiab_M"].sum())
    nii_base = float(bank_df["NII_Base_M"].sum())
    nii_shocked = float(bank_df["NII_Shocked_M"].sum())
    nim_base_bps = (nii_base / total_ea) * 10000.0
    nim_shocked_bps = (nii_shocked / total_ea) * 10000.0

    peer_rows = _build_group_summaries(bank_df, "PeerGroup")
    arch_rows = _build_group_summaries(bank_df, "FundingArchetype")

    return SummaryResponse(
        quarter=quarter,
        shock_bps=shock_bps,
        enterprise=EnterpriseSummary(
            earning_assets_usd_m=round(total_ea, 2),
            interest_bearing_liab_usd_m=round(total_liab, 2),
            nii_base_usd_m=round(nii_base, 2),
            nii_shocked_usd_m=round(nii_shocked, 2),
            nim_base_bps=round(nim_base_bps, 2),
            nim_shocked_bps=round(nim_shocked_bps, 2),
            nim_delta_bps=round(nim_shocked_bps - nim_base_bps, 2),
            blended_deposit_beta=round(float(bank_df["Sim_WeightedLiabBeta_Num"].sum() / total_liab), 4),
            casa_share_pct=round(float(bank_df["Sim_RetailCASA_M"].sum() / total_liab * 100.0), 2),
            banks_compressing=int((bank_df["NIM_Delta_Shocked_Bps"] < 0).sum()),
            banks_expanding=int((bank_df["NIM_Delta_Shocked_Bps"] > 0).sum()),
        ),
        peer_groups=[
            PeerGroupSummary(
                peer_group=row["PeerGroup"],
                bank_count=row["bank_count"],
                casa_share_pct=row["casa_share_pct"],
                blended_deposit_beta=row["blended_deposit_beta"],
                nim_base_bps=row["nim_base_bps"],
                nim_shocked_bps=row["nim_shocked_bps"],
                nim_delta_bps=row["nim_delta_bps"],
            )
            for row in peer_rows
        ],
        funding_archetypes=[
            FundingArchetypeSummary(
                funding_archetype=row["FundingArchetype"],
                bank_count=row["bank_count"],
                casa_share_pct=row["casa_share_pct"],
                blended_deposit_beta=row["blended_deposit_beta"],
                nim_base_bps=row["nim_base_bps"],
                nim_shocked_bps=row["nim_shocked_bps"],
                nim_delta_bps=row["nim_delta_bps"],
            )
            for row in arch_rows
        ],
    )


@app.get("/rls/{manager_email}", response_model=RLSResponse, tags=["Dynamic RLS"])
def get_rls_portfolio(
    manager_email: str,
    shock_bps: int = Query(default=100, ge=-500, le=500, description="Parallel rate shock in bps"),
    quarter: str = Query(default="2025-Q4", description="Reporting quarter label"),
) -> RLSResponse:
    """Enforce Power BI-equivalent USERPRINCIPALNAME() RLS returning only authorized peer-group banks."""
    state = _load_state()
    quarter_id = _resolve_quarter_id(state["dim_quarter"], quarter)
    summary_q = state["summary"][state["summary"]["QuarterLabel"] == quarter].copy()
    rls_summary = apply_rls_filter(summary_q, manager_email, state["dim_security_map"])

    if rls_summary.empty:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown or unauthorized principal '{manager_email}' under Treasury_Dynamic_RLS.",
        )

    rls_fact = apply_rls_filter(state["fact"], manager_email, state["dim_security_map"])
    bank_df = _compute_custom_shock_bank_frame(
        rls_fact, state["dim_asset_class"], rls_summary, quarter_id=quarter_id, shock_bps=shock_bps
    ).sort_values(["PeerGroup", "BankID"])

    total_ea = float(bank_df["EarningAssets_M"].sum())
    port_nim_base = (float(bank_df["NII_Base_M"].sum()) / total_ea) * 10000.0
    port_nim_shock = (float(bank_df["NII_Shocked_M"].sum()) / total_ea) * 10000.0

    banks = [
        BankRLSItem(
            bank_id=int(r["BankID"]),
            fdic_cert_id=int(r["FDICCertID"]),
            bank_name=str(r["BankName"]),
            peer_group=str(r["PeerGroup"]),
            funding_archetype=str(r["FundingArchetype"]),
            earning_assets_usd_m=round(float(r["EarningAssets_M"]), 2),
            casa_share_pct=round(float(r["Sim_CASASharePct"]), 2),
            blended_deposit_beta=round(float(r["Sim_BlendedDepositBeta"]), 4),
            nim_base_bps=round(float(r["NIM_Base_Bps"]), 2),
            nim_shocked_bps=round(float(r["NIM_Shocked_Bps"]), 2),
            nim_delta_bps=round(float(r["NIM_Delta_Shocked_Bps"]), 2),
        )
        for _, r in bank_df.iterrows()
    ]

    return RLSResponse(
        principal_email=manager_email.strip().lower(),
        quarter=quarter,
        shock_bps=shock_bps,
        visible_peer_groups=sorted(bank_df["PeerGroup"].unique().tolist()),
        visible_bank_count=len(banks),
        portfolio_nim_base_bps=round(port_nim_base, 2),
        portfolio_nim_shocked_bps=round(port_nim_shock, 2),
        portfolio_nim_delta_bps=round(port_nim_shock - port_nim_base, 2),
        banks=banks,
    )


@app.post("/shock/simulate", response_model=ShockSimulateResponse, tags=["What-If Simulation"])
def simulate_custom_deposit_beta_shock(payload: ShockSimulateRequest) -> ShockSimulateResponse:
    """Run custom CASA vs Wholesale deposit-beta and mix-shift rate-shock what-if simulation."""
    state = _load_state()
    quarter_id = _resolve_quarter_id(state["dim_quarter"], payload.quarter)
    summary_q = state["summary"][state["summary"]["QuarterLabel"] == payload.quarter].copy()
    fact_scope = state["fact"]

    if payload.manager_email:
        summary_q = apply_rls_filter(summary_q, payload.manager_email, state["dim_security_map"])
        fact_scope = apply_rls_filter(fact_scope, payload.manager_email, state["dim_security_map"])
        if summary_q.empty:
            raise HTTPException(
                status_code=404,
                detail=f"Unknown or unauthorized principal '{payload.manager_email}' under Treasury_Dynamic_RLS.",
            )

    baseline_df = _compute_custom_shock_bank_frame(
        fact_scope, state["dim_asset_class"], summary_q, quarter_id=quarter_id, shock_bps=payload.shock_bps
    )
    sim_df = _compute_custom_shock_bank_frame(
        fact_scope,
        state["dim_asset_class"],
        summary_q,
        quarter_id=quarter_id,
        shock_bps=payload.shock_bps,
        casa_beta=payload.casa_beta,
        wholesale_beta=payload.wholesale_beta,
        casa_shift_pp=payload.casa_shift_pp,
    )

    ea_base = float(baseline_df["EarningAssets_M"].sum())
    base_nim_bps = (float(baseline_df["NII_Base_M"].sum()) / ea_base) * 10000.0
    base_shock_nim_bps = (float(baseline_df["NII_Shocked_M"].sum()) / ea_base) * 10000.0
    base_delta = base_shock_nim_bps - base_nim_bps

    ea_sim = float(sim_df["EarningAssets_M"].sum())
    liab_sim = float(sim_df["Sim_InterestBearingLiab_M"].sum())
    sim_shock_nim_bps = (float(sim_df["NII_Shocked_M"].sum()) / ea_sim) * 10000.0
    sim_delta = sim_shock_nim_bps - base_nim_bps

    arch_rows = _build_group_summaries(sim_df, "FundingArchetype")
    return ShockSimulateResponse(
        quarter=payload.quarter,
        shock_bps=payload.shock_bps,
        casa_beta=payload.casa_beta,
        wholesale_beta=payload.wholesale_beta,
        casa_shift_pp=payload.casa_shift_pp,
        scoped_peer_groups=sorted(sim_df["PeerGroup"].unique().tolist()),
        bank_count=int(sim_df["BankID"].nunique()),
        baseline_nim_bps=round(base_nim_bps, 2),
        baseline_shocked_nim_bps=round(base_shock_nim_bps, 2),
        baseline_nim_delta_bps=round(base_delta, 2),
        simulated_nim_shocked_bps=round(sim_shock_nim_bps, 2),
        simulated_nim_delta_bps=round(sim_delta, 2),
        simulated_blended_deposit_beta=round(float(sim_df["Sim_WeightedLiabBeta_Num"].sum() / liab_sim), 4),
        simulated_casa_share_pct=round(float(sim_df["Sim_RetailCASA_M"].sum() / liab_sim * 100.0), 2),
        delta_vs_baseline_shock_bps=round(sim_delta - base_delta, 2),
        archetypes=[
            FundingArchetypeSummary(
                funding_archetype=row["FundingArchetype"],
                bank_count=row["bank_count"],
                casa_share_pct=row["casa_share_pct"],
                blended_deposit_beta=row["blended_deposit_beta"],
                nim_base_bps=row["nim_base_bps"],
                nim_shocked_bps=row["nim_shocked_bps"],
                nim_delta_bps=row["nim_delta_bps"],
            )
            for row in arch_rows
        ],
    )
