"""RLS-scoped Multi-Scenario Stress Matrix & Printable ALCO Board Pack."""

from __future__ import annotations

import html
from typing import Any

import pandas as pd

from bankkit.alm_math import compute_basel_curve_shock_summary, compute_shock_interest_flow


def build_rls_stress_matrix(
    rls_fact: pd.DataFrame,
    rls_summary_q: pd.DataFrame,
    dim_bank: pd.DataFrame,
    dim_quarter: pd.DataFrame,
    dim_asset_class: pd.DataFrame,
    quarter_label: str,
    parallel_shocks_bps: tuple[int, ...] = (-100, 100, 300),
) -> pd.DataFrame:
    """Compute portfolio NII & NIM deltas across parallel and Basel III twist shocks under active RLS."""
    if rls_fact.empty or rls_summary_q.empty:
        return pd.DataFrame()

    q_id = int(dim_quarter.loc[dim_quarter["QuarterLabel"] == quarter_label, "QuarterID"].iloc[0])
    raw_fact = rls_fact[rls_fact["QuarterID"] == q_id].drop(
        columns=[c for c in ("AssetClass", "BalanceSheetSide") if c in rls_fact.columns]
    )
    merged = raw_fact.merge(
        dim_asset_class[["AssetClassID", "AssetClass", "BalanceSheetSide"]],
        on="AssetClassID",
        how="left",
    )

    total_ea = float(rls_summary_q["EarningAssets_M"].sum())
    nii_base = float(rls_summary_q["NII_Base_M"].sum())
    nim_base_bps = (nii_base / total_ea) * 10000.0 if total_ea else 0.0

    rows: list[dict[str, Any]] = []
    for bps in parallel_shocks_bps:
        shocked_nii = float(
            compute_shock_interest_flow(
                merged["AverageBalanceUSD_M"],
                merged["BaseRatePct"],
                merged["RepricingBeta"],
                merged["BalanceSheetSide"],
                int(bps),
            ).sum()
        )
        shocked_nim_bps = (shocked_nii / total_ea) * 10000.0 if total_ea else 0.0
        rows.append(
            {
                "Scenario": f"{bps:+d} bps Parallel",
                "Scenario_Type": "Parallel Rate Shock",
                "Base_NII_M": round(nii_base, 2),
                "Shocked_NII_M": round(shocked_nii, 2),
                "NII_Delta_M": round(shocked_nii - nii_base, 2),
                "NIM_Base_Bps": round(nim_base_bps, 2),
                "NIM_Shocked_Bps": round(shocked_nim_bps, 2),
                "NIM_Delta_Bps": round(shocked_nim_bps - nim_base_bps, 2),
            }
        )

    basel_summary = compute_basel_curve_shock_summary(
        fact_call_reports=raw_fact,
        dim_bank=dim_bank,
        dim_quarter=dim_quarter,
        dim_asset_class=dim_asset_class,
        quarter_label=quarter_label,
    )
    for item in basel_summary.get("scenarios", []):
        ent = item["enterprise"]
        rows.append(
            {
                "Scenario": str(item["scenario"]),
                "Scenario_Type": "Basel III Curve Shock",
                "Base_NII_M": round(float(ent["nii_base_m"]), 2),
                "Shocked_NII_M": round(float(ent["nii_shocked_m"]), 2),
                "NII_Delta_M": round(float(ent["nii_delta_m"]), 2),
                "NIM_Base_Bps": round(float(ent["nim_base_bps"]), 2),
                "NIM_Shocked_Bps": round(float(ent["nim_shocked_bps"]), 2),
                "NIM_Delta_Bps": round(float(ent["nim_delta_bps"]), 2),
            }
        )

    return pd.DataFrame(rows)


