"""Open Public FDIC BankFind Suite API connector & FactCallReports mapper."""

from __future__ import annotations

import argparse
import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

import httpx
import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, field_validator

from bankkit.config import (
    ASSET_CLASSES,
    DEFAULT_FDIC_REPDTES,
    FDIC_SNAPSHOT_PATH,
    RAW_DATA_DIR,
)

logger = logging.getLogger(__name__)

FDIC_FINANCIALS_URL = "https://banks.data.fdic.gov/api/financials"

DEFAULT_FDIC_FIELDS: tuple[str, ...] = (
    "CERT",
    "REPDTE",
    "NAME",
    "STALP",
    "BKCLASS",
    "ASSET",
    "ERNAST",
    "LNCI",
    "LNRE",
    "SC",
    "DEP",
    "COREDEP",
    "INTINC",
    "EINTEXP",
    "NIMY",
)

_STATE_TO_PEER_GROUP: dict[str, str] = {
    # West
    "CA": "West", "WA": "West", "OR": "West", "NV": "West", "AZ": "West",
    "UT": "West", "CO": "West", "ID": "West", "MT": "West", "WY": "West",
    "NM": "West", "AK": "West", "HI": "West",
    # Northeast
    "NY": "Northeast", "NJ": "Northeast", "PA": "Northeast", "MA": "Northeast",
    "CT": "Northeast", "NH": "Northeast", "VT": "Northeast", "ME": "Northeast",
    "RI": "Northeast", "DE": "Northeast", "MD": "Northeast", "DC": "Northeast",
    # Midwest
    "IL": "Midwest", "OH": "Midwest", "MI": "Midwest", "IN": "Midwest",
    "WI": "Midwest", "MN": "Midwest", "IA": "Midwest", "MO": "Midwest",
    "KS": "Midwest", "NE": "Midwest", "ND": "Midwest", "SD": "Midwest",
    # South
    "TX": "South", "FL": "South", "GA": "South", "NC": "South", "VA": "South",
    "TN": "South", "SC": "South", "AL": "South", "LA": "South", "KY": "South",
    "OK": "South", "AR": "South", "MS": "South", "WV": "South",
}

_CHARTER_MAP: dict[str, str] = {
    "N": "National Bank",
    "SM": "State Member",
    "NM": "State Nonmember",
    "SB": "State Nonmember",
    "SA": "National Bank",
}

_RETRYABLE_STATUS_CODES: frozenset[int] = frozenset({429, 500, 502, 503, 504})


def state_to_peer_group(state_code: str | None) -> str:
    """Map US state abbreviation to one of the 4 regional PeerGroups."""
    if not state_code:
        return "South"
    return _STATE_TO_PEER_GROUP.get(state_code.strip().upper(), "South")


