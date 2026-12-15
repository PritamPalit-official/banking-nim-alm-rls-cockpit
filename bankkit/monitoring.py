"""ALCO Balance-Sheet & Deposit-Beta Population Stability Index (PSI) Drift Monitor."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from bankkit.config import IMAGES_DIR

plt.rcParams["text.parse_math"] = False
plt.rcParams["font.sans-serif"] = ["DejaVu Sans", "Arial", "Segoe UI"]
plt.rcParams["axes.edgecolor"] = "#CBD5E1"
plt.rcParams["axes.linewidth"] = 0.8

PSI_STABLE_THRESHOLD = 0.10
PSI_DRIFT_THRESHOLD = 0.25

CASA_BUCKET_LABELS: tuple[str, ...] = (
    "<30% (Wholesale-Skewed)",
    "30%-50% (Balanced)",
    "50%-65% (CASA-Tilted)",
    ">=65% (Core Sticky)",
)

BETA_BUCKET_LABELS: tuple[str, ...] = (
    "<0.40 (Low Beta)",
    "0.40-0.50 (Moderate)",
    "0.50-0.60 (Elevated)",
    ">=0.60 (High Beta)",
)


def classify_psi_status(psi_value: float) -> str:
    """Classify PSI against standard banking model-risk governance thresholds."""
    if psi_value < PSI_STABLE_THRESHOLD:
        return "Stable"
    if psi_value < PSI_DRIFT_THRESHOLD:
        return "Watch"
    return "Drift"


def _assign_casa_bucket(series: pd.Series) -> pd.Series:
    bins = [-np.inf, 30.0, 50.0, 65.0, np.inf]
    return pd.cut(series, bins=bins, labels=list(CASA_BUCKET_LABELS), right=False).astype(str)


def _assign_beta_bucket(series: pd.Series) -> pd.Series:
    bins = [-np.inf, 0.40, 0.50, 0.60, np.inf]
    return pd.cut(series, bins=bins, labels=list(BETA_BUCKET_LABELS), right=False).astype(str)


def compute_categorical_psi(
    baseline_labels: pd.Series,
    current_labels: pd.Series,
    categories: list[str],
    baseline_weights: pd.Series | None = None,
    current_weights: pd.Series | None = None,
    eps: float = 1e-4,
) -> tuple[float, list[dict[str, Any]]]:
    """Compute PSI = sum((actual - expected) * ln(actual / expected)) over fixed categories."""
    if baseline_labels.empty or current_labels.empty:
        raise ValueError("Baseline and current series must be non-empty for PSI computation.")

    if baseline_weights is None:
        base_series = baseline_labels.astype(str).value_counts(normalize=True)
    else:
        base_df = pd.DataFrame({"cat": baseline_labels.astype(str), "w": baseline_weights.astype(float)})
        tot_w = float(base_df["w"].sum())
        base_series = base_df.groupby("cat")["w"].sum() / (tot_w if tot_w > 0 else 1.0)

    if current_weights is None:
        curr_series = current_labels.astype(str).value_counts(normalize=True)
    else:
        curr_df = pd.DataFrame({"cat": current_labels.astype(str), "w": current_weights.astype(float)})
        tot_w = float(curr_df["w"].sum())
        curr_series = curr_df.groupby("cat")["w"].sum() / (tot_w if tot_w > 0 else 1.0)

    raw_base = np.array([float(base_series.get(cat, 0.0)) for cat in categories], dtype=float)
    raw_curr = np.array([float(curr_series.get(cat, 0.0)) for cat in categories], dtype=float)

    # Smooth zero-count buckets without distorting positive shares
    adj_base = np.clip(raw_base, eps, None)
    adj_curr = np.clip(raw_curr, eps, None)
    adj_base = adj_base / adj_base.sum()
    adj_curr = adj_curr / adj_curr.sum()

    components = (adj_curr - adj_base) * np.log(adj_curr / adj_base)
    total_psi = float(np.sum(components))

    breakdown = [
        {
            "bucket": cat,
            "baseline_pct": round(float(raw_base[idx] * 100.0), 2),
            "current_pct": round(float(raw_curr[idx] * 100.0), 2),
            "delta_pp": round(float((raw_curr[idx] - raw_base[idx]) * 100.0), 2),
            "psi_component": round(float(components[idx]), 6),
        }
        for idx, cat in enumerate(categories)
    ]
    return round(total_psi, 6), breakdown


def compute_alco_psi_report(
    bank_quarter_summary: pd.DataFrame,
    target_quarter: str = "2025-Q4",
    baseline_year: int = 2024,
) -> dict[str, Any]:
    """Compute ALCO PSI drift report comparing target_quarter against baseline_year across key ALM drivers."""
    baseline_df = bank_quarter_summary[bank_quarter_summary["Year"] == baseline_year].copy()
    current_df = bank_quarter_summary[bank_quarter_summary["QuarterLabel"] == target_quarter].copy()

    if baseline_df.empty:
        raise ValueError(f"No rows found for baseline year {baseline_year}.")
    if current_df.empty:
        raise ValueError(f"No rows found for target quarter {target_quarter}.")

    archetypes = ["Retail-CASA Core", "Balanced Funding", "Wholesale-Heavy"]

    # Monitor Funding Archetype on liability dollar share ($M) to detect balance-sheet funding concentration drift
    arch_psi, arch_breakdown = compute_categorical_psi(
        baseline_df["FundingArchetype"],
        current_df["FundingArchetype"],
        categories=archetypes,
        baseline_weights=baseline_df["InterestBearingLiab_M"],
        current_weights=current_df["InterestBearingLiab_M"],
    )

    casa_psi, casa_breakdown = compute_categorical_psi(
        _assign_casa_bucket(baseline_df["CASASharePct"]),
        _assign_casa_bucket(current_df["CASASharePct"]),
        categories=list(CASA_BUCKET_LABELS),
    )

    beta_psi, beta_breakdown = compute_categorical_psi(
        _assign_beta_bucket(baseline_df["BlendedDepositBeta"]),
        _assign_beta_bucket(current_df["BlendedDepositBeta"]),
        categories=list(BETA_BUCKET_LABELS),
    )

    # Quarter-over-quarter trajectory from baseline_year Q1 through target_quarter vs baseline_year
    ordered_quarters = (
        bank_quarter_summary[bank_quarter_summary["Year"] >= baseline_year][["QuarterIndex", "QuarterLabel"]]
        .drop_duplicates()
        .sort_values("QuarterIndex")
    )

    qoq_trajectory: list[dict[str, Any]] = []
    for _, q_row in ordered_quarters.iterrows():
        q_label = str(q_row["QuarterLabel"])
        q_slice = bank_quarter_summary[bank_quarter_summary["QuarterLabel"] == q_label]
        q_arch_psi, _ = compute_categorical_psi(
            baseline_df["FundingArchetype"],
            q_slice["FundingArchetype"],
            categories=archetypes,
            baseline_weights=baseline_df["InterestBearingLiab_M"],
            current_weights=q_slice["InterestBearingLiab_M"],
        )
        q_casa_psi, _ = compute_categorical_psi(
            _assign_casa_bucket(baseline_df["CASASharePct"]),
            _assign_casa_bucket(q_slice["CASASharePct"]),
            categories=list(CASA_BUCKET_LABELS),
        )
        q_beta_psi, _ = compute_categorical_psi(
            _assign_beta_bucket(baseline_df["BlendedDepositBeta"]),
            _assign_beta_bucket(q_slice["BlendedDepositBeta"]),
            categories=list(BETA_BUCKET_LABELS),
        )
        qoq_trajectory.append(
            {
                "quarter_label": q_label,
                "funding_archetype_psi": q_arch_psi,
                "casa_share_psi": q_casa_psi,
                "blended_deposit_beta_psi": q_beta_psi,
                "max_psi": round(max(q_arch_psi, q_casa_psi, q_beta_psi), 6),
            }
        )

    max_psi = round(max(arch_psi, casa_psi, beta_psi), 6)
    return {
        "target_quarter": target_quarter,
        "baseline_period": f"{baseline_year} (Q1-Q4 Baseline)",
        "thresholds": {
            "stable_lt": PSI_STABLE_THRESHOLD,
            "watch_lt": PSI_DRIFT_THRESHOLD,
        },
        "max_psi": max_psi,
        "overall_status": classify_psi_status(max_psi),
        "metrics": {
            "funding_archetype": {
                "label": "Funding Archetype (Liability $ Share)",
                "psi": arch_psi,
                "status": classify_psi_status(arch_psi),
                "buckets": arch_breakdown,
            },
            "casa_share": {
                "label": "CASA Share (%) Buckets",
                "psi": casa_psi,
                "status": classify_psi_status(casa_psi),
                "buckets": casa_breakdown,
            },
            "blended_deposit_beta": {
                "label": "Blended Deposit Beta Buckets",
                "psi": beta_psi,
                "status": classify_psi_status(beta_psi),
                "buckets": beta_breakdown,
            },
        },
        "qoq_trajectory": qoq_trajectory,
    }


def generate_psi_drift_chart(psi_report: dict[str, Any], output_path: Path | None = None) -> Path:
    """Render the ALCO Balance-Sheet & Deposit-Beta PSI Drift Monitor PNG (zero-overlap layout)."""
    if output_path is None:
        output_path = IMAGES_DIR / "alco_psi_drift_monitor.png"
    output_path.parent.mkdir(parents=True, exist_ok=True)

    fig = plt.figure(figsize=(13.6, 8.2), dpi=180)
    fig.patch.set_facecolor("#FFFFFF")
    gs = fig.add_gridspec(2, 2, height_ratios=[1.05, 1.0], hspace=0.42, wspace=0.28)

    ax_bar = fig.add_subplot(gs[0, 0])
    ax_dist = fig.add_subplot(gs[0, 1])
    ax_traj = fig.add_subplot(gs[1, :])

    # Panel 1: PSI Summary by Dimension
    metrics = psi_report["metrics"]
    dims = [
        ("Funding Archetype\n(Liability $ Share)", metrics["funding_archetype"]["psi"], metrics["funding_archetype"]["status"]),
        ("CASA Share\n(% Buckets)", metrics["casa_share"]["psi"], metrics["casa_share"]["status"]),
        ("Blended Deposit\nBeta Buckets", metrics["blended_deposit_beta"]["psi"], metrics["blended_deposit_beta"]["status"]),
    ]
    labels = [d[0] for d in dims]
    vals = [d[1] for d in dims]
    colors = [
        "#0D9488" if d[2] == "Stable" else ("#D97706" if d[2] == "Watch" else "#DC2626")
        for d in dims
    ]

    y_pos = np.arange(len(labels))
    bars = ax_bar.barh(y_pos, vals, height=0.52, color=colors, edgecolor="#0F172A", linewidth=0.7)
    ax_bar.axvline(PSI_STABLE_THRESHOLD, color="#D97706", linestyle="--", linewidth=1.4, label="Watch (0.10)")
    ax_bar.axvline(PSI_DRIFT_THRESHOLD, color="#DC2626", linestyle="-", linewidth=1.4, label="Drift (0.25)")
    max_x = max(max(vals) * 1.35, 0.30)
    ax_bar.set_xlim(0, max_x)
    ax_bar.set_yticks(y_pos)
    ax_bar.set_yticklabels(labels, fontsize=9.2, fontweight="bold")
    ax_bar.invert_yaxis()
    ax_bar.set_xlabel("Population Stability Index (PSI)", fontsize=9.8, fontweight="bold", color="#1E293B")
    ax_bar.set_title(
        f"PSI Summary: {psi_report['target_quarter']} vs {psi_report['baseline_period']}",
        fontsize=11.0, fontweight="bold", color="#0F172A", pad=10,
    )
    for bar, val, (_, _, status) in zip(bars, vals, dims):
        ax_bar.text(
            val + max_x * 0.025,
            bar.get_y() + bar.get_height() / 2,
            f"{val:.4f} ({status})",
            va="center", ha="left", fontsize=8.8, fontweight="bold", color="#0F172A",
        )
    ax_bar.grid(True, axis="x", linestyle="--", alpha=0.35)
    ax_bar.legend(loc="lower right", frameon=True, facecolor="#F8FAFC", fontsize=8.4)

    # Panel 2: CASA Share Bucket Distribution Shift
    casa_buckets = metrics["casa_share"]["buckets"]
    short_cats = [b["bucket"].split(" (")[0] for b in casa_buckets]
    base_pcts = [b["baseline_pct"] for b in casa_buckets]
    curr_pcts = [b["current_pct"] for b in casa_buckets]

    bx = np.arange(len(short_cats))
    bw = 0.36
    b_base = ax_dist.bar(bx - bw / 2 - 0.02, base_pcts, bw, label="2024 Baseline (%)", color="#64748B")
    b_curr = ax_dist.bar(bx + bw / 2 + 0.02, curr_pcts, bw, label=f"{psi_report['target_quarter']} (%)", color="#1D4ED8")

    for bars_grp in (b_base, b_curr):
        for bar in bars_grp:
            h = bar.get_height()
            ax_dist.text(
                bar.get_x() + bar.get_width() / 2, h + 1.0,
                f"{h:.1f}%", ha="center", va="bottom", fontsize=7.4, fontweight="bold", color="#1E293B",
            )

    ax_dist.set_xticks(bx)
    ax_dist.set_xticklabels(short_cats, fontsize=9.0, fontweight="bold")
    ax_dist.set_ylabel("Share of Banks (%)", fontsize=9.8, fontweight="bold", color="#1E293B")
    ax_dist.set_title("CASA Share Bucket Shift (2024 Baseline vs 2025-Q4)", fontsize=11.0, fontweight="bold", color="#0F172A", pad=10)
    ax_dist.set_ylim(0, max(max(base_pcts), max(curr_pcts)) + 12)
    ax_dist.grid(True, axis="y", linestyle="--", alpha=0.35)
    ax_dist.legend(loc="upper right", frameon=True, facecolor="#F8FAFC", fontsize=8.5)

    # Panel 3: QoQ PSI Trajectory
    traj = pd.DataFrame(psi_report["qoq_trajectory"])
    qx = np.arange(len(traj))
    ax_traj.axhspan(0, PSI_STABLE_THRESHOLD, color="#DCFCE7", alpha=0.35, label="Stable (<0.10)")
    ax_traj.axhspan(PSI_STABLE_THRESHOLD, PSI_DRIFT_THRESHOLD, color="#FEF3C7", alpha=0.40, label="Watch (0.10-0.25)")
    ax_traj.axhline(PSI_STABLE_THRESHOLD, color="#D97706", linestyle="--", linewidth=1.2)
    ax_traj.axhline(PSI_DRIFT_THRESHOLD, color="#DC2626", linestyle="-", linewidth=1.2)

    ax_traj.plot(
        qx, traj["funding_archetype_psi"], marker="o", linewidth=2.1, color="#0D9488",
        label="Funding Archetype PSI",
    )
    ax_traj.plot(
        qx, traj["casa_share_psi"], marker="s", linewidth=2.1, color="#1D4ED8",
        label="CASA Share PSI",
    )
    ax_traj.plot(
        qx, traj["blended_deposit_beta_psi"], marker="^", linewidth=2.1, color="#DC2626",
        label="Blended Deposit Beta PSI",
    )

    ax_traj.set_xticks(qx)
    ax_traj.set_xticklabels(traj["quarter_label"], fontsize=9.2, fontweight="bold")
    ax_traj.set_ylabel("Quarterly PSI vs 2024", fontsize=9.8, fontweight="bold", color="#1E293B")
    ax_traj.set_xlabel("Reporting Quarter", fontsize=9.8, fontweight="bold", color="#1E293B")
    ax_traj.set_title(
        "Quarter-over-Quarter ALCO PSI Drift Trajectory vs 2024 Baseline",
        fontsize=11.0, fontweight="bold", color="#0F172A", pad=10,
    )
    max_traj_y = max(
        float(traj[["funding_archetype_psi", "casa_share_psi", "blended_deposit_beta_psi"]].max().max()) * 1.25,
        0.28,
    )
    ax_traj.set_ylim(0, max_traj_y)
    ax_traj.grid(True, linestyle="--", alpha=0.35)
    ax_traj.legend(loc="upper left", ncol=5, frameon=True, facecolor="#F8FAFC", fontsize=8.3)

    fig.suptitle(
        "ALCO Balance-Sheet & Deposit-Beta PSI Drift Monitor (Governance & Model Risk)",
        fontsize=13.2, fontweight="bold", color="#0F172A", y=0.98,
    )
    fig.savefig(output_path, dpi=180, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)
    return output_path
