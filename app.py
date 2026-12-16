"""Interactive Streamlit ALCO Cockpit: Banking NIM, Deposit Beta Rate-Shock & Dynamic RLS Simulator."""

from __future__ import annotations

import json

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import streamlit as st

from bankkit.alco_brief import (
    build_rls_stress_matrix,
    compute_custom_beta_sensitivity,
    render_alco_board_pack_html,
)
from bankkit.alm_math import (
    apply_rls_filter,
    compute_archetype_shock_summary,
    compute_bank_quarter_alm_summary,
    compute_basel_curve_shock_summary,
    compute_peer_group_shock_summary,
    compute_shock_interest_flow,
)
from bankkit.config import FDIC_SNAPSHOT_PATH
from bankkit.generator import load_or_generate_call_reports
from bankkit.monitoring import compute_alco_psi_report

plt.rcParams["text.parse_math"] = False

st.set_page_config(
    page_title="Banking Treasury NIM, ALM & Dynamic RLS Cockpit",
    page_icon="🏦",
    layout="wide",
)


@st.cache_data(show_spinner=False)
def load_alm_data():
    fact, dim_bank, dim_quarter, dim_asset_class, dim_security_map, source_mode = (
        load_or_generate_call_reports()
    )
    summary = compute_bank_quarter_alm_summary(
        fact_call_reports=fact,
        dim_bank=dim_bank,
        dim_quarter=dim_quarter,
        dim_asset_class=dim_asset_class,
    )
    return fact, dim_bank, dim_quarter, dim_asset_class, dim_security_map, summary, source_mode


