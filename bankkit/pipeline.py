"""End-to-end FDIC Call Report ALM pipeline, DuckDB warehouse build & snapshot writer."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

from bankkit.alm_math import (
    apply_rls_filter,
    compute_archetype_shock_summary,
    compute_bank_quarter_alm_summary,
    compute_basel_curve_shock_summary,
    compute_peer_group_shock_summary,
)
from bankkit.charts import generate_all_charts
from bankkit.config import (
    ASSETS_DIR,
    DOCS_DIR,
    EXPORT_DIR,
    IMAGES_DIR,
    RAW_DATA_DIR,
    SEED,
)
from bankkit.generator import load_or_generate_call_reports
from bankkit.monitoring import compute_alco_psi_report, generate_psi_drift_chart
from bankkit.warehouse import build_duckdb_warehouse, export_star_schema_csvs


def run_pipeline(
    raw_dir: Path = RAW_DATA_DIR,
    export_dir: Path = EXPORT_DIR,
    images_dir: Path = IMAGES_DIR,
    docs_dir: Path = DOCS_DIR,
    assets_dir: Path = ASSETS_DIR,
    seed: int = SEED,
) -> Dict[str, Any]:
    """Execute ingestion, Star Schema build, ALM shock math, exports, charts & snapshot JSON."""
    fact, dim_bank, dim_quarter, dim_asset_class, dim_security_map, source_mode = (
        load_or_generate_call_reports(raw_dir=raw_dir, seed=seed)
    )

    bank_quarter_summary = compute_bank_quarter_alm_summary(
        fact_call_reports=fact,
        dim_bank=dim_bank,
        dim_quarter=dim_quarter,
        dim_asset_class=dim_asset_class,
    )

    latest_quarter = str(dim_quarter.sort_values("QuarterIndex").iloc[-1]["QuarterLabel"])
    peer_shock = compute_peer_group_shock_summary(bank_quarter_summary, quarter_label=latest_quarter)
    archetype_shock = compute_archetype_shock_summary(bank_quarter_summary, quarter_label=latest_quarter)

    # Materialize DuckDB & verify SQL view parity
    conn = build_duckdb_warehouse(fact, dim_bank, dim_quarter, dim_asset_class, dim_security_map)
    duckdb_count = int(conn.execute("SELECT COUNT(*) FROM vw_bank_quarter_alm;").fetchone()[0])
    conn.close()

    exported_csvs = export_star_schema_csvs(
        fact, dim_bank, dim_quarter, dim_asset_class, dim_security_map, bank_quarter_summary, export_dir=export_dir
    )

    chart_paths = generate_all_charts(
        fact, dim_quarter, dim_asset_class, bank_quarter_summary, peer_shock, archetype_shock,
        images_dir=images_dir, docs_dir=docs_dir,
    )

    psi_report = compute_alco_psi_report(
        bank_quarter_summary,
        target_quarter=latest_quarter,
        baseline_year=2024,
    )
    basel_curve_shocks = compute_basel_curve_shock_summary(
        fact_call_reports=fact,
        dim_bank=dim_bank,
        dim_quarter=dim_quarter,
        dim_asset_class=dim_asset_class,
        quarter_label=latest_quarter,
    )
    chart_paths["alco_psi_drift_monitor"] = generate_psi_drift_chart(
        psi_report,
        output_path=images_dir / "alco_psi_drift_monitor.png",
    )

    # Latest quarter aggregate & RLS verification metrics
    q4_df = bank_quarter_summary[bank_quarter_summary["QuarterLabel"] == latest_quarter]
    total_ea = float(q4_df["EarningAssets_M"].sum())
    total_liab = float(q4_df["InterestBearingLiab_M"].sum())
    total_nii_base = float(q4_df["NII_Base_M"].sum())
    total_nii_100 = float(q4_df["NII_Plus100_M"].sum())
    total_nii_200 = float(q4_df["NII_Plus200_M"].sum())

    nim_base_bps = (total_nii_base / total_ea) * 10000.0
    nim_100_bps = (total_nii_100 / total_ea) * 10000.0
    nim_200_bps = (total_nii_200 / total_ea) * 10000.0

    rls_checks: dict[str, dict[str, Any]] = {}
    for email in [
        "west.treasury@bank.in",
        "northeast.treasury@bank.in",
        "midwest.treasury@bank.in",
        "south.treasury@bank.in",
        "cro@bank.in",
    ]:
        filtered = apply_rls_filter(q4_df, email, dim_security_map)
        rls_checks[email] = {
            "visible_banks": int(filtered["BankID"].nunique()),
            "visible_peer_groups": sorted(filtered["PeerGroup"].unique().tolist()),
        }

    compressing_banks_200 = int((q4_df["NIM_Delta_Plus200_Bps"] < 0).sum())
    expanding_banks_200 = int((q4_df["NIM_Delta_Plus200_Bps"] > 0).sum())

    snapshot: Dict[str, Any] = {
        "source_mode": source_mode,
        "seed": seed,
        "latest_quarter": latest_quarter,
        "dimensions": {
            "banks": int(len(dim_bank)),
            "quarters": int(len(dim_quarter)),
            "asset_classes": int(len(dim_asset_class)),
            "peer_groups": int(len(dim_security_map)),
            "fact_rows": int(len(fact)),
            "duckdb_vw_bank_quarter_rows": duckdb_count,
        },
        "enterprise_latest_quarter": {
            "earning_assets_usd_m": round(total_ea, 2),
            "interest_bearing_liab_usd_m": round(total_liab, 2),
            "nii_base_usd_m": round(total_nii_base, 2),
            "nii_plus100_usd_m": round(total_nii_100, 2),
            "nii_plus200_usd_m": round(total_nii_200, 2),
            "nim_base_bps": round(nim_base_bps, 2),
            "nim_plus100_bps": round(nim_100_bps, 2),
            "nim_plus200_bps": round(nim_200_bps, 2),
            "nim_delta_plus100_bps": round(nim_100_bps - nim_base_bps, 2),
            "nim_delta_plus200_bps": round(nim_200_bps - nim_base_bps, 2),
            "blended_deposit_beta": round(float(q4_df["WeightedLiabBeta_Num"].sum() / total_liab), 4),
            "banks_compressing_plus200": compressing_banks_200,
            "banks_expanding_plus200": expanding_banks_200,
        },
        "peer_group_shocks": [
            {
                "peer_group": str(r["PeerGroup"]),
                "bank_count": int(r["BankCount"]),
                "casa_share_pct": round(float(r["CASASharePct"]), 2),
                "blended_deposit_beta": round(float(r["BlendedDepositBeta"]), 4),
                "nim_base_bps": round(float(r["NIM_Base_Bps"]), 2),
                "nim_plus100_bps": round(float(r["NIM_Plus100_Bps"]), 2),
                "nim_plus200_bps": round(float(r["NIM_Plus200_Bps"]), 2),
                "nim_delta_plus100_bps": round(float(r["NIM_Delta_Plus100_Bps"]), 2),
                "nim_delta_plus200_bps": round(float(r["NIM_Delta_Plus200_Bps"]), 2),
            }
            for _, r in peer_shock.iterrows()
        ],
        "funding_archetype_shocks": [
            {
                "funding_archetype": str(r["FundingArchetype"]),
                "bank_count": int(r["BankCount"]),
                "casa_share_pct": round(float(r["CASASharePct"]), 2),
                "blended_deposit_beta": round(float(r["BlendedDepositBeta"]), 4),
                "nim_base_bps": round(float(r["NIM_Base_Bps"]), 2),
                "nim_plus100_bps": round(float(r["NIM_Plus100_Bps"]), 2),
                "nim_plus200_bps": round(float(r["NIM_Plus200_Bps"]), 2),
                "nim_delta_plus100_bps": round(float(r["NIM_Delta_Plus100_Bps"]), 2),
                "nim_delta_plus200_bps": round(float(r["NIM_Delta_Plus200_Bps"]), 2),
            }
            for _, r in archetype_shock.iterrows()
        ],
        "rls_verification": rls_checks,
        "basel_curve_shocks": basel_curve_shocks,
        "alco_psi_drift": psi_report,
        "exported_csv_count": len(exported_csvs),
        "generated_chart_count": len(chart_paths),
    }

    assets_dir.mkdir(parents=True, exist_ok=True)
    snapshot_path = assets_dir / "readout_snapshot.json"
    snapshot_path.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
    return snapshot


def main() -> None:
    snapshot = run_pipeline()
    print(json.dumps(snapshot, indent=2))


if __name__ == "__main__":
    main()
