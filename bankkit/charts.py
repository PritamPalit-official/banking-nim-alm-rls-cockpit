"""Matplotlib executive ALCO & Star Schema chart generator (zero-overlap layout)."""

from __future__ import annotations

from pathlib import Path
from typing import Dict

import matplotlib

matplotlib.use("Agg")
import matplotlib.patches as patches
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from bankkit.config import DOCS_DIR, IMAGES_DIR

# Prevent Matplotlib from interpreting '$' as LaTeX math delimiters
plt.rcParams["text.parse_math"] = False
plt.rcParams["font.sans-serif"] = ["DejaVu Sans", "Arial", "Segoe UI"]
plt.rcParams["axes.edgecolor"] = "#CBD5E1"
plt.rcParams["axes.linewidth"] = 0.8

PEER_COLORS: dict[str, str] = {
    "West": "#1D4ED8",
    "Northeast": "#DC2626",
    "Midwest": "#0D9488",
    "South": "#D97706",
}

ARCHETYPE_COLORS: dict[str, str] = {
    "Retail-CASA Core": "#0D9488",
    "Balanced Funding": "#2563EB",
    "Wholesale-Heavy": "#DC2626",
}


def generate_star_schema_diagram(output_path: Path) -> Path:
    """Render the PL-300 1:* Star Schema diagram for FactCallReports & 4 Dimensions."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(13.5, 8.2), dpi=180)
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")
    fig.patch.set_facecolor("#F8FAFC")

    ax.text(
        50, 95.5,
        "FDIC Call Report & ALM Rate-Shock Star Schema (Power BI PL-300)",
        ha="center", va="center", fontsize=15, fontweight="bold", color="#0F172A",
    )
    ax.text(
        50, 91.8,
        "Strict 1:* Single-Direction Relationships | Dynamic USERPRINCIPALNAME() RLS via DimSecurityMap",
        ha="center", va="center", fontsize=10, color="#475569",
    )

    def draw_table_box(
        x: float, y: float, w: float, h: float, title: str, subtitle: str,
        fields: list[str], header_color: str, border_color: str
    ) -> None:
        box = patches.FancyBboxPatch(
            (x, y), w, h, boxstyle="round,pad=0.3,rounding_size=1.2",
            facecolor="#FFFFFF", edgecolor=border_color, linewidth=1.8, zorder=3
        )
        ax.add_patch(box)
        header_h = 5.4
        hdr = patches.FancyBboxPatch(
            (x, y + h - header_h), w, header_h, boxstyle="round,pad=0.3,rounding_size=1.0",
            facecolor=header_color, edgecolor=border_color, linewidth=1.2, zorder=4
        )
        ax.add_patch(hdr)
        ax.text(x + w / 2, y + h - 2.1, title, ha="center", va="center", fontsize=10.5, fontweight="bold", color="#FFFFFF", zorder=5)
        ax.text(x + w / 2, y + h - 4.3, subtitle, ha="center", va="center", fontsize=7.8, color="#E2E8F0", zorder=5)
        line_y = y + h - header_h - 2.3
        step = (h - header_h - 2.0) / max(len(fields), 1)
        for idx, field in enumerate(fields):
            ax.text(x + 1.4, line_y - idx * step, field, ha="left", va="center", fontsize=8.4, color="#1E293B", zorder=5)

    # Center Fact Table
    draw_table_box(
        33.5, 32.0, 33.0, 34.0,
        "FactCallReports (6,400 rows)",
        "Grain: Bank x Quarter x AssetClass",
        [
            "PK  CallReportLineID",
            "FK  BankID -> DimBank",
            "FK  QuarterID -> DimQuarter",
            "FK  AssetClassID -> DimAssetClass",
            "FK  PeerGroup -> DimSecurityMap",
            "    AverageBalanceUSD_M",
            "    BaseRatePct & RepricingBeta",
            "    SignedAnnualNIIUSD_M",
        ],
        header_color="#0F2942",
        border_color="#0F2942",
    )

    # Top-Left: DimBank
    draw_table_box(
        3.0, 56.0, 24.5, 29.0,
        "DimBank (80 rows)",
        "FDIC Institution Profile",
        [
            "PK  BankID",
            "    FDICCertID",
            "    BankName",
            "    PeerGroup (4 Regions)",
            "    CharterType / AssetTier",
            "    FundingArchetype",
        ],
        header_color="#1D4ED8",
        border_color="#1D4ED8",
    )

    # Bottom-Left: DimQuarter
    draw_table_box(
        3.0, 12.0, 24.5, 29.0,
        "DimQuarter (16 rows)",
        "2022-Q1 to 2025-Q4 Calendar",
        [
            "PK  QuarterID (YYYY0Q)",
            "    QuarterLabel",
            "    Year / QuarterNum",
            "    QuarterIndex (1..16)",
            "    QuarterStartDate",
            "    FedFundsPct",
        ],
        header_color="#0D9488",
        border_color="#0D9488",
    )

    # Top-Right: DimAssetClass
    draw_table_box(
        72.5, 56.0, 24.5, 29.0,
        "DimAssetClass (5 rows)",
        "Balance Sheet & Deposit Betas",
        [
            "PK  AssetClassID",
            "    AssetClass (Loans/CASA/Term)",
            "    BalanceSheetSide",
            "    FDICSchedule (RC-C/B/E)",
            "    RepricingBeta (0.25..0.80)",
            "    RateSensitivityBucket",
        ],
        header_color="#D97706",
        border_color="#D97706",
    )

    # Bottom-Right: DimSecurityMap (RLS)
    draw_table_box(
        72.5, 12.0, 24.5, 29.0,
        "DimSecurityMap (4 rows)",
        "Dynamic RLS Bridge",
        [
            "PK  PeerGroup (Unique)",
            "    SecurityID",
            "    TreasuryEmail (*.treasury@bank.in)",
            "    GroupCROEmail (cro@bank.in)",
            "    RoleTitle / CRORoleTitle",
            "RLS: USERPRINCIPALNAME()",
        ],
        header_color="#DC2626",
        border_color="#DC2626",
    )

    # Connectors (1 -> *)
    connectors = [
        ((27.8, 67.0), (33.2, 57.0), "1", "*", "#1D4ED8"),
        ((27.8, 29.0), (33.2, 41.0), "1", "*", "#0D9488"),
        ((72.2, 67.0), (66.8, 57.0), "1", "*", "#D97706"),
        ((72.2, 29.0), (66.8, 41.0), "1", "*", "#DC2626"),
    ]
    for (x1, y1), (x2, y2), card1, card2, col in connectors:
        ax.annotate(
            "", xy=(x2, y2), xytext=(x1, y1),
            arrowprops=dict(arrowstyle="-|>", color=col, lw=2.0, shrinkA=2, shrinkB=2),
            zorder=2,
        )
        mx1 = x1 + (x2 - x1) * 0.22
        my1 = y1 + (y2 - y1) * 0.22 + 1.8
        mx2 = x1 + (x2 - x1) * 0.78
        my2 = y1 + (y2 - y1) * 0.78 + 1.8
        ax.text(mx1, my1, card1, fontsize=9.5, fontweight="bold", color=col, ha="center", va="center")
        ax.text(mx2, my2, card2, fontsize=11, fontweight="bold", color=col, ha="center", va="center")

    ax.text(
        50, 4.5,
        "Calculated Measures & Calculation Group: Base NII | Base NIM (bps) | QoQ/YoY Bps Change | +100 Bps & +200 Bps Deposit-Beta Shocks",
        ha="center", va="center", fontsize=9.2, fontweight="bold", color="#334155",
        bbox=dict(boxstyle="round,pad=0.4", facecolor="#E2E8F0", edgecolor="#CBD5E1"),
    )

    fig.savefig(output_path, dpi=180, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)
    return output_path


def generate_nim_trajectory_chart(bank_quarter_summary: pd.DataFrame, output_path: Path) -> Path:
    """Plot quarterly Peer Group NIM (bps) trajectory from 2022-Q1 to 2025-Q4 with Fed Funds overlay."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    agg = (
        bank_quarter_summary.groupby(["QuarterIndex", "QuarterLabel", "FedFundsPct", "PeerGroup"], as_index=False)
        .agg(NII_Base_M=("NII_Base_M", "sum"), EarningAssets_M=("EarningAssets_M", "sum"))
        .sort_values("QuarterIndex")
    )
    agg["NIM_Bps"] = (agg["NII_Base_M"] / agg["EarningAssets_M"]) * 10000.0

    q_labels = agg[["QuarterIndex", "QuarterLabel", "FedFundsPct"]].drop_duplicates().sort_values("QuarterIndex")

    fig, (ax1, ax2) = plt.subplots(
        2, 1, figsize=(12.2, 7.6), dpi=180, sharex=True, gridspec_kw={"height_ratios": [2.6, 1.0]}
    )
    fig.patch.set_facecolor("#FFFFFF")

    for peer, color in PEER_COLORS.items():
        sub = agg[agg["PeerGroup"] == peer].sort_values("QuarterIndex")
        ax1.plot(
            sub["QuarterIndex"], sub["NIM_Bps"],
            marker="o", markersize=5, linewidth=2.3, color=color, label=f"{peer} Peer Group"
        )
        # End label at 2025-Q4 with slight vertical nudge to avoid collisions
        last = sub.iloc[-1]
        ax1.annotate(
            f"{peer}: {last['NIM_Bps']:.0f} bps",
            xy=(last["QuarterIndex"], last["NIM_Bps"]),
            xytext=(last["QuarterIndex"] + 0.25, last["NIM_Bps"]),
            va="center", ha="left", fontsize=8.6, fontweight="bold", color=color,
        )

    ax1.set_title(
        "Quarterly Net Interest Margin (NIM) Trajectory Across Regional Peer Groups (2022-Q1 to 2025-Q4)",
        fontsize=13, fontweight="bold", color="#0F172A", pad=12,
    )
    ax1.set_ylabel("Weighted NIM (bps)", fontsize=10.5, fontweight="bold", color="#1E293B")
    ax1.grid(True, linestyle="--", alpha=0.35, color="#94A3B8")
    ax1.legend(loc="upper left", ncol=2, frameon=True, facecolor="#F8FAFC", edgecolor="#CBD5E1", fontsize=9)
    ax1.set_xlim(0.7, 18.6)
    ymin = agg["NIM_Bps"].min() - 18
    ymax = agg["NIM_Bps"].max() + 24
    ax1.set_ylim(ymin, ymax)

    # Bottom panel: Fed Funds Target Rate
    ax2.fill_between(q_labels["QuarterIndex"], q_labels["FedFundsPct"], color="#94A3B8", alpha=0.25)
    ax2.plot(q_labels["QuarterIndex"], q_labels["FedFundsPct"], color="#0F2942", linewidth=2.2, marker="s", markersize=4.5)
    ax2.set_ylabel("Fed Funds (%)", fontsize=10, fontweight="bold", color="#1E293B")
    ax2.set_xlabel("FDIC Call Report Quarter", fontsize=10.5, fontweight="bold", color="#1E293B")
    ax2.grid(True, linestyle="--", alpha=0.35, color="#94A3B8")
    ax2.set_xticks(q_labels["QuarterIndex"])
    ax2.set_xticklabels(q_labels["QuarterLabel"], rotation=35, ha="right", fontsize=8.8)
    ax2.set_ylim(0, q_labels["FedFundsPct"].max() + 1.0)

    fig.tight_layout()
    fig.savefig(output_path, dpi=180, bbox_inches="tight")
    plt.close(fig)
    return output_path


