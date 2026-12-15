"""Scale benchmark for vectorized ALM math, Basel III curve shocks, RLS & DuckDB warehouse."""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from bankkit.alm_math import (  # noqa: E402
    apply_rls_filter,
    compute_bank_quarter_alm_summary,
    compute_basel_curve_shock_summary,
)
from bankkit.config import BENCHMARK_PATH  # noqa: E402
from bankkit.generator import load_or_generate_call_reports  # noqa: E402
from bankkit.warehouse import build_duckdb_warehouse  # noqa: E402


def _scale_dataset(
    fact: pd.DataFrame,
    dim_bank: pd.DataFrame,
    target_banks: int,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Replicate deterministic 80-bank Star Schema cleanly to target_banks with unique BankID/FDICCertID."""
    base_banks = len(dim_bank)
    if target_banks <= base_banks:
        return fact.copy(), dim_bank.copy()

    repeats = (target_banks + base_banks - 1) // base_banks
    bank_chunks: list[pd.DataFrame] = []
    fact_chunks: list[pd.DataFrame] = []
    fact_offset = 0

    for rep_idx in range(repeats):
        b_copy = dim_bank.copy()
        id_shift = rep_idx * base_banks
        b_copy["BankID"] = b_copy["BankID"] + id_shift
        b_copy["FDICCertID"] = b_copy["FDICCertID"] + rep_idx * 100_000
        if rep_idx > 0:
            b_copy["BankName"] = b_copy["BankName"] + f" #{rep_idx + 1}"
        bank_chunks.append(b_copy)

        f_copy = fact.copy()
        f_copy["BankID"] = f_copy["BankID"] + id_shift
        f_copy["CallReportLineID"] = np.arange(fact_offset + 1, fact_offset + len(f_copy) + 1)
        fact_offset += len(f_copy)
        fact_chunks.append(f_copy)

    scaled_bank = pd.concat(bank_chunks, ignore_index=True).iloc[:target_banks].copy()
    valid_ids = set(scaled_bank["BankID"].tolist())
    scaled_fact = pd.concat(fact_chunks, ignore_index=True)
    scaled_fact = scaled_fact[scaled_fact["BankID"].isin(valid_ids)].copy()
    scaled_fact["CallReportLineID"] = np.arange(1, len(scaled_fact) + 1)
    return scaled_fact, scaled_bank


def run_benchmark(bank_tiers: tuple[int, ...] = (80, 500, 2000)) -> dict[str, Any]:
    """Run scaling benchmark across bank counts and return structured timing metrics."""
    fact, dim_bank, dim_quarter, dim_asset_class, dim_security_map, _ = load_or_generate_call_reports()
    latest_q = str(dim_quarter.sort_values("QuarterIndex").iloc[-1]["QuarterLabel"])

    results: list[dict[str, Any]] = []
    for n_banks in bank_tiers:
        s_fact, s_bank = _scale_dataset(fact, dim_bank, n_banks)

        t0 = time.perf_counter()
        summary = compute_bank_quarter_alm_summary(s_fact, s_bank, dim_quarter, dim_asset_class)
        t_alm = (time.perf_counter() - t0) * 1000.0

        t1 = time.perf_counter()
        _ = compute_basel_curve_shock_summary(s_fact, s_bank, dim_quarter, dim_asset_class, quarter_label=latest_q)
        t_basel = (time.perf_counter() - t1) * 1000.0

        t2 = time.perf_counter()
        _ = apply_rls_filter(summary, "west.treasury@bank.in", dim_security_map)
        t_rls = (time.perf_counter() - t2) * 1000.0

        t3 = time.perf_counter()
        conn = build_duckdb_warehouse(s_fact, s_bank, dim_quarter, dim_asset_class, dim_security_map)
        duck_rows = int(conn.execute("SELECT COUNT(*) FROM vw_bank_quarter_alm;").fetchone()[0])
        conn.close()
        t_duck = (time.perf_counter() - t3) * 1000.0

        total_ms = t_alm + t_basel + t_rls + t_duck
        fact_rows = int(len(s_fact))
        rows_per_sec = round(fact_rows / (total_ms / 1000.0), 1) if total_ms > 0 else 0.0

        results.append(
            {
                "banks": int(len(s_bank)),
                "quarters": int(len(dim_quarter)),
                "fact_rows": fact_rows,
                "duckdb_view_rows": duck_rows,
                "alm_summary_ms": round(t_alm, 2),
                "basel_curve_shocks_ms": round(t_basel, 2),
                "rls_filter_ms": round(t_rls, 2),
                "duckdb_warehouse_ms": round(t_duck, 2),
                "total_ms": round(total_ms, 2),
                "throughput_fact_rows_per_sec": rows_per_sec,
            }
        )

    return {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "tiers": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run ALM engine scale benchmark.")
    parser.add_argument(
        "--tiers",
        type=str,
        default="80,500,2000",
        help="Comma-separated bank counts to benchmark.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=BENCHMARK_PATH,
        help="Destination JSON path.",
    )
    args = parser.parse_args(argv)
    tiers = tuple(int(x.strip()) for x in args.tiers.split(",") if x.strip())
    report = run_benchmark(bank_tiers=tiers)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
