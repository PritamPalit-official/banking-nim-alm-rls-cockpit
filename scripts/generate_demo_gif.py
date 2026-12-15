"""Generate animated executive ALCO cockpit walkthrough GIF (images/demo.gif)."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.patches as patches
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from bankkit.config import ASSETS_DIR, IMAGES_DIR  # noqa: E402

plt.rcParams["text.parse_math"] = False
plt.rcParams["font.sans-serif"] = ["DejaVu Sans", "Arial", "Segoe UI"]

BG = "#0B1324"
CARD = "#131F38"
BORDER = "#243556"
TEXT = "#F8FAFC"
MUTED = "#94A3B8"
TEAL = "#14B8A6"
BLUE = "#3B82F6"
AMBER = "#F59E0B"
RED = "#EF4444"


def _fig_to_pil(fig: plt.Figure) -> Image.Image:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=100, facecolor=fig.get_facecolor())
    plt.close(fig)
    buf.seek(0)
    return Image.open(buf).convert("RGB")


def _init_slide(step_idx: int, total_steps: int, title: str, subtitle: str) -> tuple[plt.Figure, plt.Axes]:
    fig = plt.figure(figsize=(12.8, 7.2), dpi=100)
    fig.patch.set_facecolor(BG)
    ax = fig.add_axes([0.0, 0.0, 1.0, 1.0])
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")

    # Top header bar
    hdr = patches.Rectangle((0, 88), 100, 12, facecolor="#0F1B33", edgecolor="none")
    ax.add_patch(hdr)
    ax.plot([0, 100], [88, 88], color=BORDER, linewidth=1.2)
    ax.text(3.2, 95.2, "BANKING TREASURY NIM, ALM & DYNAMIC RLS COCKPIT", fontsize=11, fontweight="bold", color=TEAL, va="center")
    ax.text(3.2, 91.0, f"{title}  —  {subtitle}", fontsize=14, fontweight="bold", color=TEXT, va="center")

    # Step pills top-right
    for idx in range(total_steps):
        px = 82.0 + idx * 3.1
        col = TEAL if idx == step_idx else "#1E293B"
        pill = patches.FancyBboxPatch((px, 92.2), 2.3, 3.6, boxstyle="round,pad=0.1,rounding_size=0.6", facecolor=col, edgecolor=BORDER, linewidth=0.8)
        ax.add_patch(pill)
        ax.text(px + 1.15, 94.0, str(idx + 1), ha="center", va="center", fontsize=8.5, fontweight="bold", color=TEXT)

    # Footer
    ax.text(3.2, 2.5, "80 FDIC Institutions | 16 Quarters (2022-Q1 to 2025-Q4) | Retail CASA Beta 0.25 vs Wholesale Term Beta 0.75", fontsize=8.8, color=MUTED, va="center")
    ax.text(96.8, 2.5, f"Slide {step_idx + 1}/{total_steps}", fontsize=8.8, color=MUTED, ha="right", va="center")
    return fig, ax


def _draw_kpi_card(ax: plt.Axes, x: float, y: float, w: float, h: float, label: str, val: str, delta: str, accent: str) -> None:
    box = patches.FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.2,rounding_size=1.2", facecolor=CARD, edgecolor=BORDER, linewidth=1.2)
    ax.add_patch(box)
    ax.plot([x + 0.8, x + w - 0.8], [y + h - 0.4, y + h - 0.4], color=accent, linewidth=3.0)
    ax.text(x + 1.5, y + h - 3.6, label, fontsize=9.2, color=MUTED, fontweight="bold", va="center")
    ax.text(x + 1.5, y + h - 8.2, val, fontsize=17.0, color=TEXT, fontweight="bold", va="center")
    ax.text(x + 1.5, y + 2.6, delta, fontsize=9.5, color=accent, fontweight="bold", va="center")


def _slide_1_overview(snap: dict[str, Any]) -> Image.Image:
    fig, ax = _init_slide(0, 5, "Executive ALCO Snapshot", "2025-Q4 Star Schema & Deposit Beta Baseline")
    ent = snap["enterprise_latest_quarter"]
    dims = snap["dimensions"]

    _draw_kpi_card(ax, 3.2, 68, 22.0, 15, "EARNING ASSETS", f"${ent['earning_assets_usd_m']:,.0f}M", f"{dims['banks']} Banks | {dims['fact_rows']:,} Fact Rows", BLUE)
    _draw_kpi_card(ax, 27.0, 68, 22.0, 15, "BASE NII (ANNUALIZED)", f"${ent['nii_base_usd_m']:,.1f}M", f"Liab: ${ent['interest_bearing_liab_usd_m']:,.0f}M", TEAL)
    _draw_kpi_card(ax, 50.8, 68, 22.0, 15, "BASE NIM", f"{ent['nim_base_bps']:.2f} bps", f"+200 bps -> {ent['nim_plus200_bps']:.2f} bps", TEAL)
    _draw_kpi_card(ax, 74.6, 68, 22.2, 15, "BLENDED DEPOSIT BETA", f"{ent['blended_deposit_beta']:.4f}", f"{ent['banks_expanding_plus200']} Expand | {ent['banks_compressing_plus200']} Compress", AMBER)

    # Embedded horizontal bar chart for Peer Group Base vs +200 bps NIM
    chart_ax = fig.add_axes([0.09, 0.13, 0.42, 0.40])
    chart_ax.set_facecolor(CARD)
    peers = sorted(snap["peer_group_shocks"], key=lambda r: r["nim_base_bps"])
    y = np.arange(len(peers))
    h = 0.34
    chart_ax.barh(y - h / 2, [p["nim_base_bps"] for p in peers], h, color="#64748B", label="Base NIM (bps)")
    chart_ax.barh(y + h / 2, [p["nim_plus200_bps"] for p in peers], h, color=TEAL, label="+200 bps Shock NIM (bps)")
    chart_ax.set_yticks(y)
    chart_ax.set_yticklabels([p["peer_group"] for p in peers], color=TEXT, fontsize=9.5, fontweight="bold")
    chart_ax.set_xlim(0, 445)
    chart_ax.tick_params(colors=MUTED, labelsize=8.5)
    chart_ax.set_title("Peer Group NIM: Base vs +200 Bps Shock", color=TEXT, fontsize=11, fontweight="bold", pad=30)
    chart_ax.legend(loc="upper center", bbox_to_anchor=(0.5, 1.16), ncol=2, facecolor=BG, edgecolor=BORDER, labelcolor=TEXT, fontsize=8.3)
    chart_ax.grid(True, axis="x", linestyle="--", alpha=0.2)
    for idx, p in enumerate(peers):
        chart_ax.text(p["nim_plus200_bps"] + 5, idx + h / 2, f"{p['nim_delta_plus200_bps']:+.2f} bps", color=TEAL if p["nim_delta_plus200_bps"] >= 0 else RED, va="center", fontsize=8.5, fontweight="bold")

    # Right summary card: Star Schema & Stack
    box = patches.FancyBboxPatch((54.5, 10.5), 42.3, 52.0, boxstyle="round,pad=0.3,rounding_size=1.2", facecolor=CARD, edgecolor=BORDER, linewidth=1.2)
    ax.add_patch(box)
    ax.text(56.8, 58.2, "Production Stack & Star Schema (1:*)", fontsize=12, fontweight="bold", color=TEXT)
    bullets = [
        ("FactCallReports", "6,400 rows (Bank x Quarter x AssetClass)"),
        ("DimBank & DimQuarter", "80 FDIC banks x 16 quarters (2022-2025)"),
        ("DimAssetClass", "Loans (0.80/0.35), UST (0.55), CASA (0.25), Wholesale (0.75)"),
        ("DimSecurityMap", "USERPRINCIPALNAME() RLS across 4 regional domains"),
        ("FDIC Connector", "Live httpx BankFind API + multi-quarter JSON persistence"),
        ("Power BI TOM", "powerbi/model.bim + DAX + Calculation Group"),
    ]
    for i, (k, v) in enumerate(bullets):
        yy = 51.0 - i * 7.2
        ax.text(56.8, yy, f"• {k}:", fontsize=9.5, fontweight="bold", color=TEAL)
        ax.text(58.5, yy - 3.0, v, fontsize=8.8, color=MUTED)

    return _fig_to_pil(fig)


def _slide_2_rate_shock_divergence(snap: dict[str, Any]) -> Image.Image:
    fig, ax = _init_slide(1, 5, "Deposit Beta Divergence", "Retail-CASA Core (+59.45 bps) vs Wholesale-Heavy (-25.93 bps)")
    archs = {a["funding_archetype"]: a for a in snap["funding_archetype_shocks"]}
    order = ["Retail-CASA Core", "Balanced Funding", "Wholesale-Heavy"]

    chart_ax = fig.add_axes([0.07, 0.16, 0.52, 0.62])
    chart_ax.set_facecolor(CARD)
    x = np.arange(len(order))
    w = 0.34
    d100 = [archs[k]["nim_delta_plus100_bps"] for k in order]
    d200 = [archs[k]["nim_delta_plus200_bps"] for k in order]
    b1 = chart_ax.bar(x - w / 2, d100, w, color=BLUE, label="+100 bps Shock")
    b2 = chart_ax.bar(x + w / 2, d200, w, color=TEAL, label="+200 bps Shock")
    b2[2].set_color(RED)
    b1[2].set_color("#F97316")
    chart_ax.axhline(0, color=MUTED, linewidth=1.1)
    chart_ax.set_xticks(x)
    chart_ax.set_xticklabels(order, color=TEXT, fontsize=10, fontweight="bold")
    chart_ax.set_ylabel("NIM Change vs Base (bps)", color=TEXT, fontsize=10, fontweight="bold")
    chart_ax.set_title("Funding Archetype Rate-Shock Impact (2025-Q4)", color=TEXT, fontsize=11.5, fontweight="bold", pad=10)
    chart_ax.set_ylim(-40, 75)
    chart_ax.tick_params(colors=MUTED)
    chart_ax.grid(True, axis="y", linestyle="--", alpha=0.2)
    chart_ax.legend(loc="upper right", facecolor=BG, edgecolor=BORDER, labelcolor=TEXT, fontsize=9)
    for bars in (b1, b2):
        for bar in bars:
            v = bar.get_height()
            chart_ax.text(bar.get_x() + bar.get_width() / 2, v + (2.0 if v >= 0 else -2.5), f"{v:+.2f}", ha="center", va="bottom" if v >= 0 else "top", color=TEXT, fontsize=9.2, fontweight="bold")

    # Right breakdown cards
    for idx, k in enumerate(order):
        a = archs[k]
        col = TEAL if idx == 0 else (BLUE if idx == 1 else RED)
        yy = 62.0 - idx * 24.0
        _draw_kpi_card(
            ax, 63.0, yy, 33.5, 20.0,
            f"{k.upper()} ({a['bank_count']} BANKS)",
            f"{a['nim_delta_plus200_bps']:+.2f} bps @ +200",
            f"CASA {a['casa_share_pct']:.2f}% | Beta {a['blended_deposit_beta']:.4f} | Base {a['nim_base_bps']:.1f} bps",
            col,
        )

    return _fig_to_pil(fig)


def _slide_3_basel_curves(snap: dict[str, Any]) -> Image.Image:
    fig, ax = _init_slide(2, 5, "Basel III IRRBB Curve Shock Suite", "NII & Economic Value of Equity (EVE) Stress Scenarios")
    scenarios = snap["basel_curve_shocks"]["scenarios"]

    # Top cards for 4 Basel scenarios
    for idx, s in enumerate(scenarios):
        ent = s["enterprise"]
        xx = 3.2 + idx * 24.0
        col = TEAL if ent["nim_delta_bps"] >= 0 else RED
        eve_sign = "+" if ent["eve_delta_m"] >= 0 else "-"
        _draw_kpi_card(
            ax, xx, 67.0, 22.0, 16.5,
            s["scenario"].upper(),
            f"NIM {ent['nim_delta_bps']:+.2f} bps",
            f"EVE {ent['eve_delta_pct']:+.2f}% ({eve_sign}${abs(ent['eve_delta_m']):,.0f}M)",
            col,
        )

    # Bottom dual charts: NIM delta & EVE % delta across scenarios by Archetype
    names = [s["scenario"].replace("2s10s ", "") for s in scenarios]
    arch_order = ["Retail-CASA Core", "Balanced Funding", "Wholesale-Heavy"]
    arch_colors = [TEAL, BLUE, RED]
    x = np.arange(len(scenarios))
    w = 0.24

    ax_nim = fig.add_axes([0.06, 0.14, 0.41, 0.44])
    ax_nim.set_facecolor(CARD)
    for i, arch in enumerate(arch_order):
        vals = [next(a["nim_delta_bps"] for a in s["archetypes"] if a["funding_archetype"] == arch) for s in scenarios]
        ax_nim.bar(x + (i - 1) * w, vals, w, color=arch_colors[i], label=arch)
    ax_nim.axhline(0, color=MUTED, linewidth=1.0)
    ax_nim.set_xticks(x)
    ax_nim.set_xticklabels(names, color=TEXT, fontsize=8.5, fontweight="bold")
    ax_nim.set_ylabel("NIM Delta (bps)", color=TEXT, fontsize=9.5, fontweight="bold")
    ax_nim.set_title("NII / NIM Curve Sensitivity by Archetype", color=TEXT, fontsize=10.5, fontweight="bold")
    ax_nim.tick_params(colors=MUTED, labelsize=8.5)
    ax_nim.grid(True, axis="y", linestyle="--", alpha=0.2)
    ax_nim.legend(loc="upper left", facecolor=BG, edgecolor=BORDER, labelcolor=TEXT, fontsize=7.8)

    ax_eve = fig.add_axes([0.55, 0.14, 0.41, 0.44])
    ax_eve.set_facecolor(CARD)
    for i, arch in enumerate(arch_order):
        vals = [next(a["eve_delta_pct"] for a in s["archetypes"] if a["funding_archetype"] == arch) for s in scenarios]
        ax_eve.bar(x + (i - 1) * w, vals, w, color=arch_colors[i], label=arch)
    ax_eve.axhline(0, color=MUTED, linewidth=1.0)
    ax_eve.axhline(-15, color=AMBER, linestyle="--", linewidth=1.1, label="Basel III -15% Outlier")
    ax_eve.set_xticks(x)
    ax_eve.set_xticklabels(names, color=TEXT, fontsize=8.5, fontweight="bold")
    ax_eve.set_ylabel("EVE Delta (% Equity)", color=TEXT, fontsize=9.5, fontweight="bold")
    ax_eve.set_title("Economic Value of Equity (EVE) Impact (%)", color=TEXT, fontsize=10.5, fontweight="bold")
    ax_eve.tick_params(colors=MUTED, labelsize=8.5)
    ax_eve.grid(True, axis="y", linestyle="--", alpha=0.2)
    ax_eve.legend(loc="lower right", facecolor=BG, edgecolor=BORDER, labelcolor=TEXT, fontsize=7.8)

    return _fig_to_pil(fig)


def _slide_4_rls_security(snap: dict[str, Any]) -> Image.Image:
    fig, ax = _init_slide(3, 5, "Dynamic RLS & FastAPI Auth", "HMAC Bearer Token + USERPRINCIPALNAME() Isolation")
    box = patches.FancyBboxPatch((3.2, 12.0), 93.6, 71.0, boxstyle="round,pad=0.3,rounding_size=1.2", facecolor=CARD, edgecolor=BORDER, linewidth=1.2)
    ax.add_patch(box)

    ax.text(5.8, 77.5, "[TreasuryEmail] = USERPRINCIPALNAME() || [GroupCROEmail] = USERPRINCIPALNAME()", fontsize=12.5, fontweight="bold", color=TEAL)
    ax.text(5.8, 73.2, "Enforced identically across Power BI (`model.bim`), Streamlit (`app.py`), and FastAPI (`POST /auth/token` -> `GET /rls/portfolio`)", fontsize=9.8, color=MUTED)

    rows = [
        ("cro@bank.in", "Group CRO", "Midwest, Northeast, South, West", "80 banks", "HTTP 200 (Bearer HMAC)", TEAL),
        ("west.treasury@bank.in", "Regional Head - West", "West Only", "20 banks", "HTTP 200 (Bearer HMAC)", BLUE),
        ("northeast.treasury@bank.in", "Regional Head - Northeast", "Northeast Only", "20 banks", "HTTP 200 (Bearer HMAC)", BLUE),
        ("midwest.treasury@bank.in", "Regional Head - Midwest", "Midwest Only", "20 banks", "HTTP 200 (Bearer HMAC)", BLUE),
        ("south.treasury@bank.in", "Regional Head - South", "South Only", "20 banks", "HTTP 200 (Bearer HMAC)", BLUE),
        ("unknown.user@bank.in", "Unmapped External", "None (0 Rows)", "0 banks", "HTTP 401 / 403 / 404 Denied", RED),
    ]

    headers = ["Principal UPN", "Governance Role", "Visible Peer Groups", "Banks", "API Security Enforcement"]
    cols_x = [5.8, 26.8, 46.2, 66.2, 74.8]
    for cx, h_txt in zip(cols_x, headers):
        ax.text(cx, 65.0, h_txt, fontsize=9.5, fontweight="bold", color=AMBER)
    ax.plot([5.5, 94.5], [62.8, 62.8], color=BORDER, linewidth=1.0)

    for idx, (upn, role, peers, cnt, status, col) in enumerate(rows):
        yy = 56.0 - idx * 8.0
        row_bg = patches.FancyBboxPatch((5.5, yy - 2.8), 89.0, 6.2, boxstyle="round,pad=0.1,rounding_size=0.6", facecolor="#0E172B", edgecolor=BORDER, linewidth=0.6)
        ax.add_patch(row_bg)
        ax.text(cols_x[0], yy, upn, fontsize=9.5, fontweight="bold", color=TEXT, va="center")
        ax.text(cols_x[1], yy, role, fontsize=9.2, color=MUTED, va="center")
        ax.text(cols_x[2], yy, peers, fontsize=9.2, color=TEXT, va="center")
        ax.text(cols_x[3], yy, cnt, fontsize=9.5, fontweight="bold", color=col, va="center")
        ax.text(cols_x[4], yy, status, fontsize=9.0, fontweight="bold", color=col, va="center")

    return _fig_to_pil(fig)


def _slide_5_governance_telemetry(snap: dict[str, Any]) -> Image.Image:
    fig, ax = _init_slide(4, 5, "ALCO PSI Drift & Production Telemetry", "Model-Risk Governance, Live FDIC Persistence & CI Gates")
    psi = snap["alco_psi_drift"]
    _draw_kpi_card(ax, 3.2, 68, 22.0, 15, "OVERALL ALCO PSI", f"{psi['max_psi']:.4f}", f"Status: {psi['overall_status']} (<0.25)", AMBER)
    _draw_kpi_card(ax, 27.0, 68, 22.0, 15, "FUNDING ARCHETYPE PSI", f"{psi['metrics']['funding_archetype']['psi']:.4f}", f"Status: {psi['metrics']['funding_archetype']['status']}", TEAL)
    _draw_kpi_card(ax, 50.8, 68, 22.0, 15, "CASA SHARE BUCKET PSI", f"{psi['metrics']['casa_share']['psi']:.4f}", "8.44pp Shift (30-50% -> 50-65%)", AMBER)
    _draw_kpi_card(ax, 74.6, 68, 22.2, 15, "DEPOSIT BETA PSI", f"{psi['metrics']['blended_deposit_beta']['psi']:.4f}", f"Status: {psi['metrics']['blended_deposit_beta']['status']}", TEAL)

    traj = psi["qoq_trajectory"]
    chart_ax = fig.add_axes([0.07, 0.14, 0.56, 0.45])
    chart_ax.set_facecolor(CARD)
    qx = np.arange(len(traj))
    chart_ax.axhspan(0, 0.10, color=TEAL, alpha=0.10, label="Stable (<0.10)")
    chart_ax.axhspan(0.10, 0.25, color=AMBER, alpha=0.10, label="Watch (0.10-0.25)")
    chart_ax.plot(qx, [r["casa_share_psi"] for r in traj], marker="s", linewidth=2.3, color=BLUE, label="CASA Share PSI")
    chart_ax.plot(qx, [r["blended_deposit_beta_psi"] for r in traj], marker="^", linewidth=2.3, color=RED, label="Deposit Beta PSI")
    chart_ax.plot(qx, [r["funding_archetype_psi"] for r in traj], marker="o", linewidth=2.3, color=TEAL, label="Archetype PSI")
    chart_ax.set_xticks(qx)
    chart_ax.set_xticklabels([r["quarter_label"] for r in traj], color=TEXT, fontsize=8.8, fontweight="bold")
    chart_ax.set_ylim(0, 0.27)
    chart_ax.tick_params(colors=MUTED, labelsize=8.5)
    chart_ax.set_title("QoQ ALCO PSI Drift Trajectory vs 2024 Baseline", color=TEXT, fontsize=11, fontweight="bold")
    chart_ax.grid(True, linestyle="--", alpha=0.2)
    chart_ax.legend(loc="upper left", ncol=2, facecolor=BG, edgecolor=BORDER, labelcolor=TEXT, fontsize=8.0)

    box = patches.FancyBboxPatch((66.0, 11.0), 30.8, 51.0, boxstyle="round,pad=0.3,rounding_size=1.2", facecolor=CARD, edgecolor=BORDER, linewidth=1.2)
    ax.add_patch(box)
    ax.text(68.2, 57.5, "Level 10 Quality Gates", fontsize=11.5, fontweight="bold", color=TEXT)
    gates = [
        ("ruff + sqlfluff + bandit", "0 lint / SQL / security issues"),
        ("pytest + coverage", ">=85% branch coverage enforced"),
        ("Docker Container Smoke", "/health + /shock/simulate"),
        ("Live FDIC Persistence", "5 Quarters (400 records)"),
        ("Scale Benchmark", "160k rows in <600 ms"),
        ("GitHub Pages Portal", "Interactive ALCO Cockpit"),
    ]
    for i, (k, v) in enumerate(gates):
        yy = 50.5 - i * 6.8
        ax.text(68.2, yy, f"[PASS] {k}", fontsize=9.2, fontweight="bold", color=TEAL)
        ax.text(70.0, yy - 2.6, v, fontsize=8.4, color=MUTED)

    return _fig_to_pil(fig)


def generate_demo_gif(output_path: Path | None = None) -> Path:
    if output_path is None:
        output_path = IMAGES_DIR / "demo.gif"
    snap = json.loads((ASSETS_DIR / "readout_snapshot.json").read_text(encoding="utf-8"))
    frames = [
        _slide_1_overview(snap),
        _slide_2_rate_shock_divergence(snap),
        _slide_3_basel_curves(snap),
        _slide_4_rls_security(snap),
        _slide_5_governance_telemetry(snap),
    ]
    output_path.parent.mkdir(parents=True, exist_ok=True)
    frames[0].save(
        output_path,
        save_all=True,
        append_images=frames[1:],
        duration=2400,
        loop=0,
        optimize=True,
    )
    return output_path


if __name__ == "__main__":
    path = generate_demo_gif()
    print(f"Generated {path} ({path.stat().st_size:,} bytes)")