def generate_rate_shock_chart(
    peer_shock: pd.DataFrame,
    archetype_shock: pd.DataFrame,
    output_path: Path,
) -> Path:
    """Plot +100 Bps and +200 Bps Rate-Shock NIM Delta by Funding Archetype and Peer Group."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.2, 5.8), dpi=180)
    fig.patch.set_facecolor("#FFFFFF")

    # Left panel: Funding Archetype NIM Delta (+100 vs +200 Bps)
    order = ["Retail-CASA Core", "Balanced Funding", "Wholesale-Heavy"]
    arch = archetype_shock.set_index("FundingArchetype").loc[order].reset_index()
    x = np.arange(len(arch))
    width = 0.34

    bars1 = ax1.bar(x - width / 2, arch["NIM_Delta_Plus100_Bps"], width, label="+100 Bps Shock", color="#2563EB")
    bars2 = ax1.bar(x + width / 2, arch["NIM_Delta_Plus200_Bps"], width, label="+200 Bps Shock", color="#0F2942")
    ax1.axhline(0, color="#334155", linewidth=1.1)

    for bars in (bars1, bars2):
        for bar in bars:
            val = bar.get_height()
            offset = 2.0 if val >= 0 else -2.5
            va = "bottom" if val >= 0 else "top"
            ax1.text(
                bar.get_x() + bar.get_width() / 2, val + offset,
                f"{val:+.1f}", ha="center", va=va, fontsize=8.8, fontweight="bold", color="#0F172A"
            )

    ax1.set_xticks(x)
    ax1.set_xticklabels(arch["FundingArchetype"], fontsize=9.5, fontweight="bold")
    ax1.set_ylabel("NIM Change vs Base (bps)", fontsize=10, fontweight="bold", color="#1E293B")
    ax1.set_title("NIM Sensitivity by Funding Archetype (2025-Q4)", fontsize=11.5, fontweight="bold", color="#0F172A", pad=10)
    ax1.grid(True, axis="y", linestyle="--", alpha=0.35)
    ax1.legend(loc="upper right", frameon=True, facecolor="#F8FAFC", fontsize=9)
    ymin1 = min(arch["NIM_Delta_Plus200_Bps"].min(), arch["NIM_Delta_Plus100_Bps"].min(), 0) - 12
    ymax1 = max(arch["NIM_Delta_Plus200_Bps"].max(), arch["NIM_Delta_Plus100_Bps"].max(), 0) + 14
    ax1.set_ylim(ymin1, ymax1)

    # Right panel: Peer Group Base vs +100 vs +200 Bps NIM (bps)
    peers = peer_shock.sort_values("NIM_Base_Bps", ascending=False).reset_index(drop=True)
    px = np.arange(len(peers))
    pw = 0.25
    b0 = ax2.bar(px - pw, peers["NIM_Base_Bps"], pw, label="Base NIM", color="#64748B")
    b1 = ax2.bar(px, peers["NIM_Plus100_Bps"], pw, label="+100 Bps Shock", color="#0D9488")
    b2 = ax2.bar(px + pw, peers["NIM_Plus200_Bps"], pw, label="+200 Bps Shock", color="#1D4ED8")

    for bars in (b0, b1, b2):
        for bar in bars:
            val = bar.get_height()
            ax2.text(
                bar.get_x() + bar.get_width() / 2, val + 4.5,
                f"{val:.0f}", ha="center", va="bottom", fontsize=7.8, fontweight="bold", color="#1E293B"
            )

    ax2.set_xticks(px)
    ax2.set_xticklabels(peers["PeerGroup"], fontsize=9.8, fontweight="bold")
    ax2.set_ylabel("Annualized NIM (bps)", fontsize=10, fontweight="bold", color="#1E293B")
    ax2.set_title("Regional Peer Group NIM Under Rate Shocks (2025-Q4)", fontsize=11.5, fontweight="bold", color="#0F172A", pad=10)
    ax2.grid(True, axis="y", linestyle="--", alpha=0.35)
    ax2.legend(loc="upper center", ncol=3, frameon=True, facecolor="#F8FAFC", fontsize=8.5)
    ax2.set_ylim(0, max(peers["NIM_Plus200_Bps"].max(), peers["NIM_Base_Bps"].max()) + 65)

    fig.suptitle(
        "Deposit Beta Rate-Shock Economics: Retail CASA (0.25 Beta) vs Wholesale Term (0.75 Beta)",
        fontsize=13, fontweight="bold", color="#0F172A", y=1.02,
    )
    fig.tight_layout()
    fig.savefig(output_path, dpi=180, bbox_inches="tight")
    plt.close(fig)
    return output_path


def generate_deposit_beta_scatter(bank_quarter_summary: pd.DataFrame, output_path: Path) -> Path:
    """Scatter of 80 banks (2025-Q4): Blended Deposit Beta vs +200 Bps NIM Delta."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    q4 = bank_quarter_summary[bank_quarter_summary["QuarterLabel"] == "2025-Q4"].copy()

    fig, ax = plt.subplots(figsize=(10.8, 6.4), dpi=180)
    fig.patch.set_facecolor("#FFFFFF")

    for archetype, color in ARCHETYPE_COLORS.items():
        sub = q4[q4["FundingArchetype"] == archetype]
        sizes = np.clip(sub["EarningAssets_M"] / 140.0, 45, 280)
        ax.scatter(
            sub["BlendedDepositBeta"], sub["NIM_Delta_Plus200_Bps"],
            s=sizes, color=color, alpha=0.82, edgecolors="#0F172A", linewidth=0.7,
            label=f"{archetype} (n={len(sub)})", zorder=3,
        )

    # Trendline across all 80 banks
    z = np.polyfit(q4["BlendedDepositBeta"], q4["NIM_Delta_Plus200_Bps"], 1)
    x_line = np.linspace(q4["BlendedDepositBeta"].min() - 0.02, q4["BlendedDepositBeta"].max() + 0.02, 100)
    ax.plot(x_line, np.polyval(z, x_line), linestyle="--", color="#334155", linewidth=1.6, label="OLS Trendline", zorder=2)

    ax.axhline(0, color="#DC2626", linewidth=1.2, linestyle="-", zorder=2)
    ax.text(
        q4["BlendedDepositBeta"].min(), 2.5,
        "NIM Compression Threshold (0 bps)", color="#DC2626", fontsize=8.8, fontweight="bold", va="bottom",
    )

    ax.set_title(
        "Bank-Level Blended Deposit Beta vs +200 Bps NIM Shock Impact (80 Banks, 2025-Q4)",
        fontsize=12.5, fontweight="bold", color="#0F172A", pad=12,
    )
    ax.set_xlabel("Blended Deposit Repricing Beta (0.25 CASA to 0.75 Wholesale)", fontsize=10.5, fontweight="bold", color="#1E293B")
    ax.set_ylabel("+200 Bps Shock NIM Delta (bps)", fontsize=10.5, fontweight="bold", color="#1E293B")
    ax.grid(True, linestyle="--", alpha=0.35)
    ax.legend(loc="upper right", frameon=True, facecolor="#F8FAFC", edgecolor="#CBD5E1", fontsize=9)

    fig.tight_layout()
    fig.savefig(output_path, dpi=180, bbox_inches="tight")
    plt.close(fig)
    return output_path


