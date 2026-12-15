"""FastAPI Rate-Shock, Basel III Curve, Observability & Dynamic RLS Microservice."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any

import numpy as np
import pandas as pd
from fastapi import FastAPI, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from bankkit.alm_math import (
    apply_rls_filter,
    compute_bank_quarter_alm_summary,
    compute_basel_curve_shock_summary,
    compute_shock_interest_flow,
)
from bankkit.config import FDIC_SNAPSHOT_PATH
from bankkit.generator import load_or_generate_call_reports
from bankkit.monitoring import compute_alco_psi_report


class JsonLogFormatter(logging.Formatter):
    """Emit structured single-line JSON logs for container & SIEM ingestion."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key in ("event", "request_id", "method", "path", "status_code", "latency_ms", "principal", "auth_method"):
            val = getattr(record, key, None)
            if val is not None:
                payload[key] = val
        return json.dumps(payload, default=str)


def _configure_json_logger() -> logging.Logger:
    log = logging.getLogger("banking_alm_api")
    if not log.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonLogFormatter())
        log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.propagate = False
    return log


logger = _configure_json_logger()

_SERVICE_START_TIME = time.monotonic()
_METRICS_LOCK_STATE: dict[str, Any] = {
    "requests_total": 0,
    "error_count": 0,
    "total_latency_ms": 0.0,
    "requests_by_path": defaultdict(int),
}


@lru_cache(maxsize=1)
def _get_signing_key() -> bytes:
    env_secret = os.environ.get("ALM_AUTH_SECRET", "").strip()
    if env_secret:
        return env_secret.encode("utf-8")
    return secrets.token_bytes(32)


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def _create_bearer_token(principal_email: str, peer_groups: list[str], ttl_seconds: int) -> str:
    now = int(time.time())
    header = _b64url_encode(json.dumps({"alg": "HS256", "typ": "ALM-JWT"}, separators=(",", ":")).encode("utf-8"))
    payload = _b64url_encode(
        json.dumps(
            {
                "sub": principal_email,
                "peers": peer_groups,
                "iat": now,
                "exp": now + ttl_seconds,
            },
            separators=(",", ":"),
        ).encode("utf-8")
    )
    signing_input = f"{header}.{payload}".encode("ascii")
    sig = hmac.new(_get_signing_key(), signing_input, hashlib.sha256).digest()
    return f"{header}.{payload}.{_b64url_encode(sig)}"