def main() -> None:
    fact, dim_bank, dim_quarter, dim_asset_class, dim_security_map, summary, source_mode = load_alm_data()

    st.title("Banking Treasury Liquidity, NIM & Rate-Shock Cockpit")
    st.caption(
        "FDIC Call Report Star Schema | Deposit Beta Economics (Retail CASA 0.25 vs Wholesale Term 0.75) "
        f"| Dynamic USERPRINCIPALNAME() RLS Simulator | Source: `{source_mode}`"
    )

    # Sidebar: Dynamic RLS Simulator + Rate Shock Controls
    st.sidebar.header("Dynamic RLS (`USERPRINCIPALNAME()`)")
    preset_upns = [
        "cro@bank.in",
        "west.treasury@bank.in",
        "northeast.treasury@bank.in",
        "midwest.treasury@bank.in",
        "south.treasury@bank.in",
        "unauthorized.user@bank.in",
    ]
    selected_preset = st.sidebar.selectbox("Select Treasury / CRO Principal", preset_upns, index=0)
    custom_upn = st.sidebar.text_input("Or enter custom UPN email", value=selected_preset)
    active_upn = custom_upn.strip() or selected_preset

    st.sidebar.divider()
    st.sidebar.header("ALCO Scenario & Quarter")
    quarter_options = dim_quarter.sort_values("QuarterIndex")["QuarterLabel"].tolist()
    selected_quarter = st.sidebar.selectbox("Reporting Quarter", quarter_options, index=len(quarter_options) - 1)
    custom_shock_bps = st.sidebar.select_slider(
        "Parallel Rate Shock (bps)",
        options=[-100, 0, 50, 100, 150, 200, 300],
        value=200,
    )

    # Apply Power BI-equivalent Dynamic RLS filter
    rls_summary = apply_rls_filter(summary, active_upn, dim_security_map)
    rls_fact = apply_rls_filter(fact, active_upn, dim_security_map)

    visible_peers = sorted(rls_summary["PeerGroup"].unique().tolist()) if not rls_summary.empty else []
    visible_banks = int(rls_summary["BankID"].nunique()) if not rls_summary.empty else 0

    if visible_banks == 0:
        st.error(
            f"Access Denied under `Treasury_Dynamic_RLS` for `{active_upn}`: "
            "0 Peer Groups and 0 banks match `[TreasuryEmail] = USERPRINCIPALNAME() || [GroupCROEmail] = USERPRINCIPALNAME()`."
        )
        with st.expander("View DimSecurityMap Governance Table"):
            st.dataframe(dim_security_map, use_container_width=True)
        return

    st.info(
        f"**Active RLS Context (`USERPRINCIPALNAME()`):** `{active_upn}` | "
        f"**Visible Peer Groups:** {', '.join(visible_peers)} | "
        f"**Visible Banks:** {visible_banks} of {len(dim_bank)}"
    )

    # Filter to selected quarter
    q_df = rls_summary[rls_summary["QuarterLabel"] == selected_quarter].copy()
    q_id = int(dim_quarter.loc[dim_quarter["QuarterLabel"] == selected_quarter, "QuarterID"].iloc[0])
    q_fact = rls_fact[rls_fact["QuarterID"] == q_id].merge(
        dim_asset_class[["AssetClassID", "AssetClass", "BalanceSheetSide"]],
        on="AssetClassID",
        how="left",
    )

    # Compute custom shock NII on the fly
    q_fact["NII_Custom_M"] = compute_shock_interest_flow(
        q_fact["AverageBalanceUSD_M"],
        q_fact["BaseRatePct"],
        q_fact["RepricingBeta"],
        q_fact["BalanceSheetSide"],
        int(custom_shock_bps),
    )
    custom_bank_nii = q_fact.groupby("BankID", as_index=False)["NII_Custom_M"].sum()
    q_df = q_df.merge(custom_bank_nii, on="BankID", how="left")
    q_df["NIM_Custom_Bps"] = (q_df["NII_Custom_M"] / q_df["EarningAssets_M"]) * 10000.0
    q_df["NIM_Delta_Custom_Bps"] = q_df["NIM_Custom_Bps"] - q_df["NIM_Base_Bps"]

    # Enterprise / RLS-Scoped KPIs
    total_ea = float(q_df["EarningAssets_M"].sum())
    total_liab = float(q_df["InterestBearingLiab_M"].sum())
    nii_base = float(q_df["NII_Base_M"].sum())
    nii_custom = float(q_df["NII_Custom_M"].sum())
    nim_base_bps = (nii_base / total_ea) * 10000.0
    nim_custom_bps = (nii_custom / total_ea) * 10000.0
    nim_delta_bps = nim_custom_bps - nim_base_bps
    blended_dep_beta = float(q_df["WeightedLiabBeta_Num"].sum() / total_liab)
    casa_share_pct = float(q_df["RetailCASA_M"].sum() / total_liab * 100.0)

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Earning Assets ($M)", f"${total_ea:,.0f}M")
    c2.metric(f"Base NII ({selected_quarter})", f"${nii_base:,.1f}M")
    c3.metric("Base NIM (bps)", f"{nim_base_bps:.1f} bps")
    c4.metric(
        f"Shocked NIM ({custom_shock_bps:+d} bps)",
        f"{nim_custom_bps:.1f} bps",
        delta=f"{nim_delta_bps:+.1f} bps",
    )
    c5.metric("Blended Deposit Beta", f"{blended_dep_beta:.4f}", delta=f"CASA {casa_share_pct:.1f}%")

    tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs([
        "Rate-Shock Matrix & Archetypes",
        "Basel III Curve Shocks (EVE & NII)",
        "NIM Trajectory & Beta Dispersion",
        "Bank-Level Governance & RLS Audit",
        "Governance & PSI Drift",
        "Stress Matrix & ALCO Brief",
    ])

    with tab1:
        col_left, col_right = st.columns(2)
        with col_left:
            st.subheader("Peer Group Rate-Shock Summary")
            peer_tbl = compute_peer_group_shock_summary(rls_summary, quarter_label=selected_quarter)
            st.dataframe(
                peer_tbl[
                    [
                        "PeerGroup", "BankCount", "CASASharePct", "BlendedDepositBeta",
                        "NIM_Base_Bps", "NIM_Plus100_Bps", "NIM_Plus200_Bps",
                        "NIM_Delta_Plus100_Bps", "NIM_Delta_Plus200_Bps",
                    ]
                ].round(2),
                use_container_width=True,
                hide_index=True,
            )

        with col_right:
            st.subheader("Funding Archetype Shock Economics")
            arch_tbl = compute_archetype_shock_summary(rls_summary, quarter_label=selected_quarter)
            st.dataframe(
                arch_tbl[
                    [
                        "FundingArchetype", "BankCount", "CASASharePct", "BlendedDepositBeta",
                        "NIM_Base_Bps", "NIM_Plus100_Bps", "NIM_Plus200_Bps",
                        "NIM_Delta_Plus100_Bps", "NIM_Delta_Plus200_Bps",
                    ]
                ].round(2),
                use_container_width=True,
                hide_index=True,
            )

        st.subheader("Balance Sheet Schedule Breakdown (Selected Quarter)")
        class_tbl = (
            q_fact.groupby(["AssetClass", "BalanceSheetSide"], as_index=False)
            .agg(
                TotalBalance_M=("AverageBalanceUSD_M", "sum"),
                WeightedBetaNum=("AverageBalanceUSD_M", lambda s: float((s * q_fact.loc[s.index, "RepricingBeta"]).sum())),
                BaseInterest_M=("AnnualizedInterestFlowUSD_M", "sum"),
                BaseNII_M=("SignedAnnualNIIUSD_M", "sum"),
                ShockedNII_M=("NII_Custom_M", "sum"),
            )
        )
        class_tbl["RepricingBeta"] = class_tbl["WeightedBetaNum"] / class_tbl["TotalBalance_M"]
        class_tbl["NII_Shock_Delta_M"] = class_tbl["ShockedNII_M"] - class_tbl["BaseNII_M"]
        st.dataframe(
            class_tbl[
                ["AssetClass", "BalanceSheetSide", "TotalBalance_M", "RepricingBeta", "BaseNII_M", "ShockedNII_M", "NII_Shock_Delta_M"]
            ].round(2),
            use_container_width=True,
            hide_index=True,
        )

    with tab2:
        st.subheader(f"Basel III IRRBB Curve Shock Suite — NII & Economic Value of Equity ({selected_quarter})")
        st.caption(
            "Scenarios: +200 bps Parallel | -200 bps Parallel | 2s10s Bear Flattener (+250/+150/+50 bps) | 2s10s Bull Steepener (-250/-150/-50 bps)"
        )
        rls_banks = dim_bank[dim_bank["PeerGroup"].isin(visible_peers)].copy()
        basel_res = compute_basel_curve_shock_summary(
            fact_call_reports=rls_fact,
            dim_bank=rls_banks,
            dim_quarter=dim_quarter,
            dim_asset_class=dim_asset_class,
            quarter_label=selected_quarter,
        )

        scenario_rows = []
        arch_rows = []
        for s in basel_res["scenarios"]:
            ent = s["enterprise"]
            scenario_rows.append(
                {
                    "Scenario": s["scenario"],
                    "2Y / 5Y / 10Y (bps)": f"{s['short_bps']:+d} / {s['mid_bps']:+d} / {s['long_bps']:+d}",
                    "NII Base ($M)": ent["nii_base_m"],
                    "NII Shocked ($M)": ent["nii_shocked_m"],
                    "NII Delta ($M)": ent["nii_delta_m"],
                    "NIM Delta (bps)": ent["nim_delta_bps"],
                    "EVE Base ($M)": ent["eve_base_m"],
                    "EVE Delta ($M)": ent["eve_delta_m"],
                    "EVE Delta (% Equity)": ent["eve_delta_pct"],
                }
            )
            for a in s["archetypes"]:
                arch_rows.append(
                    {
                        "Scenario": s["scenario"],
                        "Funding Archetype": a["funding_archetype"],
                        "NIM Delta (bps)": a["nim_delta_bps"],
                        "EVE Delta (% Equity)": a["eve_delta_pct"],
                    }
                )

        st.dataframe(pd.DataFrame(scenario_rows), use_container_width=True, hide_index=True)

        arch_df = pd.DataFrame(arch_rows)
        col_c1, col_c2 = st.columns(2)
        with col_c1:
            st.markdown("**NIM Delta (bps) by Funding Archetype & Curve Scenario**")
            nim_piv = arch_df.pivot(index="Scenario", columns="Funding Archetype", values="NIM Delta (bps)")
            st.bar_chart(nim_piv)
        with col_c2:
            st.markdown("**EVE Delta (% of Equity) by Funding Archetype & Curve Scenario**")
            eve_piv = arch_df.pivot(index="Scenario", columns="Funding Archetype", values="EVE Delta (% Equity)")
            st.bar_chart(eve_piv)

        if FDIC_SNAPSHOT_PATH.exists():
            with st.expander("Multi-Quarter FDIC BankFind Historical Persistence Snapshot"):
                fdic_snap = json.loads(FDIC_SNAPSHOT_PATH.read_text(encoding="utf-8"))
                st.caption(
                    f"Source: `{fdic_snap['source_mode']}` | Quarters: `{fdic_snap['quarters_persisted']}` | "
                    f"Institutions: `{fdic_snap['unique_institutions']}` | Records: `{fdic_snap['total_records']}`"
                )
                st.dataframe(pd.DataFrame(fdic_snap["quarter_summaries"]), use_container_width=True, hide_index=True)

    with tab3:
        col_a, col_b = st.columns(2)
        with col_a:
            st.subheader("Quarterly NIM Trajectory (bps)")
            traj = (
                rls_summary.groupby(["QuarterIndex", "QuarterLabel", "PeerGroup"], as_index=False)
                .agg(NII_Base_M=("NII_Base_M", "sum"), EarningAssets_M=("EarningAssets_M", "sum"))
                .sort_values("QuarterIndex")
            )
            traj["NIM_Bps"] = (traj["NII_Base_M"] / traj["EarningAssets_M"]) * 10000.0
            piv = traj.pivot(index="QuarterLabel", columns="PeerGroup", values="NIM_Bps")
            ordered_q = dim_quarter.sort_values("QuarterIndex")["QuarterLabel"].tolist()
            piv = piv.reindex(ordered_q)
            st.line_chart(piv)

        with col_b:
            st.subheader(f"Blended Deposit Beta vs {custom_shock_bps:+d} Bps NIM Delta")
            fig, ax = plt.subplots(figsize=(7.5, 4.4), dpi=140)
            colors = {
                "Retail-CASA Core": "#0D9488",
                "Balanced Funding": "#2563EB",
                "Wholesale-Heavy": "#DC2626",
            }
            for arch_name, col in colors.items():
                sub = q_df[q_df["FundingArchetype"] == arch_name]
                if not sub.empty:
                    ax.scatter(
                        sub["BlendedDepositBeta"],
                        sub["NIM_Delta_Custom_Bps"],
                        s=np.clip(sub["EarningAssets_M"] / 150.0, 40, 220),
                        color=col,
                        alpha=0.82,
                        edgecolors="#0F172A",
                        linewidth=0.6,
                        label=f"{arch_name} (n={len(sub)})",
                    )
            ax.axhline(0, color="#DC2626", linewidth=1.1, linestyle="--")
            ax.set_xlabel("Blended Deposit Repricing Beta")
            ax.set_ylabel(f"NIM Delta ({custom_shock_bps:+d} bps)")
            ax.grid(True, linestyle="--", alpha=0.35)
            ax.legend(fontsize=8.5, loc="upper right")
            fig.tight_layout()
            st.pyplot(fig)
            plt.close(fig)

    with tab4:
        st.subheader(f"Visible FDIC Institutions ({selected_quarter}, {custom_shock_bps:+d} Bps Shock)")
        display_cols = [
            "FDICCertID", "BankName", "PeerGroup", "AssetTier", "FundingArchetype",
            "EarningAssets_M", "CASASharePct", "BlendedAssetBeta", "BlendedDepositBeta",
            "NIM_Base_Bps", "NIM_Custom_Bps", "NIM_Delta_Custom_Bps",
            "NIM_QoQ_Bps_Change", "NIM_YoY_Bps_Change",
        ]
        st.dataframe(
            q_df[display_cols].sort_values("NIM_Delta_Custom_Bps").round(2),
            use_container_width=True,
            hide_index=True,
        )

        with st.expander("Dynamic RLS Security Mapping (`DimSecurityMap`)"):
            st.dataframe(dim_security_map, use_container_width=True, hide_index=True)

    with tab5:
        st.subheader("ALCO Balance-Sheet & Deposit-Beta PSI Drift Monitor")
        st.caption(
            "Model-Risk Governance thresholds: PSI < 0.10 (Stable) | 0.10 <= PSI < 0.25 (Watch) | PSI >= 0.25 (Drift — Re-calibrate Betas)"
        )
        psi_target_q = selected_quarter if int(selected_quarter[:4]) >= 2024 else "2025-Q4"
        if psi_target_q != selected_quarter:
            st.info(f"Selected quarter `{selected_quarter}` precedes the 2024 baseline; displaying PSI drift for `2025-Q4` vs `2024`.")

        psi_report = compute_alco_psi_report(rls_summary, target_quarter=psi_target_q, baseline_year=2024)
        p1, p2, p3, p4 = st.columns(4)
        p1.metric("Overall ALCO Status", psi_report["overall_status"], delta=f"Max PSI {psi_report['max_psi']:.4f}")
        p2.metric(
            "Funding Archetype PSI",
            f"{psi_report['metrics']['funding_archetype']['psi']:.4f}",
            delta=psi_report["metrics"]["funding_archetype"]["status"],
        )
        p3.metric(
            "CASA Share PSI",
            f"{psi_report['metrics']['casa_share']['psi']:.4f}",
            delta=psi_report["metrics"]["casa_share"]["status"],
        )
        p4.metric(
            "Blended Deposit Beta PSI",
            f"{psi_report['metrics']['blended_deposit_beta']['psi']:.4f}",
            delta=psi_report["metrics"]["blended_deposit_beta"]["status"],
        )

        col_psi_left, col_psi_right = st.columns(2)
        with col_psi_left:
            st.markdown("**Quarter-over-Quarter PSI Drift Trajectory (vs 2024 Baseline)**")
            traj_df = pd.DataFrame(psi_report["qoq_trajectory"]).set_index("quarter_label")
            st.line_chart(
                traj_df[["funding_archetype_psi", "casa_share_psi", "blended_deposit_beta_psi"]]
            )

        with col_psi_right:
            st.markdown(f"**CASA Share Bucket Shift ({psi_target_q} vs 2024 Baseline)**")
            casa_tbl = pd.DataFrame(psi_report["metrics"]["casa_share"]["buckets"])
            st.dataframe(casa_tbl, use_container_width=True, hide_index=True)

        st.markdown(f"**Blended Deposit Beta Bucket Shift ({psi_target_q} vs 2024 Baseline)**")
        beta_tbl = pd.DataFrame(psi_report["metrics"]["blended_deposit_beta"]["buckets"])
        st.dataframe(beta_tbl, use_container_width=True, hide_index=True)

    with tab6:
        st.subheader(f"RLS-Scoped Multi-Scenario Stress Matrix (`{active_upn}`)")
        stress_matrix = build_rls_stress_matrix(
            rls_fact,
            q_df,
            dim_bank,
            dim_quarter,
            dim_asset_class,
            quarter_label=selected_quarter,
        )
        st.dataframe(stress_matrix, use_container_width=True, hide_index=True)

        alco_html = render_alco_board_pack_html(
            active_upn=active_upn,
            selected_quarter=selected_quarter,
            visible_peers=visible_peers,
            visible_banks=visible_banks,
            stress_matrix=stress_matrix,
            psi_status=psi_report["overall_status"],
            max_psi=float(psi_report["max_psi"]),
        )
        ex1, ex2 = st.columns(2)
        ex1.download_button(
            "Download ALCO Treasury Stress Brief (HTML)",
            data=alco_html.encode("utf-8"),
            file_name="ALCO_Treasury_Stress_Brief.html",
            mime="text/html",
            use_container_width=True,
        )
        ex2.download_button(
            "Download Stress Matrix CSV",
            data=stress_matrix.to_csv(index=False).encode("utf-8"),
            file_name="ALCO_Stress_Matrix.csv",
            mime="text/csv",
            use_container_width=True,
        )

        st.divider()
        st.markdown("#### Custom Deposit & Loan Beta Stress Override (`st.data_editor`)")
        beta_init = (
            q_fact.groupby(["AssetClass", "BalanceSheetSide"], as_index=False)["RepricingBeta"]
            .mean()
            .rename(columns={"RepricingBeta": "Custom_Beta"})
            .round(2)
        )
        edited_betas = st.data_editor(
            beta_init,
            disabled=["AssetClass", "BalanceSheetSide"],
            use_container_width=True,
            hide_index=True,
            column_config={
                "Custom_Beta": st.column_config.NumberColumn(
                    "Stressed Repricing Beta (0.00 - 1.50)",
                    min_value=0.0,
                    max_value=1.5,
                    step=0.05,
                    format="%.2f",
                )
            },
            key="alco_beta_editor",
        )
        sens = compute_custom_beta_sensitivity(q_fact, q_df, edited_betas, shock_bps=int(custom_shock_bps))
        b1, b2, b3 = st.columns(3)
        b1.metric("Baseline NIM Delta", f"{sens['baseline_nim_delta_bps']:+.2f} bps")
        b2.metric("Stressed Beta NIM Delta", f"{sens['stressed_nim_delta_bps']:+.2f} bps")
        b3.metric("Beta Regime Spread Impact", f"{sens['spread_impact_bps']:+.2f} bps")


if __name__ == "__main__":
    main()