def compute_custom_beta_sensitivity(
    rls_fact_q: pd.DataFrame,
    rls_summary_q: pd.DataFrame,
    beta_overrides: pd.DataFrame,
    shock_bps: int,
) -> dict[str, float]:
    """Recompute portfolio NIM impact using analyst-edited repricing beta overrides."""
    if rls_fact_q.empty or rls_summary_q.empty:
        return {"baseline_nim_delta_bps": 0.0, "stressed_nim_delta_bps": 0.0, "spread_impact_bps": 0.0}

    beta_map = dict(
        zip(
            beta_overrides["AssetClass"].astype(str),
            pd.to_numeric(beta_overrides["Custom_Beta"], errors="coerce").fillna(0.5).clip(0.0, 1.5),
        )
    )
    total_ea = float(rls_summary_q["EarningAssets_M"].sum())
    nii_base = float(rls_summary_q["NII_Base_M"].sum())

    base_shock_nii = float(
        compute_shock_interest_flow(
            rls_fact_q["AverageBalanceUSD_M"],
            rls_fact_q["BaseRatePct"],
            rls_fact_q["RepricingBeta"],
            rls_fact_q["BalanceSheetSide"],
            int(shock_bps),
        ).sum()
    )
    custom_betas = rls_fact_q["AssetClass"].astype(str).map(beta_map).fillna(rls_fact_q["RepricingBeta"])
    custom_shock_nii = float(
        compute_shock_interest_flow(
            rls_fact_q["AverageBalanceUSD_M"],
            rls_fact_q["BaseRatePct"],
            custom_betas,
            rls_fact_q["BalanceSheetSide"],
            int(shock_bps),
        ).sum()
    )

    base_delta = ((base_shock_nii - nii_base) / total_ea) * 10000.0 if total_ea else 0.0
    stressed_delta = ((custom_shock_nii - nii_base) / total_ea) * 10000.0 if total_ea else 0.0
    return {
        "baseline_nim_delta_bps": round(base_delta, 2),
        "stressed_nim_delta_bps": round(stressed_delta, 2),
        "spread_impact_bps": round(stressed_delta - base_delta, 2),
    }


def render_alco_board_pack_html(
    active_upn: str,
    selected_quarter: str,
    visible_peers: list[str],
    visible_banks: int,
    stress_matrix: pd.DataFrame,
    psi_status: str,
    max_psi: float,
) -> str:
    """Render an RLS-scoped HTML ALCO Treasury Stress Brief for download."""
    rows_html = ""
    for _, row in stress_matrix.iterrows():
        rows_html += (
            "<tr>"
            f"<td>{html.escape(str(row['Scenario']))}</td>"
            f"<td>{html.escape(str(row['Scenario_Type']))}</td>"
            f"<td>${row['Base_NII_M']:,.2f}M</td>"
            f"<td>${row['Shocked_NII_M']:,.2f}M</td>"
            f"<td>{row['NII_Delta_M']:+.2f}M</td>"
            f"<td>{row['NIM_Delta_Bps']:+.2f} bps</td>"
            "</tr>"
        )

    peers_str = html.escape(", ".join(visible_peers)) if visible_peers else "None"
    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<title>ALCO Treasury Stress Brief</title>"
        "<style>body{font-family:system-ui,sans-serif;max-width:960px;margin:2rem auto;color:#0f172a}"
        "table{border-collapse:collapse;width:100%;margin-top:1rem}th,td{border:1px solid #cbd5e1;padding:8px;text-align:left}"
        "th{background:#f1f5f9}.meta{background:#f8fafc;padding:12px 16px;border-left:4px solid #0d9488}</style></head><body>"
        f"<h1>ALCO Treasury Rate-Shock &amp; Liquidity Brief ({html.escape(selected_quarter)})</h1>"
        "<div class='meta'>"
        f"<strong>RLS Principal (<code>USERPRINCIPALNAME()</code>):</strong> {html.escape(active_upn)}<br>"
        f"<strong>Authorized Scope:</strong> {visible_banks} FDIC institutions across {peers_str}<br>"
        f"<strong>Deposit-Beta PSI Status:</strong> {html.escape(psi_status)} (Max PSI: {max_psi:.4f})"
        "</div>"
        "<h2>RLS-Scoped Rate-Shock Matrix</h2>"
        "<table><thead><tr><th>Scenario</th><th>Type</th><th>Base NII</th><th>Shocked NII</th>"
        f"<th>NII Delta</th><th>NIM Delta</th></tr></thead><tbody>{rows_html}</tbody></table>"
        "</body></html>"
    )