def _verify_bearer_token(token: str) -> dict[str, Any]:
    parts = token.strip().split(".")
    if len(parts) != 3:
        raise HTTPException(status_code=401, detail="Malformed bearer token.")
    header_b64, payload_b64, sig_b64 = parts
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    expected_sig = hmac.new(_get_signing_key(), signing_input, hashlib.sha256).digest()
    try:
        actual_sig = _b64url_decode(sig_b64)
        payload_raw = _b64url_decode(payload_b64)
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid bearer token encoding.") from exc

    if not hmac.compare_digest(actual_sig, expected_sig):
        raise HTTPException(status_code=401, detail="Invalid bearer token signature.")

    try:
        payload = json.loads(payload_raw.decode("utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid bearer token payload.") from exc

    if int(payload.get("exp", 0)) < int(time.time()):
        raise HTTPException(status_code=401, detail="Bearer token expired.")
    if not payload.get("sub"):
        raise HTTPException(status_code=401, detail="Bearer token missing principal subject.")
    return payload


class HealthResponse(BaseModel):
    status: str
    service: str
    version: str
    source_mode: str
    latest_quarter: str
    banks_loaded: int
    fact_rows: int


class MetricsResponse(BaseModel):
    service: str
    version: str
    uptime_seconds: float
    requests_total: int
    error_count: int
    avg_latency_ms: float
    requests_by_path: dict[str, int]
    banks_loaded: int
    fact_rows: int
    alco_max_psi: float
    alco_psi_status: str
    fdic_snapshot_available: bool
    fdic_snapshot_quarters: int


class TokenRequest(BaseModel):
    email: str = Field(description="Principal UPN email mapped in DimSecurityMap")
    ttl_seconds: int = Field(default=3600, ge=60, le=86400, description="Token lifetime in seconds")


class TokenResponse(BaseModel):
    access_token: str
    token_type: str
    expires_in: int
    principal_email: str
    visible_peer_groups: list[str]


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


class ProtectedRLSResponse(RLSResponse):
    auth_method: str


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


class BaselEnterpriseImpact(BaseModel):
    earning_assets_usd_m: float
    nii_base_m: float
    nii_shocked_m: float
    nii_delta_m: float
    nim_base_bps: float
    nim_shocked_bps: float
    nim_delta_bps: float
    eve_base_m: float
    eve_delta_m: float
    eve_delta_pct: float


class BaselArchetypeImpact(BaseModel):
    funding_archetype: str
    bank_count: int
    nii_base_m: float
    nii_shocked_m: float
    nii_delta_m: float
    nim_base_bps: float
    nim_shocked_bps: float
    nim_delta_bps: float
    eve_base_m: float
    eve_delta_m: float
    eve_delta_pct: float


class BaselScenarioItem(BaseModel):
    scenario: str
    short_bps: int
    mid_bps: int
    long_bps: int
    description: str
    bank_count: int
    enterprise: BaselEnterpriseImpact
    archetypes: list[BaselArchetypeImpact]


class BaselCurveResponse(BaseModel):
    quarter: str
    scoped_peer_groups: list[str]
    scenarios: list[BaselScenarioItem]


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
    psi_report = compute_alco_psi_report(summary, target_quarter=latest_quarter, baseline_year=2024)
    return {
        "fact": fact,
        "dim_bank": dim_bank,
        "dim_quarter": dim_quarter,
        "dim_asset_class": dim_asset_class,
        "dim_security_map": dim_security_map,
        "summary": summary,
        "source_mode": source_mode,
        "latest_quarter": latest_quarter,
        "psi_report": psi_report,
    }


def _resolve_quarter_id(dim_quarter: pd.DataFrame, quarter_label: str) -> int:
    match = dim_quarter.loc[dim_quarter["QuarterLabel"] == quarter_label, "QuarterID"]
    if match.empty:
        valid = dim_quarter.sort_values("QuarterIndex")["QuarterLabel"].tolist()
        raise HTTPException(status_code=404, detail=f"Unknown quarter '{quarter_label}'. Valid: {valid}")
    return int(match.iloc[0])


def _resolve_authorized_peers(dim_security_map: pd.DataFrame, email: str) -> list[str]:
    norm = email.strip().lower()
    sec = dim_security_map.copy()
    t_match = sec["TreasuryEmail"].astype(str).str.strip().str.lower() == norm
    c_match = sec["GroupCROEmail"].astype(str).str.strip().str.lower() == norm
    return sorted(sec.loc[t_match | c_match, "PeerGroup"].unique().tolist())


def _resolve_protected_principal(
    dim_security_map: pd.DataFrame,
    authorization: str | None,
    x_manager_email: str | None,
) -> tuple[str, str]:
    """Authenticate via HMAC Bearer token and/or X-Manager-Email header."""
    if authorization:
        scheme, _, token = authorization.strip().partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise HTTPException(status_code=401, detail="Authorization header must use Bearer scheme.")
        claims = _verify_bearer_token(token)
        token_email = str(claims["sub"]).strip().lower()
        if x_manager_email and x_manager_email.strip().lower() != token_email:
            raise HTTPException(
                status_code=403,
                detail="X-Manager-Email header does not match authenticated Bearer token principal.",
            )
        if not _resolve_authorized_peers(dim_security_map, token_email):
            raise HTTPException(status_code=403, detail=f"Principal '{token_email}' is not authorized.")
        return token_email, "bearer_hmac"

    if x_manager_email:
        header_email = x_manager_email.strip().lower()
        if not _resolve_authorized_peers(dim_security_map, header_email):
            raise HTTPException(
                status_code=403,
                detail=f"Unknown or unauthorized principal '{header_email}' under Treasury_Dynamic_RLS.",
            )
        return header_email, "header_x_manager_email"

    raise HTTPException(
        status_code=401,
        detail="Missing credentials: provide Authorization: Bearer <token> or X-Manager-Email header.",
    )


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


def _build_rls_bank_payload(
    state: dict[str, Any],
    principal_email: str,
    quarter: str,
    shock_bps: int,
) -> dict[str, Any]:
    quarter_id = _resolve_quarter_id(state["dim_quarter"], quarter)
    summary_q = state["summary"][state["summary"]["QuarterLabel"] == quarter].copy()
    rls_summary = apply_rls_filter(summary_q, principal_email, state["dim_security_map"])

    if rls_summary.empty:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown or unauthorized principal '{principal_email}' under Treasury_Dynamic_RLS.",
        )

    rls_fact = apply_rls_filter(state["fact"], principal_email, state["dim_security_map"])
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

    return {
        "principal_email": principal_email.strip().lower(),
        "quarter": quarter,
        "shock_bps": shock_bps,
        "visible_peer_groups": sorted(bank_df["PeerGroup"].unique().tolist()),
        "visible_bank_count": len(banks),
        "portfolio_nim_base_bps": round(port_nim_base, 2),
        "portfolio_nim_shocked_bps": round(port_nim_shock, 2),
        "portfolio_nim_delta_bps": round(port_nim_shock - port_nim_base, 2),
        "banks": banks,
    }


