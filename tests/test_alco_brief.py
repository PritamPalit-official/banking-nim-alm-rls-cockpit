"""Tests for RLS-scoped multi-scenario stress matrix and ALCO HTML pack."""

from __future__ import annotations

from bankkit.alco_brief import (
    build_rls_stress_matrix,
    compute_custom_beta_sensitivity,
    render_alco_board_pack_html,
)
from bankkit.alm_math import apply_rls_filter, compute_bank_quarter_alm_summary
from bankkit.generator import load_or_generate_call_reports


def test_rls_stress_matrix_and_brief() -> None:
    fact, dim_bank, dim_quarter, dim_asset_class, dim_security_map, _ = load_or_generate_call_reports()
    summary = compute_bank_quarter_alm_summary(fact, dim_bank, dim_quarter, dim_asset_class)

    q_id = int(dim_quarter.sort_values("QuarterIndex").iloc[-1]["QuarterID"])
    q_label = str(dim_quarter.sort_values("QuarterIndex").iloc[-1]["QuarterLabel"])

    rls_fact_west = apply_rls_filter(fact[fact["QuarterID"] == q_id], "west.treasury@bank.in", dim_security_map)
    rls_sum_west = apply_rls_filter(summary[summary["QuarterLabel"] == q_label], "west.treasury@bank.in", dim_security_map)
    rls_fact_west = rls_fact_west.merge(
        dim_asset_class[["AssetClassID", "AssetClass", "BalanceSheetSide"]],
        on="AssetClassID",
        how="left",
    )

    matrix = build_rls_stress_matrix(
        rls_fact_west,
        rls_sum_west,
        dim_bank,
        dim_quarter,
        dim_asset_class,
        quarter_label=q_label,
    )
    assert len(matrix) >= 7
    assert "+200 bps Parallel" in set(matrix["Scenario"])

    overrides = (
        rls_fact_west.groupby("AssetClass", as_index=False)["RepricingBeta"]
        .mean()
        .rename(columns={"RepricingBeta": "Custom_Beta"})
    )
    overrides.loc[overrides["AssetClass"] == "Retail CASA Deposits", "Custom_Beta"] = 0.55
    sens = compute_custom_beta_sensitivity(rls_fact_west, rls_sum_west, overrides, shock_bps=200)
    assert sens["spread_impact_bps"] != 0.0

    html_brief = render_alco_board_pack_html(
        active_upn="west.treasury@bank.in",
        selected_quarter=q_label,
        visible_peers=sorted(rls_sum_west["PeerGroup"].unique().tolist()),
        visible_banks=int(rls_sum_west["BankID"].nunique()),
        stress_matrix=matrix,
        psi_status="Stable",
        max_psi=0.04,
    )
    assert "west.treasury@bank.in" in html_brief
    assert "+200 bps Parallel" in html_brief