def generate_balance_sheet_mix_chart(
    fact_call_reports: pd.DataFrame,
    dim_quarter: pd.DataFrame,
    dim_asset_class: pd.DataFrame,
    output_path: Path,
) -> Path:
    """Plot 2025-Q4 Asset & Funding Mix (%) by Regional Peer Group."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    q4_id = int(dim_quarter.loc[dim_quarter["QuarterLabel"] == "2025-Q4", "QuarterID"].iloc[0])
    df = (
        fact_call_reports[fact_call_reports["QuarterID"] == q4_id]
        .merge(dim_asset_class[["AssetClassID", "AssetClass", "BalanceSheetSide"]], on="AssetClassID", how="left")
    )

    asset_piv = (
        df[df["BalanceSheetSide"] == "Asset"]
        .groupby(["PeerGroup", "AssetClass"], as_index=False)["AverageBalanceUSD_M"]
        .sum()
        .pivot(index="PeerGroup", columns="AssetClass", values="AverageBalanceUSD_M")
        .fillna(0.0)
    )
    asset_pct = asset_piv.div(asset_piv.sum(axis=1), axis=0) * 100.0

    liab_piv = (
        df[df["BalanceSheetSide"] == "Liability"]
        .groupby(["PeerGroup", "AssetClass"], as_index=False)["AverageBalanceUSD_M"]
        .sum()
        .pivot(index="PeerGroup", columns="AssetClass", values="AverageBalanceUSD_M")
        .fillna(0.0)
    )
    liab_pct = liab_piv.div(liab_piv.sum(axis=1), axis=0) * 100.0

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.0, 5.4), dpi=180)
    fig.patch.set_facecolor("#FFFFFF")

    asset_cols = ["Commercial Loans", "Mortgage Loans", "Treasury Securities"]
    asset_colors = ["#1D4ED8", "#D97706", "#64748B"]
    bottom = np.zeros(len(asset_pct))
    for col, c in zip(asset_cols, asset_colors):
        vals = asset_pct[col].values
        ax1.bar(asset_pct.index, vals, bottom=bottom, label=col, color=c, width=0.55)
        for i, v in enumerate(vals):
            if v >= 12:
                ax1.text(i, bottom[i] + v / 2, f"{v:.1f}%", ha="center", va="center", color="#FFFFFF", fontsize=8.8, fontweight="bold")
        bottom += vals
    ax1.set_title("Earning Asset Composition by Peer Group (2025-Q4)", fontsize=11.3, fontweight="bold", color="#0F172A", pad=10)
    ax1.set_ylabel("Share of Earning Assets (%)", fontsize=10, fontweight="bold")
    ax1.set_ylim(0, 114)
    ax1.legend(loc="upper center", ncol=3, frameon=True, facecolor="#F8FAFC", fontsize=8.3)
    ax1.grid(True, axis="y", linestyle="--", alpha=0.3)

    liab_cols = ["Retail CASA Deposits", "Wholesale Term Deposits"]
    liab_colors = ["#0D9488", "#DC2626"]
    bottom_l = np.zeros(len(liab_pct))
    for col, c in zip(liab_cols, liab_colors):
        vals = liab_pct[col].values
        ax2.bar(liab_pct.index, vals, bottom=bottom_l, label=col, color=c, width=0.55)
        for i, v in enumerate(vals):
            if v >= 12:
                ax2.text(i, bottom_l[i] + v / 2, f"{v:.1f}%", ha="center", va="center", color="#FFFFFF", fontsize=9, fontweight="bold")
        bottom_l += vals
    ax2.set_title("Funding Mix: Sticky CASA (0.25) vs Wholesale (0.75)", fontsize=11.3, fontweight="bold", color="#0F172A", pad=10)
    ax2.set_ylabel("Share of Interest-Bearing Deposits (%)", fontsize=10, fontweight="bold")
    ax2.set_ylim(0, 114)
    ax2.legend(loc="upper center", ncol=2, frameon=True, facecolor="#F8FAFC", fontsize=8.6)
    ax2.grid(True, axis="y", linestyle="--", alpha=0.3)

    fig.suptitle(
        "Balance Sheet Asset & Funding Mix Across RLS Regional Treasury Domains (2025-Q4)",
        fontsize=12.8, fontweight="bold", color="#0F172A", y=1.02,
    )
    fig.tight_layout()
    fig.savefig(output_path, dpi=180, bbox_inches="tight")
    plt.close(fig)
    return output_path


def generate_all_charts(
    fact_call_reports: pd.DataFrame,
    dim_quarter: pd.DataFrame,
    dim_asset_class: pd.DataFrame,
    bank_quarter_summary: pd.DataFrame,
    peer_shock: pd.DataFrame,
    archetype_shock: pd.DataFrame,
    images_dir: Path = IMAGES_DIR,
    docs_dir: Path = DOCS_DIR,
) -> Dict[str, Path]:
    """Generate all 5 PNG charts and return their file paths."""
    return {
        "star_schema_diagram": generate_star_schema_diagram(docs_dir / "star_schema_diagram.png"),
        "nim_trajectory_by_peer": generate_nim_trajectory_chart(
            bank_quarter_summary, images_dir / "nim_trajectory_by_peer.png"
        ),
        "rate_shock_nim_impact": generate_rate_shock_chart(
            peer_shock, archetype_shock, images_dir / "rate_shock_nim_impact.png"
        ),
        "deposit_beta_vs_nim_delta": generate_deposit_beta_scatter(
            bank_quarter_summary, images_dir / "deposit_beta_vs_nim_delta.png"
        ),
        "balance_sheet_composition_rls": generate_balance_sheet_mix_chart(
            fact_call_reports, dim_quarter, dim_asset_class, images_dir / "balance_sheet_composition_rls.png"
        ),
    }