app = FastAPI(
    title="Banking Treasury NIM, Basel III Curve-Shock & Dynamic RLS API",
    description=(
        "Production REST microservice exposing FDIC Call Report ALM parallel/curve-shock simulations, "
        "HMAC-signed USERPRINCIPALNAME() RLS enforcement, and structured observability."
    ),
    version="3.0.0",
)


@app.middleware("http")
async def observability_middleware(request: Request, call_next: Any) -> Response:
    request_id = str(uuid.uuid4())[:12]
    start = time.perf_counter()
    response = await call_next(request)
    elapsed_ms = round((time.perf_counter() - start) * 1000.0, 3)

    _METRICS_LOCK_STATE["requests_total"] += 1
    _METRICS_LOCK_STATE["total_latency_ms"] += elapsed_ms
    _METRICS_LOCK_STATE["requests_by_path"][request.url.path] += 1
    if response.status_code >= 400:
        _METRICS_LOCK_STATE["error_count"] += 1

    response.headers["X-Request-ID"] = request_id
    response.headers["X-Process-Time-Ms"] = f"{elapsed_ms:.3f}"
    logger.info(
        "HTTP request completed",
        extra={
            "event": "http_request",
            "request_id": request_id,
            "method": request.method,
            "path": request.url.path,
            "status_code": response.status_code,
            "latency_ms": elapsed_ms,
        },
    )
    return response


@app.get("/health", response_model=HealthResponse, tags=["Operations"])
def get_health() -> HealthResponse:
    """Service health & warehouse readiness probe."""
    state = _load_state()
    return HealthResponse(
        status="ok",
        service="banking-nim-alm-rls-api",
        version="3.0.0",
        source_mode=state["source_mode"],
        latest_quarter=state["latest_quarter"],
        banks_loaded=int(len(state["dim_bank"])),
        fact_rows=int(len(state["fact"])),
    )


@app.get("/metrics", response_model=MetricsResponse, tags=["Operations"])
def get_metrics() -> MetricsResponse:
    """Return runtime request, latency, PSI governance & FDIC persistence telemetry."""
    state = _load_state()
    total_req = int(_METRICS_LOCK_STATE["requests_total"])
    avg_lat = round(float(_METRICS_LOCK_STATE["total_latency_ms"]) / total_req, 3) if total_req > 0 else 0.0
    fdic_quarters = 0
    fdic_available = FDIC_SNAPSHOT_PATH.exists()
    if fdic_available:
        try:
            snap = json.loads(FDIC_SNAPSHOT_PATH.read_text(encoding="utf-8"))
            fdic_quarters = int(snap.get("quarters_persisted", 0))
        except Exception:
            fdic_quarters = 0

    return MetricsResponse(
        service="banking-nim-alm-rls-api",
        version="3.0.0",
        uptime_seconds=round(time.monotonic() - _SERVICE_START_TIME, 3),
        requests_total=total_req,
        error_count=int(_METRICS_LOCK_STATE["error_count"]),
        avg_latency_ms=avg_lat,
        requests_by_path=dict(_METRICS_LOCK_STATE["requests_by_path"]),
        banks_loaded=int(len(state["dim_bank"])),
        fact_rows=int(len(state["fact"])),
        alco_max_psi=float(state["psi_report"]["max_psi"]),
        alco_psi_status=str(state["psi_report"]["overall_status"]),
        fdic_snapshot_available=fdic_available,
        fdic_snapshot_quarters=fdic_quarters,
    )


