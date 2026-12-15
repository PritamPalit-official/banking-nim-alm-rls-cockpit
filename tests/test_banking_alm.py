"""Pytest suite for Star Schema, Deposit Beta math, DuckDB SQL, RLS, FDIC API, FastAPI & PSI Drift."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from api import _create_bearer_token, app
from bankkit.alm_math import (
    BASEL_CURVE_SCENARIOS,
    apply_rls_filter,
    compute_archetype_shock_summary,
    compute_bank_quarter_alm_summary,
    compute_basel_curve_shock_bank_frame,
    compute_basel_curve_shock_summary,
    compute_peer_group_shock_summary,
    compute_shock_interest_flow,
)
from bankkit.config import ASSET_CLASSES, BANKS_PER_PEER, NUM_BANKS, PEER_GROUPS, PROJECT_ROOT, QUARTERS
from bankkit.fdic_api import (
    FDICBankFindClient,
    build_offline_fdic_mock_transport,
    map_fdic_records_to_fact_call_reports,
    refresh_fdic_multi_quarter_snapshot,
    repdte_to_quarter_id,
    state_to_peer_group,
)
from bankkit.fdic_api import main as fdic_cli_main
from bankkit.generator import load_or_generate_call_reports
from bankkit.monitoring import (
    classify_psi_status,
    compute_alco_psi_report,
    compute_categorical_psi,
    generate_psi_drift_chart,
)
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


@pytest.fixture(scope="module")
def api_client() -> TestClient:
    return TestClient(app)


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

    assert dim_bank["BankID"].is_unique
    assert dim_bank["FDICCertID"].is_unique
    assert dim_quarter["QuarterID"].is_unique
    assert dim_asset_class["AssetClassID"].is_unique
    assert dim_security_map["PeerGroup"].is_unique
    assert fact["CallReportLineID"].is_unique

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

    bal = pd.Series([1000.0, 1000.0])
    base_rate = pd.Series([1.0, 3.0])
    beta = pd.Series([0.25, 0.75])
    side = pd.Series(["Liability", "Liability"])

    shock_200 = compute_shock_interest_flow(bal, base_rate, beta, side, shock_bps=200)
    assert shock_200.iloc[0] == pytest.approx(-15.0)
    assert shock_200.iloc[1] == pytest.approx(-45.0)


def test_nim_compression_wholesale_vs_casa_expansion(star_schema_bundle) -> None:
    summary = star_schema_bundle["summary"]
    arch = compute_archetype_shock_summary(summary, quarter_label="2025-Q4").set_index("FundingArchetype")

    assert arch.loc["Retail-CASA Core", "BlendedDepositBeta"] < 0.45
    assert arch.loc["Wholesale-Heavy", "BlendedDepositBeta"] > 0.60
    assert arch.loc["Retail-CASA Core", "NIM_Delta_Plus100_Bps"] > 0.0
    assert arch.loc["Retail-CASA Core", "NIM_Delta_Plus200_Bps"] > 0.0
    assert arch.loc["Wholesale-Heavy", "NIM_Delta_Plus100_Bps"] < 0.0
    assert arch.loc["Wholesale-Heavy", "NIM_Delta_Plus200_Bps"] < 0.0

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

    cro_view = apply_rls_filter(q4, "  CRO@BANK.IN ", dim_security_map)
    assert cro_view["BankID"].nunique() == NUM_BANKS
    assert set(cro_view["PeerGroup"].unique()) == set(PEER_GROUPS)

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
    assert snapshot["generated_chart_count"] == 6
    assert "alco_psi_drift" in snapshot
    assert (tmp_path / "assets" / "readout_snapshot.json").exists()
    assert (tmp_path / "docs" / "star_schema_diagram.png").exists()
    assert (tmp_path / "images" / "rate_shock_nim_impact.png").exists()
    assert (tmp_path / "images" / "alco_psi_drift_monitor.png").exists()


def test_raw_csv_auto_ingestion(tmp_path: Path) -> None:
    raw_df = pd.DataFrame(
        [
            {
                "BankID": 1, "FDICCertID": 9001, "BankName": "Test Pacific Bank",
                "PeerGroup": "West", "QuarterID": 202504, "AssetClass": "Commercial Loans",
                "AverageBalanceUSD_M": 500.0, "BaseRatePct": 6.0,
            },
            {
                "BankID": 1, "FDICCertID": 9001, "BankName": "Test Pacific Bank",
                "PeerGroup": "West", "QuarterID": 202504, "AssetClass": "Retail CASA Deposits",
                "AverageBalanceUSD_M": 450.0, "BaseRatePct": 1.0,
            },
        ]
    )
    raw_df.to_csv(tmp_path / "sample_fdic.csv", index=False)
    fact, dim_bank, _, _, _, mode = load_or_generate_call_reports(raw_dir=tmp_path)
    assert mode == "raw_csv:sample_fdic.csv"
    assert len(dim_bank) == 1
    assert len(fact) == 2
    assert fact["SignedAnnualNIIUSD_M"].sum() == pytest.approx(25.5)


def test_fdic_api_mocked_retry_and_fact_mapping(star_schema_bundle) -> None:
    assert repdte_to_quarter_id("20251231") == 202504
    assert repdte_to_quarter_id("2024-03-31") == 202401
    assert state_to_peer_group("CA") == "West"
    assert state_to_peer_group("NY") == "Northeast"
    assert state_to_peer_group("IL") == "Midwest"
    assert state_to_peer_group("TX") == "South"

    with pytest.raises(ValueError):
        repdte_to_quarter_id("bad-date")

    sample_payload = {
        "meta": {"total": 2},
        "data": [
            {
                "data": {
                    "CERT": 3510, "REPDTE": "20251231", "NAME": "Mock Pacific National",
                    "STALP": "CA", "BKCLASS": "N", "ASSET": 15000000, "ERNAST": 13500000,
                    "LNCI": 5500000, "LNRE": 4500000, "SC": 3500000,
                    "DEP": 12000000, "COREDEP": 8400000, "INTINC": 720000, "EINTEXP": 240000, "NIMY": 3.55,
                }
            },
            {
                "data": {
                    "CERT": 7215, "REPDTE": "20251231", "NAME": "Mock Atlantic Bancorp",
                    "STALP": "NY", "BKCLASS": "SM", "ASSET": 4500000, "ERNAST": 4000000,
                    "LNCI": 900000, "LNRE": 2200000, "SC": 900000,
                    "DEP": 3700000, "COREDEP": 950000, "INTINC": 195000, "EINTEXP": 115000, "NIMY": 2.15,
                }
            },
        ],
    }

    attempts = {"count": 0}
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        if attempts["count"] == 1:
            return httpx.Response(503, json={"error": "rate_limited"})
        return httpx.Response(200, json=sample_payload)

    client = FDICBankFindClient(
        transport=httpx.MockTransport(handler),
        max_retries=2,
        backoff_base=0.25,
        sleep_fn=sleeps.append,
    )
    records = client.fetch_financials(limit=2)
    assert attempts["count"] == 2
    assert sleeps == [0.25]
    assert len(records) == 2

    fact, dim_bank = map_fdic_records_to_fact_call_reports(records)
    assert len(dim_bank) == 2
    assert len(fact) == 2 * len(ASSET_CLASSES)
    assert set(dim_bank["PeerGroup"]) == {"West", "Northeast"}
    assert set(dim_bank["FundingArchetype"]) == {"Retail-CASA Core", "Wholesale-Heavy"}

    summary = compute_bank_quarter_alm_summary(
        fact, dim_bank, star_schema_bundle["dim_quarter"], star_schema_bundle["dim_asset_class"]
    )
    assert len(summary) == 2
    assert (summary["EarningAssets_M"] > 0).all()

    # Dry-run CLI exits cleanly
    assert fdic_cli_main([]) == 0


def test_alco_psi_drift_monitor(star_schema_bundle, tmp_path: Path) -> None:
    summary = star_schema_bundle["summary"]
    report = compute_alco_psi_report(summary, target_quarter="2025-Q4", baseline_year=2024)

    assert report["target_quarter"] == "2025-Q4"
    assert report["overall_status"] in {"Stable", "Watch", "Drift"}
    assert report["metrics"]["funding_archetype"]["psi"] < 0.10
    assert report["metrics"]["casa_share"]["psi"] >= 0.0
    assert report["metrics"]["blended_deposit_beta"]["psi"] >= 0.0
    assert len(report["qoq_trajectory"]) == 8

    # Direct PSI unit edge cases
    assert classify_psi_status(0.05) == "Stable"
    assert classify_psi_status(0.15) == "Watch"
    assert classify_psi_status(0.30) == "Drift"

    psi_identical, _ = compute_categorical_psi(
        pd.Series(["A", "B", "A"]), pd.Series(["A", "B", "A"]), categories=["A", "B"]
    )
    assert psi_identical == pytest.approx(0.0, abs=1e-6)

    chart_path = generate_psi_drift_chart(report, output_path=tmp_path / "psi_test.png")
    assert chart_path.exists()
    assert chart_path.stat().st_size > 10_000


def test_fastapi_endpoints_and_rls(api_client: TestClient) -> None:
    # 1. Health endpoint
    health = api_client.get("/health")
    assert health.status_code == 200
    h_data = health.json()
    assert h_data["status"] == "ok"
    assert h_data["banks_loaded"] == NUM_BANKS
    assert h_data["fact_rows"] == NUM_BANKS * len(QUARTERS) * len(ASSET_CLASSES)

    # 2. Summary endpoint
    summary_resp = api_client.get("/summary?quarter=2025-Q4&shock_bps=200")
    assert summary_resp.status_code == 200
    s_data = summary_resp.json()
    assert s_data["quarter"] == "2025-Q4"
    assert s_data["shock_bps"] == 200
    assert s_data["enterprise"]["nim_base_bps"] == pytest.approx(297.41, abs=0.05)
    assert s_data["enterprise"]["nim_delta_bps"] == pytest.approx(18.81, abs=0.05)
    assert len(s_data["peer_groups"]) == 4
    assert len(s_data["funding_archetypes"]) == 3

    # Unknown quarter returns 404
    assert api_client.get("/summary?quarter=1999-Q1&shock_bps=100").status_code == 404

    # 3. RLS endpoint: regional head sees ONLY their peer group
    rls_west = api_client.get("/rls/west.treasury@bank.in?shock_bps=100")
    assert rls_west.status_code == 200
    w_data = rls_west.json()
    assert w_data["visible_bank_count"] == BANKS_PER_PEER
    assert w_data["visible_peer_groups"] == ["West"]
    assert all(bank["peer_group"] == "West" for bank in w_data["banks"])

    # Group CRO sees all 80 banks
    rls_cro = api_client.get("/rls/cro@bank.in?shock_bps=100")
    assert rls_cro.status_code == 200
    assert rls_cro.json()["visible_bank_count"] == NUM_BANKS

    # Unknown email returns HTTP 404
    rls_unknown = api_client.get("/rls/unknown.user@bank.in?shock_bps=100")
    assert rls_unknown.status_code == 404

    # 4. POST /shock/simulate custom deposit-beta what-if
    sim_resp = api_client.post(
        "/shock/simulate",
        json={
            "quarter": "2025-Q4",
            "shock_bps": 200,
            "casa_beta": 0.45,
            "wholesale_beta": 0.85,
            "casa_shift_pp": 5.0,
        },
    )
    assert sim_resp.status_code == 200
    sim_data = sim_resp.json()
    assert sim_data["bank_count"] == NUM_BANKS
    # Higher CASA & Wholesale betas compress NIM delta vs baseline (0.25 / 0.75)
    assert sim_data["simulated_nim_delta_bps"] < sim_data["baseline_nim_delta_bps"]
    assert sim_data["delta_vs_baseline_shock_bps"] < 0

    # Scoped simulation with unknown email returns 404
    bad_sim = api_client.post(
        "/shock/simulate",
        json={"quarter": "2025-Q4", "shock_bps": 100, "manager_email": "nope@bank.in"},
    )
    assert bad_sim.status_code == 404

    # OpenAPI schema validates JSON cleanly
    schema_resp = api_client.get("/openapi.json")
    assert schema_resp.status_code == 200
    assert json.loads(schema_resp.text)["paths"].keys() >= {
        "/health",
        "/metrics",
        "/auth/token",
        "/summary",
        "/rls/portfolio",
        "/rls/{manager_email}",
        "/scenarios/basel-iii",
        "/shock/simulate",
    }


def test_basel_iii_curve_shock_scenarios(star_schema_bundle) -> None:
    fact = star_schema_bundle["fact"]
    dim_bank = star_schema_bundle["dim_bank"]
    dim_quarter = star_schema_bundle["dim_quarter"]
    dim_asset_class = star_schema_bundle["dim_asset_class"]

    res = compute_basel_curve_shock_summary(
        fact, dim_bank, dim_quarter, dim_asset_class, quarter_label="2025-Q4"
    )
    assert res["quarter"] == "2025-Q4"
    scenarios = {s["scenario"]: s for s in res["scenarios"]}
    assert set(scenarios.keys()) == {cfg["scenario"] for cfg in BASEL_CURVE_SCENARIOS}

    # +200 bps Parallel matches verified Retail-CASA (+59.45) vs Wholesale-Heavy (-25.93)
    p200_arch = {a["funding_archetype"]: a for a in scenarios["+200 bps Parallel"]["archetypes"]}
    assert p200_arch["Retail-CASA Core"]["nim_delta_bps"] == pytest.approx(59.45, abs=0.02)
    assert p200_arch["Wholesale-Heavy"]["nim_delta_bps"] == pytest.approx(-25.93, abs=0.02)
    assert p200_arch["Wholesale-Heavy"]["eve_delta_pct"] < p200_arch["Retail-CASA Core"]["eve_delta_pct"]

    # -200 bps Parallel flips sign cleanly
    m200_arch = {a["funding_archetype"]: a for a in scenarios["-200 bps Parallel"]["archetypes"]}
    assert m200_arch["Retail-CASA Core"]["nim_delta_bps"] == pytest.approx(-59.45, abs=0.02)
    assert m200_arch["Wholesale-Heavy"]["nim_delta_bps"] == pytest.approx(25.93, abs=0.02)

    # 2s10s Bear Flattener squeezes Wholesale-Heavy NIM & EVE while expanding Retail-CASA
    bear_arch = {a["funding_archetype"]: a for a in scenarios["2s10s Bear Flattener"]["archetypes"]}
    assert bear_arch["Retail-CASA Core"]["nim_delta_bps"] > 0.0
    assert bear_arch["Wholesale-Heavy"]["nim_delta_bps"] < -50.0
    assert bear_arch["Wholesale-Heavy"]["eve_delta_pct"] < 0.0

    # 2s10s Bull Steepener helps Wholesale-Heavy NII & EVE
    bull_arch = {a["funding_archetype"]: a for a in scenarios["2s10s Bull Steepener"]["archetypes"]}
    assert bull_arch["Wholesale-Heavy"]["nim_delta_bps"] > 50.0
    assert bull_arch["Retail-CASA Core"]["nim_delta_bps"] < 0.0

    with pytest.raises(ValueError):
        compute_basel_curve_shock_bank_frame(
            fact, dim_bank, dim_quarter, dim_asset_class, scenario_name="Invalid Curve"
        )
    with pytest.raises(ValueError):
        compute_basel_curve_shock_bank_frame(
            fact, dim_bank, dim_quarter, dim_asset_class, quarter_label="1999-Q1"
        )


def test_fdic_multi_quarter_persistence_and_offline_fallback(tmp_path: Path, monkeypatch) -> None:
    transport = build_offline_fdic_mock_transport()
    client = FDICBankFindClient(transport=transport)
    multi = client.fetch_multi_quarter_financials(repdtes=("20250930", "20251231"), limit=10)
    assert len(multi["20250930"]) == 10
    assert len(multi["20251231"]) == 10

    out_json = tmp_path / "fdic_multi_quarter_snapshot.json"
    snap = refresh_fdic_multi_quarter_snapshot(
        repdtes=("20241231", "20250331", "20251231"),
        limit=12,
        live=False,
        output_path=out_json,
    )
    assert out_json.exists()
    assert snap["source_mode"] == "offline_mock_transport"
    assert snap["quarters_persisted"] == 3
    assert snap["total_records"] == 36
    assert snap["mapped_fact_rows"] == 36 * len(ASSET_CLASSES)

    # Simulate live FDIC outage -> automatic MockTransport fallback
    def _boom(*args, **kwargs):
        raise httpx.ConnectError("Simulated offline CI network")

    monkeypatch.setattr(FDICBankFindClient, "fetch_multi_quarter_financials", _boom, raising=True)
    # Only fail on live (non-mock) client calls by restoring for mock transport test via monkeypatch undo
    monkeypatch.undo()

    original_fetch = FDICBankFindClient.fetch_multi_quarter_financials

    def _fail_live_only(self, *args, **kwargs):
        if self._transport is None:
            raise httpx.ConnectError("Simulated offline CI")
        return original_fetch(self, *args, **kwargs)

    monkeypatch.setattr(FDICBankFindClient, "fetch_multi_quarter_financials", _fail_live_only)
    fallback_json = tmp_path / "fdic_fallback.json"
    fallback_snap = refresh_fdic_multi_quarter_snapshot(
        repdtes=("20250930", "20251231"),
        limit=8,
        live=True,
        offline_fallback=True,
        output_path=fallback_json,
    )
    assert fallback_snap["source_mode"] == "offline_mock_fallback"
    assert fallback_snap["quarters_persisted"] == 2
    assert fallback_snap["total_records"] == 16


def test_fastapi_auth_protected_rls_metrics_and_basel(api_client: TestClient) -> None:
    # 1. Missing credentials on protected /rls/portfolio -> 401
    assert api_client.get("/rls/portfolio").status_code == 401

    # 2. Invalid / tampered Bearer token -> 401
    assert api_client.get("/rls/portfolio", headers={"Authorization": "Bearer invalid.token.sig"}).status_code == 401
    assert api_client.get("/rls/portfolio", headers={"Authorization": "Basic abc"}).status_code == 401

    # 3. Expired Bearer token -> 401
    expired_tok = _create_bearer_token("west.treasury@bank.in", ["West"], ttl_seconds=-10)
    assert api_client.get("/rls/portfolio", headers={"Authorization": f"Bearer {expired_tok}"}).status_code == 401

    # 4. Unknown principal token issuance -> 401
    assert api_client.post("/auth/token", json={"email": "intruder@external.com"}).status_code == 401

    # 5. Valid Bearer token issuance & /rls/portfolio isolation
    tok_resp = api_client.post("/auth/token", json={"email": "west.treasury@bank.in", "ttl_seconds": 600})
    assert tok_resp.status_code == 200
    tok_data = tok_resp.json()
    assert tok_data["token_type"] == "bearer"
    assert tok_data["visible_peer_groups"] == ["West"]

    port_resp = api_client.get(
        "/rls/portfolio?shock_bps=200",
        headers={"Authorization": f"Bearer {tok_data['access_token']}"},
    )
    assert port_resp.status_code == 200
    p_data = port_resp.json()
    assert p_data["auth_method"] == "bearer_hmac"
    assert p_data["visible_bank_count"] == BANKS_PER_PEER
    assert p_data["visible_peer_groups"] == ["West"]
    assert all(b["peer_group"] == "West" for b in p_data["banks"])

    # 6. Spoofed X-Manager-Email header alongside Bearer token -> 403
    spoof_resp = api_client.get(
        "/rls/portfolio",
        headers={
            "Authorization": f"Bearer {tok_data['access_token']}",
            "X-Manager-Email": "cro@bank.in",
        },
    )
    assert spoof_resp.status_code == 403

    # 7. Valid X-Manager-Email header without Bearer -> 200; unknown -> 403
    hdr_resp = api_client.get("/rls/portfolio", headers={"X-Manager-Email": "midwest.treasury@bank.in"})
    assert hdr_resp.status_code == 200
    assert hdr_resp.json()["auth_method"] == "header_x_manager_email"
    assert hdr_resp.json()["visible_peer_groups"] == ["Midwest"]
    assert api_client.get("/rls/portfolio", headers={"X-Manager-Email": "nobody@bank.in"}).status_code == 403

    # 8. Basel III Curve Shocks endpoint (enterprise + RLS scoped)
    basel_resp = api_client.get("/scenarios/basel-iii?quarter=2025-Q4")
    assert basel_resp.status_code == 200
    b_data = basel_resp.json()
    assert len(b_data["scenarios"]) == 4
    assert len(b_data["scoped_peer_groups"]) == 4

    basel_west = api_client.get(
        "/scenarios/basel-iii?quarter=2025-Q4",
        headers={"Authorization": f"Bearer {tok_data['access_token']}"},
    )
    assert basel_west.status_code == 200
    assert basel_west.json()["scoped_peer_groups"] == ["West"]
    assert basel_west.json()["scenarios"][0]["bank_count"] == BANKS_PER_PEER

    # 9. /metrics observability endpoint + trace headers
    metrics_resp = api_client.get("/metrics")
    assert metrics_resp.status_code == 200
    assert "X-Request-ID" in metrics_resp.headers
    assert "X-Process-Time-Ms" in metrics_resp.headers
    m_data = metrics_resp.json()
    assert m_data["requests_total"] >= 1
    assert m_data["banks_loaded"] == NUM_BANKS
    assert m_data["alco_psi_status"] in {"Stable", "Watch", "Drift"}


def test_powerbi_model_bim_sync_and_artifacts(star_schema_bundle) -> None:
    bim_path = PROJECT_ROOT / "powerbi" / "model.bim"
    assert bim_path.exists()
    bim = json.loads(bim_path.read_text(encoding="utf-8"))
    assert bim["compatibilityLevel"] == 1600

    tables = {t["name"]: t for t in bim["model"]["tables"]}
    expected_tables = {
        "FactCallReports": star_schema_bundle["fact"],
        "DimBank": star_schema_bundle["dim_bank"],
        "DimQuarter": star_schema_bundle["dim_quarter"],
        "DimAssetClass": star_schema_bundle["dim_asset_class"],
        "DimSecurityMap": star_schema_bundle["dim_security_map"],
    }
    for t_name, df in expected_tables.items():
        assert t_name in tables
        bim_cols = [c["name"] for c in tables[t_name]["columns"]]
        assert bim_cols == list(df.columns)

    assert "ALM Rate Shock & Trend" in tables
    calc_items = [item["name"] for item in tables["ALM Rate Shock & Trend"]["calculationGroup"]["calculationItems"]]
    assert calc_items == ["Actual", "QoQ Bps Change", "YoY Bps Change", "+100 Bps Shock", "+200 Bps Shock"]

    rels = {(r["fromTable"], r["fromColumn"], r["toTable"], r["toColumn"]) for r in bim["model"]["relationships"]}
    assert rels == {
        ("FactCallReports", "BankID", "DimBank", "BankID"),
        ("FactCallReports", "QuarterID", "DimQuarter", "QuarterID"),
        ("FactCallReports", "AssetClassID", "DimAssetClass", "AssetClassID"),
        ("FactCallReports", "PeerGroup", "DimSecurityMap", "PeerGroup"),
    }

    roles = {r["name"]: r for r in bim["model"]["roles"]}
    assert "Treasury_Dynamic_RLS" in roles
    rls_expr = roles["Treasury_Dynamic_RLS"]["tablePermissions"][0]["filterExpression"]
    assert rls_expr == "[TreasuryEmail] = USERPRINCIPALNAME() || [GroupCROEmail] = USERPRINCIPALNAME()"

    # Verify DAX measures synced from dax/alm_nim_rls.dax
    fact_measures = {m["name"] for m in tables["FactCallReports"]["measures"]}
    assert {
        "Base NII ($M)",
        "Base NIM (Bps)",
        "Blended Deposit Beta",
        "NII +200 Bps Shock ($M)",
        "NIM Delta +200 Bps (Bps)",
        "NIM QoQ Bps Change",
        "NIM YoY Bps Change",
        "Active RLS User",
    }.issubset(fact_measures)

    # Verify Level 10 visual & web artifacts exist
    assert (PROJECT_ROOT / "images" / "demo.gif").exists()
    assert (PROJECT_ROOT / "site" / "index.html").exists()
    assert (PROJECT_ROOT / "site" / "images" / "demo.gif").exists()
