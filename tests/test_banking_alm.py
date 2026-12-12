"""Pytest suite for Star Schema integrity, Deposit Beta rate-shock math, DuckDB SQL & Dynamic RLS."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from bankkit.alm_math import (
    apply_rls_filter,
    compute_archetype_shock_summary,
    compute_bank_quarter_alm_summary,
    compute_peer_group_shock_summary,
    compute_shock_interest_flow,
)
from bankkit.config import ASSET_CLASSES, BANKS_PER_PEER, NUM_BANKS, PEER_GROUPS, QUARTERS
from bankkit.generator import load_or_generate_call_reports
from bankkit.pipeline import run_pipeline
from bankkit.warehouse import build_duckdb_warehouse


@pytest.fixture(scope="module")
def star_schema_bundle():
    fact, dim_bank, dim_quarter, dim_asset_class, dim_security_map, source_mode = (
        load_or_generate_call_reports()
    )
    summary = compute_bank_quarter_alm_summary(fact, dim_bank, dim_quarter, dim_asset_class)
    return {
        "fact": fact,
        "dim_bank": dim_bank,
        "dim_quarter": dim_quarter,
        "dim_asset_class": dim_asset_class,
        "dim_security_map": dim_security_map,
        "summary": summary,
        "source_mode": source_mode,
    }


def test_star_schema_dimensions_and_referential_integrity(star_schema_bundle) -> None:
    fact = star_schema_bundle["fact"]
    dim_bank = star_schema_bundle["dim_bank"]
    dim_quarter = star_schema_bundle["dim_quarter"]
    dim_asset_class = star_schema_bundle["dim_asset_class"]
    dim_security_map = star_schema_bundle["dim_security_map"]

    assert len(dim_bank) == NUM_BANKS
    assert len(dim_quarter) == len(QUARTERS)
    assert len(dim_asset_class) == len(ASSET_CLASSES)
    assert len(dim_security_map) == len(PEER_GROUPS)
    assert len(fact) == NUM_BANKS * len(QUARTERS) * len(ASSET_CLASSES)

    # Primary key uniqueness
    assert dim_bank["BankID"].is_unique
    assert dim_bank["FDICCertID"].is_unique
    assert dim_quarter["QuarterID"].is_unique
    assert dim_asset_class["AssetClassID"].is_unique
    assert dim_security_map["PeerGroup"].is_unique
    assert fact["CallReportLineID"].is_unique

    # 1:* Foreign key referential integrity
    assert set(fact["BankID"]).issubset(set(dim_bank["BankID"]))
    assert set(fact["QuarterID"]).issubset(set(dim_quarter["QuarterID"]))
    assert set(fact["AssetClassID"]).issubset(set(dim_asset_class["AssetClassID"]))
    assert set(fact["PeerGroup"]).issubset(set(dim_security_map["PeerGroup"]))
    assert (fact["AverageBalanceUSD_M"] >= 0).all()


def test_deposit_beta_constants_and_shock_formula() -> None:
    beta_by_class = {spec.name: spec.repricing_beta for spec in ASSET_CLASSES}
    assert beta_by_class["Retail CASA Deposits"] == pytest.approx(0.25)
    assert beta_by_class["Wholesale Term Deposits"] == pytest.approx(0.75)
    assert beta_by_class["Commercial Loans"] == pytest.approx(0.80)
    assert beta_by_class["Mortgage Loans"] == pytest.approx(0.35)

    # Direct analytical verification on $1,000M Retail CASA vs $1,000M Wholesale Term under +200 Bps
    bal = pd.Series([1000.0, 1000.0])
    base_rate = pd.Series([1.0, 3.0])
    beta = pd.Series([0.25, 0.75])
    side = pd.Series(["Liability", "Liability"])

    shock_200 = compute_shock_interest_flow(bal, base_rate, beta, side, shock_bps=200)
    # CASA shocked rate = 1.0 + 0.25 * 2.0 = 1.50% -> -$15.0M
    # Wholesale shocked rate = 3.0 + 0.75 * 2.0 = 4.50% -> -$45.0M
    assert shock_200.iloc[0] == pytest.approx(-15.0)
    assert shock_200.iloc[1] == pytest.approx(-45.0)


def test_nim_compression_wholesale_vs_casa_expansion(star_schema_bundle) -> None:
    summary = star_schema_bundle["summary"]
    arch = compute_archetype_shock_summary(summary, quarter_label="2025-Q4").set_index("FundingArchetype")

    # Retail-CASA Core expands NIM under +100 / +200 bps shocks; Wholesale-Heavy compresses
    assert arch.loc["Retail-CASA Core", "BlendedDepositBeta"] < 0.45
    assert arch.loc["Wholesale-Heavy", "BlendedDepositBeta"] > 0.60
    assert arch.loc["Retail-CASA Core", "NIM_Delta_Plus100_Bps"] > 0.0
    assert arch.loc["Retail-CASA Core", "NIM_Delta_Plus200_Bps"] > 0.0
    assert arch.loc["Wholesale-Heavy", "NIM_Delta_Plus100_Bps"] < 0.0
    assert arch.loc["Wholesale-Heavy", "NIM_Delta_Plus200_Bps"] < 0.0

    # Northeast (wholesale-skewed) has lower CASA share and worse +200 Bps NIM delta than Midwest (CASA-rich)
    peers = compute_peer_group_shock_summary(summary, quarter_label="2025-Q4").set_index("PeerGroup")
    assert peers.loc["Northeast", "CASASharePct"] < peers.loc["Midwest", "CASASharePct"]
    assert peers.loc["Northeast", "NIM_Delta_Plus200_Bps"] < peers.loc["Midwest", "NIM_Delta_Plus200_Bps"]


def test_dynamic_rls_userprincipalname_isolation(star_schema_bundle) -> None:
    summary = star_schema_bundle["summary"]
    dim_security_map = star_schema_bundle["dim_security_map"]
    q4 = summary[summary["QuarterLabel"] == "2025-Q4"]

    for peer in PEER_GROUPS:
        email = f"{peer.lower()}.treasury@bank.in"
        filtered = apply_rls_filter(q4, email, dim_security_map)
        assert filtered["BankID"].nunique() == BANKS_PER_PEER
        assert set(filtered["PeerGroup"].unique()) == {peer}

    # Case-insensitive & whitespace-trimmed UPN match for Group CRO
    cro_view = apply_rls_filter(q4, "  CRO@BANK.IN ", dim_security_map)
    assert cro_view["BankID"].nunique() == NUM_BANKS
    assert set(cro_view["PeerGroup"].unique()) == set(PEER_GROUPS)

    # Unauthorized principal sees zero rows
    unauth = apply_rls_filter(q4, "intruder@external.com", dim_security_map)
    assert len(unauth) == 0


def test_duckdb_warehouse_parity_with_python(star_schema_bundle) -> None:
    fact = star_schema_bundle["fact"]
    dim_bank = star_schema_bundle["dim_bank"]
    dim_quarter = star_schema_bundle["dim_quarter"]
    dim_asset_class = star_schema_bundle["dim_asset_class"]
    dim_security_map = star_schema_bundle["dim_security_map"]
    summary = star_schema_bundle["summary"]

    conn = build_duckdb_warehouse(fact, dim_bank, dim_quarter, dim_asset_class, dim_security_map)
    sql_df = conn.execute(
        "SELECT BankID, QuarterID, NIM_Base_Bps, NIM_Delta_Plus200_Bps, BlendedDepositBeta "
        "FROM vw_bank_quarter_alm ORDER BY BankID, QuarterID;"
    ).df()
    conn.close()

    py_df = summary.sort_values(["BankID", "QuarterID"]).reset_index(drop=True)
    assert len(sql_df) == len(py_df) == NUM_BANKS * len(QUARTERS)
    assert sql_df["NIM_Base_Bps"].to_numpy() == pytest.approx(py_df["NIM_Base_Bps"].to_numpy(), abs=1e-4)
    assert sql_df["NIM_Delta_Plus200_Bps"].to_numpy() == pytest.approx(
        py_df["NIM_Delta_Plus200_Bps"].to_numpy(), abs=1e-4
    )
    assert sql_df["BlendedDepositBeta"].to_numpy() == pytest.approx(
        py_df["BlendedDepositBeta"].to_numpy(), abs=1e-4
    )


def test_pipeline_end_to_end_outputs(tmp_path: Path) -> None:
    snapshot = run_pipeline(
        export_dir=tmp_path / "export",
        images_dir=tmp_path / "images",
        docs_dir=tmp_path / "docs",
        assets_dir=tmp_path / "assets",
    )
    assert snapshot["dimensions"]["banks"] == NUM_BANKS
    assert snapshot["dimensions"]["fact_rows"] == NUM_BANKS * len(QUARTERS) * len(ASSET_CLASSES)
    assert snapshot["exported_csv_count"] == 6
    assert snapshot["generated_chart_count"] == 5
    assert (tmp_path / "assets" / "readout_snapshot.json").exists()
    assert (tmp_path / "docs" / "star_schema_diagram.png").exists()
    assert (tmp_path / "images" / "rate_shock_nim_impact.png").exists()