@app.post("/auth/token", response_model=TokenResponse, tags=["Authentication"])
def issue_demo_bearer_token(payload: TokenRequest) -> TokenResponse:
    """Issue an HMAC-SHA256 signed bearer demo token bound to DimSecurityMap peer groups."""
    state = _load_state()
    norm_email = payload.email.strip().lower()
    peers = _resolve_authorized_peers(state["dim_security_map"], norm_email)
    if not peers:
        logger.warning(
            "Token issuance denied for unknown principal",
            extra={"event": "auth_token_denied", "principal": norm_email},
        )
        raise HTTPException(
            status_code=401,
            detail=f"Principal '{norm_email}' is not authorized in DimSecurityMap.",
        )

    token = _create_bearer_token(norm_email, peers, ttl_seconds=payload.ttl_seconds)
    logger.info(
        "Issued HMAC bearer token",
        extra={"event": "auth_token_issued", "principal": norm_email, "auth_method": "hmac_sha256"},
    )
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        expires_in=payload.ttl_seconds,
        principal_email=norm_email,
        visible_peer_groups=peers,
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


@app.get("/rls/portfolio", response_model=ProtectedRLSResponse, tags=["Dynamic RLS"])
def get_protected_rls_portfolio(
    shock_bps: int = Query(default=100, ge=-500, le=500, description="Parallel rate shock in bps"),
    quarter: str = Query(default="2025-Q4", description="Reporting quarter label"),
    authorization: str | None = Header(default=None, alias="Authorization"),
    x_manager_email: str | None = Header(default=None, alias="X-Manager-Email"),
) -> ProtectedRLSResponse:
    """Protected Dynamic RLS endpoint reading Authorization: Bearer token and/or X-Manager-Email."""
    state = _load_state()
    principal_email, auth_method = _resolve_protected_principal(
        state["dim_security_map"],
        authorization=authorization,
        x_manager_email=x_manager_email,
    )
    payload = _build_rls_bank_payload(state, principal_email=principal_email, quarter=quarter, shock_bps=shock_bps)
    logger.info(
        "Protected RLS portfolio served",
        extra={"event": "rls_portfolio_access", "principal": principal_email, "auth_method": auth_method},
    )
    return ProtectedRLSResponse(**payload, auth_method=auth_method)


@app.get("/rls/{manager_email}", response_model=RLSResponse, tags=["Dynamic RLS"])
def get_rls_portfolio(
    manager_email: str,
    shock_bps: int = Query(default=100, ge=-500, le=500, description="Parallel rate shock in bps"),
    quarter: str = Query(default="2025-Q4", description="Reporting quarter label"),
) -> RLSResponse:
    """Enforce Power BI-equivalent USERPRINCIPALNAME() RLS returning only authorized peer-group banks."""
    state = _load_state()
    payload = _build_rls_bank_payload(state, principal_email=manager_email, quarter=quarter, shock_bps=shock_bps)
    return RLSResponse(**payload)


@app.get("/scenarios/basel-iii", response_model=BaselCurveResponse, tags=["Basel III Curve Shocks"])
def get_basel_curve_scenarios(
    quarter: str = Query(default="2025-Q4", description="Reporting quarter label"),
    manager_email: str | None = Query(default=None, description="Optional RLS principal email"),
    authorization: str | None = Header(default=None, alias="Authorization"),
    x_manager_email: str | None = Header(default=None, alias="X-Manager-Email"),
) -> BaselCurveResponse:
    """Compute Basel III IRRBB NII & EVE impacts across Parallel, Bear Flattener & Bull Steepener curves."""
    state = _load_state()
    _resolve_quarter_id(state["dim_quarter"], quarter)

    fact_scope = state["fact"]
    bank_scope = state["dim_bank"]
    principal: str | None = None
    if authorization or x_manager_email:
        principal, _ = _resolve_protected_principal(state["dim_security_map"], authorization, x_manager_email)
    elif manager_email:
        principal = manager_email.strip().lower()

    if principal:
        fact_scope = apply_rls_filter(fact_scope, principal, state["dim_security_map"])
        bank_scope = apply_rls_filter(bank_scope, principal, state["dim_security_map"])
        if fact_scope.empty or bank_scope.empty:
            raise HTTPException(
                status_code=404,
                detail=f"Unknown or unauthorized principal '{principal}' under Treasury_Dynamic_RLS.",
            )

    res = compute_basel_curve_shock_summary(
        fact_call_reports=fact_scope,
        dim_bank=bank_scope,
        dim_quarter=state["dim_quarter"],
        dim_asset_class=state["dim_asset_class"],
        quarter_label=quarter,
    )
    return BaselCurveResponse(
        quarter=quarter,
        scoped_peer_groups=sorted(bank_scope["PeerGroup"].unique().tolist()),
        scenarios=[BaselScenarioItem(**s) for s in res["scenarios"]],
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