def repdte_to_quarter_id(repdte: str) -> int:
    """Convert FDIC REPDTE (YYYYMMDD) to QuarterID (YYYY0Q)."""
    clean = repdte.strip().replace("-", "")
    if len(clean) != 8 or not clean.isdigit():
        raise ValueError(f"Invalid FDIC REPDTE format: {repdte!r}")
    year = int(clean[:4])
    month = int(clean[4:6])
    if month < 1 or month > 12:
        raise ValueError(f"Invalid month in FDIC REPDTE: {repdte!r}")
    quarter_num = ((month - 1) // 3) + 1
    return year * 100 + quarter_num


class FDICFinancialRecord(BaseModel):
    """Validated FDIC BankFind Call Report financial record (values in $000s except ratios)."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    cert: int = Field(alias="CERT", gt=0)
    repdte: str = Field(alias="REPDTE")
    name: str = Field(default="Unknown FDIC Institution", alias="NAME")
    stalp: str = Field(default="TX", alias="STALP")
    bkclass: str = Field(default="N", alias="BKCLASS")
    asset_k: float = Field(default=0.0, alias="ASSET", ge=0.0)
    ernast_k: float = Field(default=0.0, alias="ERNAST", ge=0.0)
    lnci_k: float = Field(default=0.0, alias="LNCI", ge=0.0)
    lnre_k: float = Field(default=0.0, alias="LNRE", ge=0.0)
    sc_k: float = Field(default=0.0, alias="SC", ge=0.0)
    dep_k: float = Field(default=0.0, alias="DEP", ge=0.0)
    coredep_k: float = Field(default=0.0, alias="COREDEP", ge=0.0)
    intinc_k: float = Field(default=0.0, alias="INTINC", ge=0.0)
    eintexp_k: float = Field(default=0.0, alias="EINTEXP", ge=0.0)
    nimy_pct: float | None = Field(default=None, alias="NIMY")

    @field_validator("repdte", mode="before")
    @classmethod
    def _coerce_repdte(cls, value: Any) -> str:
        text = str(value).strip().replace("-", "")
        if len(text) != 8 or not text.isdigit():
            raise ValueError(f"REPDTE must be YYYYMMDD, got {value!r}")
        return text

    @field_validator(
        "asset_k", "ernast_k", "lnci_k", "lnre_k", "sc_k",
        "dep_k", "coredep_k", "intinc_k", "eintexp_k",
        mode="before",
    )
    @classmethod
    def _coerce_non_negative_float(cls, value: Any) -> float:
        if value is None or value == "":
            return 0.0
        return max(0.0, float(value))


class FDICDataItem(BaseModel):
    """FDIC API row envelope containing nested `data` dict."""

    model_config = ConfigDict(extra="ignore")
    data: FDICFinancialRecord


class FDICMeta(BaseModel):
    """FDIC API metadata summary."""

    model_config = ConfigDict(extra="ignore")
    total: int = 0
    parameters: dict[str, Any] = Field(default_factory=dict)


class FDICBankFindResponse(BaseModel):
    """Top-level response schema for `/api/financials`."""

    model_config = ConfigDict(extra="ignore")
    meta: FDICMeta = Field(default_factory=FDICMeta)
    data: list[FDICDataItem] = Field(default_factory=list)


class FDICBankFindClient:
    """HTTPX client with exponential retry backoff for FDIC BankFind Financials API."""

    def __init__(
        self,
        base_url: str = FDIC_FINANCIALS_URL,
        timeout: float = 15.0,
        max_retries: int = 3,
        backoff_base: float = 0.5,
        transport: httpx.BaseTransport | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.base_url = base_url
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff_base = backoff_base
        self._transport = transport
        self._sleep = sleep_fn

    def fetch_financials(
        self,
        filters: str = "REPDTE:20251231 AND ASSET:[500000 TO *]",
        fields: Iterable[str] = DEFAULT_FDIC_FIELDS,
        limit: int = 80,
        offset: int = 0,
        sort_by: str = "ASSET",
        sort_order: str = "DESC",
    ) -> list[FDICFinancialRecord]:
        """Fetch and validate FDIC Call Report records with compliant retry backoff."""
        params = {
            "filters": filters,
            "fields": ",".join(fields),
            "limit": str(limit),
            "offset": str(offset),
            "sort_by": sort_by,
            "sort_order": sort_order,
            "format": "json",
        }

        last_exc: Exception | None = None
        with httpx.Client(timeout=self.timeout, transport=self._transport, follow_redirects=True) as client:
            for attempt in range(self.max_retries + 1):
                try:
                    response = client.get(self.base_url, params=params)
                    if response.status_code in _RETRYABLE_STATUS_CODES and attempt < self.max_retries:
                        self._sleep(self.backoff_base * (2 ** attempt))
                        continue
                    response.raise_for_status()
                    payload = response.json()
                    parsed = FDICBankFindResponse.model_validate(payload)
                    return [item.data for item in parsed.data]
                except (httpx.RequestError, httpx.HTTPStatusError) as exc:
                    last_exc = exc
                    status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
                    retryable = status is None or status in _RETRYABLE_STATUS_CODES
                    if retryable and attempt < self.max_retries:
                        self._sleep(self.backoff_base * (2 ** attempt))
                        continue
                    raise

        assert last_exc is not None  # pragma: no cover
        raise last_exc  # pragma: no cover

    def fetch_multi_quarter_financials(
        self,
        repdtes: Sequence[str] = DEFAULT_FDIC_REPDTES,
        min_asset_k: int = 500000,
        limit: int = 80,
    ) -> dict[str, list[FDICFinancialRecord]]:
        """Fetch Call Report financials across multiple historical reporting dates (REPDTE)."""
        results: dict[str, list[FDICFinancialRecord]] = {}
        for repdte in repdtes:
            clean_repdte = str(repdte).strip().replace("-", "")
            filters = f"REPDTE:{clean_repdte} AND ASSET:[{int(min_asset_k)} TO *]"
            results[clean_repdte] = self.fetch_financials(filters=filters, limit=limit)
        return results


def build_offline_fdic_mock_transport(seed: int = 42) -> httpx.MockTransport:
    """Build deterministic offline MockTransport mirroring FDIC BankFind `/api/financials` schema."""
    from bankkit.generator import load_or_generate_call_reports

    fact, dim_bank, dim_quarter, dim_asset_class, _, _ = load_or_generate_call_reports(seed=seed)
    quarter_repdte_map = {
        int(row["QuarterID"]): (
            f"{int(row['Year'])}{int(row['QuarterNum']) * 3:02d}"
            f"{'31' if int(row['QuarterNum']) in (1, 4) else '30'}"
        )
        for _, row in dim_quarter.iterrows()
    }
    repdte_to_qid = {rep: qid for qid, rep in quarter_repdte_map.items()}
    state_by_peer = {"West": "CA", "Northeast": "NY", "Midwest": "IL", "South": "TX"}
    bkclass_map = {"National Bank": "N", "State Member": "SM", "State Nonmember": "NM"}

    merged = fact.merge(dim_asset_class[["AssetClassID", "AssetClass", "BalanceSheetSide"]], on="AssetClassID")

    def handler(request: httpx.Request) -> httpx.Response:
        filters = request.url.params.get("filters", "")
        limit = int(request.url.params.get("limit", "80"))
        target_repdte = "20251231"
        for token in filters.split():
            if token.startswith("REPDTE:"):
                target_repdte = token.split(":", 1)[1].strip()
                break

        qid = repdte_to_qid.get(target_repdte, int(dim_quarter["QuarterID"].max()))
        q_num = qid % 100
        ytd_factor = float(q_num) / 4.0
        q_slice = merged[merged["QuarterID"] == qid]

        rows_payload: list[dict[str, Any]] = []
        for _, bank in dim_bank.head(limit).iterrows():
            bid = int(bank["BankID"])
            b_rows = q_slice[q_slice["BankID"] == bid].set_index("AssetClass")
            comm_m = float(b_rows.loc["Commercial Loans", "AverageBalanceUSD_M"])
            mort_m = float(b_rows.loc["Mortgage Loans", "AverageBalanceUSD_M"])
            sec_m = float(b_rows.loc["Treasury Securities", "AverageBalanceUSD_M"])
            casa_m = float(b_rows.loc["Retail CASA Deposits", "AverageBalanceUSD_M"])
            whol_m = float(b_rows.loc["Wholesale Term Deposits", "AverageBalanceUSD_M"])
            ea_m = comm_m + mort_m + sec_m
            dep_m = casa_m + whol_m
            intinc_ann_m = float(b_rows.loc[b_rows["BalanceSheetSide"] == "Asset", "AnnualizedInterestFlowUSD_M"].sum())
            intexp_ann_m = float(
                b_rows.loc[b_rows["BalanceSheetSide"] == "Liability", "AnnualizedInterestFlowUSD_M"].sum()
            )
            nimy_pct = ((intinc_ann_m - intexp_ann_m) / max(ea_m, 1.0)) * 100.0
            rows_payload.append(
                {
                    "data": {
                        "CERT": int(bank["FDICCertID"]),
                        "REPDTE": target_repdte,
                        "NAME": str(bank["BankName"]),
                        "STALP": state_by_peer.get(str(bank["PeerGroup"]), "TX"),
                        "BKCLASS": bkclass_map.get(str(bank["CharterType"]), "N"),
                        "ASSET": round(ea_m / 0.90 * 1000.0, 2),
                        "ERNAST": round(ea_m * 1000.0, 2),
                        "LNCI": round(comm_m * 1000.0, 2),
                        "LNRE": round(mort_m * 1000.0, 2),
                        "SC": round(sec_m * 1000.0, 2),
                        "DEP": round(dep_m * 1000.0, 2),
                        "COREDEP": round(casa_m * 1000.0, 2),
                        "INTINC": round(intinc_ann_m * ytd_factor * 1000.0, 2),
                        "EINTEXP": round(intexp_ann_m * ytd_factor * 1000.0, 2),
                        "NIMY": round(nimy_pct, 4),
                    }
                }
            )
        return httpx.Response(200, json={"meta": {"total": len(rows_payload)}, "data": rows_payload})

    return httpx.MockTransport(handler)


def _classify_asset_tier(earning_assets_m: float) -> str:
    if earning_assets_m < 1000.0:
        return "Community (<$1B)"
    if earning_assets_m <= 10000.0:
        return "Regional ($1B-$10B)"
    return "Super-Regional (>$10B)"


def _classify_funding_archetype(casa_share: float) -> str:
    if casa_share >= 0.60:
        return "Retail-CASA Core"
    if casa_share >= 0.35:
        return "Balanced Funding"
    return "Wholesale-Heavy"


def map_fdic_records_to_fact_call_reports(
    records: list[FDICFinancialRecord],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Map FDIC BankFind financial records into FactCallReports and DimBank DataFrames."""
    if not records:
        raise ValueError("Cannot map empty FDIC financial record list.")

    spec_by_name = {spec.name: spec for spec in ASSET_CLASSES}

    # Build deterministic BankID assignment sorted by FDICCertID
    unique_certs = sorted({rec.cert for rec in records})
    bank_id_by_cert = {cert: idx + 1 for idx, cert in enumerate(unique_certs)}

    bank_rows: dict[int, dict[str, object]] = {}
    fact_rows: list[dict[str, object]] = []
    line_id = 1

    for rec in records:
        bank_id = bank_id_by_cert[rec.cert]
        quarter_id = repdte_to_quarter_id(rec.repdte)
        peer_group = state_to_peer_group(rec.stalp)

        # Convert $000s -> $M with robust fallbacks when FDIC sub-schedules are zero/missing
        total_assets_m = max(rec.asset_k / 1000.0, 1.0)
        earning_assets_m = rec.ernast_k / 1000.0 if rec.ernast_k > 0 else total_assets_m * 0.90

        comm_m = rec.lnci_k / 1000.0
        mort_m = rec.lnre_k / 1000.0
        sec_m = rec.sc_k / 1000.0
        sched_sum = comm_m + mort_m + sec_m
        if sched_sum <= 0:
            comm_m = earning_assets_m * 0.35
            mort_m = earning_assets_m * 0.40
            sec_m = earning_assets_m * 0.25
        else:
            # Normalize to match total earning assets cleanly
            scale = earning_assets_m / sched_sum
            comm_m, mort_m, sec_m = comm_m * scale, mort_m * scale, sec_m * scale

        total_dep_m = rec.dep_k / 1000.0 if rec.dep_k > 0 else earning_assets_m * 0.88
        if rec.coredep_k > 0:
            casa_m = min(rec.coredep_k / 1000.0, total_dep_m)
        else:
            casa_m = total_dep_m * 0.50
        wholesale_m = max(0.0, total_dep_m - casa_m)
        casa_share = casa_m / total_dep_m if total_dep_m > 0 else 0.50

        # Annualize YTD interest income/expense based on quarter number
        q_num = quarter_id % 100
        annualize_factor = 4.0 / max(q_num, 1)
        intinc_ann_m = (rec.intinc_k / 1000.0) * annualize_factor
        intexp_ann_m = (rec.eintexp_k / 1000.0) * annualize_factor

        avg_asset_yield_pct = (intinc_ann_m / earning_assets_m * 100.0) if intinc_ann_m > 0 else 5.25
        avg_fund_cost_pct = (intexp_ann_m / total_dep_m * 100.0) if intexp_ann_m > 0 else 2.25
        if rec.nimy_pct is not None and intinc_ann_m == 0:
            avg_asset_yield_pct = max(rec.nimy_pct + avg_fund_cost_pct, 2.50)

        if rec.cert not in bank_rows:
            bank_rows[rec.cert] = {
                "BankID": bank_id,
                "FDICCertID": rec.cert,
                "BankName": rec.name,
                "PeerGroup": peer_group,
                "CharterType": _CHARTER_MAP.get(rec.bkclass.upper(), "National Bank"),
                "AssetTier": _classify_asset_tier(earning_assets_m),
                "FundingArchetype": _classify_funding_archetype(casa_share),
                "BaseEarningAssetsUSD_M": round(earning_assets_m, 2),
            }

        class_allocations = {
            "Commercial Loans": (comm_m, np.clip(avg_asset_yield_pct + 0.65, 1.0, 12.0)),
            "Mortgage Loans": (mort_m, np.clip(avg_asset_yield_pct - 0.35, 1.0, 10.0)),
            "Treasury Securities": (sec_m, np.clip(avg_asset_yield_pct - 0.90, 0.5, 8.0)),
            "Retail CASA Deposits": (casa_m, np.clip(avg_fund_cost_pct * 0.55, 0.05, 6.0)),
            "Wholesale Term Deposits": (wholesale_m, np.clip(avg_fund_cost_pct * 1.45, 0.25, 8.0)),
        }

        for class_name, (bal_m, rate_pct) in class_allocations.items():
            spec = spec_by_name[class_name]
            ann_flow = float(bal_m) * (float(rate_pct) / 100.0)
            sign = 1.0 if spec.balance_sheet_side == "Asset" else -1.0
            signed_ann = ann_flow * sign
            fact_rows.append(
                {
                    "CallReportLineID": line_id,
                    "BankID": bank_id,
                    "QuarterID": quarter_id,
                    "AssetClassID": spec.asset_class_id,
                    "PeerGroup": peer_group,
                    "AverageBalanceUSD_M": round(float(bal_m), 4),
                    "BaseRatePct": round(float(rate_pct), 4),
                    "RepricingBeta": round(spec.repricing_beta, 4),
                    "AnnualizedInterestFlowUSD_M": round(ann_flow, 4),
                    "QuarterlyInterestFlowUSD_M": round(ann_flow / 4.0, 4),
                    "SignedAnnualNIIUSD_M": round(signed_ann, 4),
                    "SignedQuarterlyNIIUSD_M": round(signed_ann / 4.0, 4),
                }
            )
            line_id += 1

    dim_bank = pd.DataFrame(list(bank_rows.values())).sort_values("BankID").reset_index(drop=True)
    fact_call_reports = pd.DataFrame(fact_rows)
    return fact_call_reports, dim_bank


def persist_multi_quarter_snapshot(
    records_by_repdte: dict[str, list[FDICFinancialRecord]],
    output_path: Path = FDIC_SNAPSHOT_PATH,
    source_mode: str = "live_fdic_api",
) -> dict[str, Any]:
    """Map multi-quarter FDIC Call Report records and persist structured JSON snapshot."""
    all_records = [rec for recs in records_by_repdte.values() for rec in recs]
    if not all_records:
        raise ValueError("Cannot persist empty multi-quarter FDIC snapshot.")

    fact_df, dim_bank = map_fdic_records_to_fact_call_reports(all_records)

    quarter_summaries: list[dict[str, Any]] = []
    for repdte in sorted(records_by_repdte.keys()):
        recs = records_by_repdte[repdte]
        if not recs:
            continue
        qid = repdte_to_quarter_id(repdte)
        q_fact = fact_df[fact_df["QuarterID"] == qid]
        ea_m = float(q_fact[q_fact["AssetClassID"].isin([1, 2, 3])]["AverageBalanceUSD_M"].sum())
        dep_m = float(q_fact[q_fact["AssetClassID"].isin([4, 5])]["AverageBalanceUSD_M"].sum())
        casa_m = float(q_fact[q_fact["AssetClassID"] == 4]["AverageBalanceUSD_M"].sum())
        nii_m = float(q_fact["SignedAnnualNIIUSD_M"].sum())
        quarter_summaries.append(
            {
                "repdte": repdte,
                "quarter_id": qid,
                "quarter_label": f"{qid // 100}-Q{qid % 100}",
                "institution_count": len({r.cert for r in recs}),
                "total_assets_usd_m": round(sum(r.asset_k for r in recs) / 1000.0, 2),
                "total_earning_assets_usd_m": round(ea_m, 2),
                "total_deposits_usd_m": round(dep_m, 2),
                "core_casa_share_pct": round((casa_m / dep_m * 100.0) if dep_m > 0 else 0.0, 2),
                "annualized_nii_usd_m": round(nii_m, 2),
                "weighted_nim_bps": round((nii_m / ea_m * 10000.0) if ea_m > 0 else 0.0, 2),
            }
        )

    snapshot_payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "endpoint": FDIC_FINANCIALS_URL,
        "source_mode": source_mode,
        "quarters_requested": sorted(records_by_repdte.keys()),
        "quarters_persisted": len(quarter_summaries),
        "total_records": len(all_records),
        "unique_institutions": int(len(dim_bank)),
        "mapped_fact_rows": int(len(fact_df)),
        "peer_group_breakdown": {
            str(k): int(v) for k, v in dim_bank["PeerGroup"].value_counts().sort_index().items()
        },
        "funding_archetype_breakdown": {
            str(k): int(v) for k, v in dim_bank["FundingArchetype"].value_counts().sort_index().items()
        },
        "quarter_summaries": quarter_summaries,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(snapshot_payload, indent=2), encoding="utf-8")
    return snapshot_payload


