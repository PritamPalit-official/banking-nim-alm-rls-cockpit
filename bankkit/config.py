"""Domain constants and configuration for FDIC Call Report ALM & RLS cockpit."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

SEED: int = 42
NUM_BANKS: int = 80
BANKS_PER_PEER: int = 20

PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent
RAW_DATA_DIR: Path = PROJECT_ROOT / "data" / "raw"
EXPORT_DIR: Path = PROJECT_ROOT / "data" / "export"
IMAGES_DIR: Path = PROJECT_ROOT / "images"
DOCS_DIR: Path = PROJECT_ROOT / "docs"
ASSETS_DIR: Path = PROJECT_ROOT / "assets"
SQL_PATH: Path = PROJECT_ROOT / "sql" / "bank_alm_warehouse.sql"
FDIC_SNAPSHOT_PATH: Path = EXPORT_DIR / "fdic_multi_quarter_snapshot.json"
BENCHMARK_PATH: Path = ASSETS_DIR / "benchmark_results.json"

DEFAULT_FDIC_REPDTES: tuple[str, ...] = (
    "20241231",
    "20250331",
    "20250630",
    "20250930",
    "20251231",
)

PEER_GROUPS: tuple[str, ...] = ("West", "Northeast", "Midwest", "South")

# 16 quarterly snapshots from 2022-Q1 to 2025-Q4
QUARTERS: tuple[dict[str, object], ...] = (
    {"QuarterID": 202201, "QuarterLabel": "2022-Q1", "Year": 2022, "QuarterNum": 1, "FedFundsPct": 0.50},
    {"QuarterID": 202202, "QuarterLabel": "2022-Q2", "Year": 2022, "QuarterNum": 2, "FedFundsPct": 1.38},
    {"QuarterID": 202203, "QuarterLabel": "2022-Q3", "Year": 2022, "QuarterNum": 3, "FedFundsPct": 2.63},
    {"QuarterID": 202204, "QuarterLabel": "2022-Q4", "Year": 2022, "QuarterNum": 4, "FedFundsPct": 3.88},
    {"QuarterID": 202301, "QuarterLabel": "2023-Q1", "Year": 2023, "QuarterNum": 1, "FedFundsPct": 4.63},
    {"QuarterID": 202302, "QuarterLabel": "2023-Q2", "Year": 2023, "QuarterNum": 2, "FedFundsPct": 5.13},
    {"QuarterID": 202303, "QuarterLabel": "2023-Q3", "Year": 2023, "QuarterNum": 3, "FedFundsPct": 5.38},
    {"QuarterID": 202304, "QuarterLabel": "2023-Q4", "Year": 2023, "QuarterNum": 4, "FedFundsPct": 5.38},
    {"QuarterID": 202401, "QuarterLabel": "2024-Q1", "Year": 2024, "QuarterNum": 1, "FedFundsPct": 5.38},
    {"QuarterID": 202402, "QuarterLabel": "2024-Q2", "Year": 2024, "QuarterNum": 2, "FedFundsPct": 5.38},
    {"QuarterID": 202403, "QuarterLabel": "2024-Q3", "Year": 2024, "QuarterNum": 3, "FedFundsPct": 5.13},
    {"QuarterID": 202404, "QuarterLabel": "2024-Q4", "Year": 2024, "QuarterNum": 4, "FedFundsPct": 4.63},
    {"QuarterID": 202501, "QuarterLabel": "2025-Q1", "Year": 2025, "QuarterNum": 1, "FedFundsPct": 4.38},
    {"QuarterID": 202502, "QuarterLabel": "2025-Q2", "Year": 2025, "QuarterNum": 2, "FedFundsPct": 4.38},
    {"QuarterID": 202503, "QuarterLabel": "2025-Q3", "Year": 2025, "QuarterNum": 3, "FedFundsPct": 4.13},
    {"QuarterID": 202504, "QuarterLabel": "2025-Q4", "Year": 2025, "QuarterNum": 4, "FedFundsPct": 3.88},
)


@dataclass(frozen=True)
class AssetClassSpec:
    asset_class_id: int
    name: str
    balance_sheet_side: str  # "Asset" or "Liability"
    fdic_schedule: str
    repricing_beta: float
    base_spread_pct: float
    rate_sensitivity_bucket: str


# 5 Balance-Sheet Asset & Liability Classes (3 Earning Asset classes + 2 Deposit/Funding classes)
ASSET_CLASSES: tuple[AssetClassSpec, ...] = (
    AssetClassSpec(
        asset_class_id=1,
        name="Commercial Loans",
        balance_sheet_side="Asset",
        fdic_schedule="RC-C Part I (C&I)",
        repricing_beta=0.80,
        base_spread_pct=2.65,
        rate_sensitivity_bucket="Floating / Short Repricing",
    ),
    AssetClassSpec(
        asset_class_id=2,
        name="Mortgage Loans",
        balance_sheet_side="Asset",
        fdic_schedule="RC-C Part I (1-4 Family & CRE)",
        repricing_beta=0.35,
        base_spread_pct=2.95,
        rate_sensitivity_bucket="Fixed / Long Duration",
    ),
    AssetClassSpec(
        asset_class_id=3,
        name="Treasury Securities",
        balance_sheet_side="Asset",
        fdic_schedule="RC-B (UST & Agency AFS/HTM)",
        repricing_beta=0.55,
        base_spread_pct=1.45,
        rate_sensitivity_bucket="Medium Duration Ladder",
    ),
    AssetClassSpec(
        asset_class_id=4,
        name="Retail CASA Deposits",
        balance_sheet_side="Liability",
        fdic_schedule="RC-E (Core Transaction & Savings)",
        repricing_beta=0.25,
        base_spread_pct=0.18,
        rate_sensitivity_bucket="Low-Beta Sticky Core",
    ),
    AssetClassSpec(
        asset_class_id=5,
        name="Wholesale Term Deposits",
        balance_sheet_side="Liability",
        fdic_schedule="RC-E / RC-M (Jumbo CDs & FHLB)",
        repricing_beta=0.75,
        base_spread_pct=0.55,
        rate_sensitivity_bucket="High-Beta Rate Sensitive",
    ),
)

SECURITY_ROLES: tuple[dict[str, object], ...] = (
    {
        "SecurityID": 1,
        "PeerGroup": "West",
        "TreasuryEmail": "west.treasury@bank.in",
        "GroupCROEmail": "cro@bank.in",
        "RoleTitle": "Regional Treasury Head - West",
        "CRORoleTitle": "Group Chief Risk Officer (CRO)",
    },
    {
        "SecurityID": 2,
        "PeerGroup": "Northeast",
        "TreasuryEmail": "northeast.treasury@bank.in",
        "GroupCROEmail": "cro@bank.in",
        "RoleTitle": "Regional Treasury Head - Northeast",
        "CRORoleTitle": "Group Chief Risk Officer (CRO)",
    },
    {
        "SecurityID": 3,
        "PeerGroup": "Midwest",
        "TreasuryEmail": "midwest.treasury@bank.in",
        "GroupCROEmail": "cro@bank.in",
        "RoleTitle": "Regional Treasury Head - Midwest",
        "CRORoleTitle": "Group Chief Risk Officer (CRO)",
    },
    {
        "SecurityID": 4,
        "PeerGroup": "South",
        "TreasuryEmail": "south.treasury@bank.in",
        "GroupCROEmail": "cro@bank.in",
        "RoleTitle": "Regional Treasury Head - South",
        "CRORoleTitle": "Group Chief Risk Officer (CRO)",
    },
)

SHOCK_SCENARIOS_BPS: tuple[int, ...] = (0, 100, 200)