def refresh_fdic_multi_quarter_snapshot(
    repdtes: Sequence[str] = DEFAULT_FDIC_REPDTES,
    limit: int = 80,
    live: bool = False,
    offline_fallback: bool = True,
    output_path: Path = FDIC_SNAPSHOT_PATH,
) -> dict[str, Any]:
    """Fetch multi-quarter FDIC Call Reports (live or offline MockTransport fallback) and persist JSON."""
    if live:
        try:
            client = FDICBankFindClient(timeout=10.0, max_retries=2)
            records_by_repdte = client.fetch_multi_quarter_financials(repdtes=repdtes, limit=limit)
            if any(len(v) > 0 for v in records_by_repdte.values()):
                return persist_multi_quarter_snapshot(
                    records_by_repdte,
                    output_path=output_path,
                    source_mode="live_fdic_api",
                )
        except Exception as exc:
            if not offline_fallback:
                raise
            logger.warning("Live FDIC API unavailable (%s); using offline MockTransport fallback.", exc)

    mock_client = FDICBankFindClient(transport=build_offline_fdic_mock_transport())
    records_by_repdte = mock_client.fetch_multi_quarter_financials(repdtes=repdtes, limit=limit)
    source_mode = "offline_mock_fallback" if live else "offline_mock_transport"
    return persist_multi_quarter_snapshot(
        records_by_repdte,
        output_path=output_path,
        source_mode=source_mode,
    )


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for fetching live FDIC Call Reports via BankFind API."""
    parser = argparse.ArgumentParser(description="FDIC BankFind Call Report API Connector")
    parser.add_argument("--live", action="store_true", help="Fetch live records from banks.data.fdic.gov")
    parser.add_argument("--limit", type=int, default=40, help="Maximum institutions to fetch")
    parser.add_argument(
        "--filters",
        type=str,
        default="REPDTE:20251231 AND ASSET:[500000 TO *]",
        help="FDIC BankFind filter query",
    )
    parser.add_argument(
        "--save",
        action="store_true",
        help="Persist mapped CSVs to data/raw/fdic_bankfind_fact.csv",
    )
    args = parser.parse_args(argv)

    if not args.live:
        print(
            json.dumps(
                {
                    "status": "dry_run",
                    "endpoint": FDIC_FINANCIALS_URL,
                    "message": "Pass --live to fetch public FDIC BankFind Call Report financials.",
                },
                indent=2,
            )
        )
        return 0

    client = FDICBankFindClient()
    records = client.fetch_financials(filters=args.filters, limit=args.limit)
    fact, dim_bank = map_fdic_records_to_fact_call_reports(records)

    saved_path: str | None = None
    if args.save:
        RAW_DATA_DIR.mkdir(parents=True, exist_ok=True)
        out_csv = RAW_DATA_DIR / "fdic_bankfind_live.csv"
        merged = fact.merge(dim_bank[["BankID", "FDICCertID", "BankName", "CharterType", "AssetTier", "FundingArchetype"]], on="BankID")
        merged.to_csv(out_csv, index=False)
        saved_path = str(out_csv)

    print(
        json.dumps(
            {
                "status": "ok",
                "endpoint": FDIC_FINANCIALS_URL,
                "records_fetched": len(records),
                "banks_mapped": int(len(dim_bank)),
                "fact_rows_mapped": int(len(fact)),
                "saved_csv": saved_path,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
