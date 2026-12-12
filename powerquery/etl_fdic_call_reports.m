// =============================================================================
// Power Query (M) ETL: FDIC Call Reports & ALM Balance Sheet Star Schema
// File: powerquery/etl_fdic_call_reports.m
// Purpose: Standardize types, unpivot wide quarterly balance-sheet items (if
//          ingesting raw wide FFIEC Call Report extracts), and emit Star Schema
//          queries: FactCallReports, DimBank, DimQuarter, DimAssetClass, DimSecurityMap.
// =============================================================================

section FDIC_ALM_ETL;

// Parameter: Update pExportFolder to point to local data/export/ directory
// Example: "C:\Users\prita\.gemini\antigravity\scratch\banking-nim-alm-rls-cockpit\data\export"

shared pExportFolder = "data\\export" meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true];

// -----------------------------------------------------------------------------
// 1. Optional Wide-to-Long Unpivot Helper for Raw FDIC Call Report Extracts
//    Converts wide balance columns (CommercialLoans_M, MortgageLoans_M, ...)
//    into normalized FactCallReports grain (Bank x Quarter x AssetClass).
// -----------------------------------------------------------------------------
shared fnUnpivotQuarterlyCallReports = (RawWideTable as table) as table =>
let
    TypedBase = Table.TransformColumnTypes(
        RawWideTable,
        {
            {"BankID", Int64.Type},
            {"QuarterID", Int64.Type},
            {"PeerGroup", type text}
        }
    ),
    UnpivotedBalances = Table.UnpivotOtherColumns(
        TypedBase,
        {"BankID", "QuarterID", "PeerGroup"},
        "RawBalanceColumn",
        "AverageBalanceUSD_M"
    ),
    CleanedAssetClass = Table.TransformColumns(
        UnpivotedBalances,
        {
            {"RawBalanceColumn", each Text.Replace(Text.Replace(_, "_USD_M", ""), "_", " "), type text}
        }
    ),
    Renamed = Table.RenameColumns(CleanedAssetClass, {{"RawBalanceColumn", "AssetClass"}}),
    TypedFinal = Table.TransformColumnTypes(Renamed, {{"AverageBalanceUSD_M", type number}})
in
    TypedFinal;

// -----------------------------------------------------------------------------
// 2. DimBank (80 Banks across 4 Regional Peer Groups)
// -----------------------------------------------------------------------------
shared DimBank =
let
    Source = Csv.Document(
        File.Contents(pExportFolder & "\\DimBank.csv"),
        [Delimiter=",", Columns=8, Encoding=65001, QuoteStyle=QuoteStyle.None]
    ),
    PromotedHeaders = Table.PromoteHeaders(Source, [PromoteAllScalars=true]),
    ChangedType = Table.TransformColumnTypes(
        PromotedHeaders,
        {
            {"BankID", Int64.Type},
            {"FDICCertID", Int64.Type},
            {"BankName", type text},
            {"PeerGroup", type text},
            {"CharterType", type text},
            {"AssetTier", type text},
            {"FundingArchetype", type text},
            {"BaseEarningAssetsUSD_M", type number}
        }
    ),
    TrimmedText = Table.TransformColumns(
        ChangedType,
        {
            {"BankName", Text.Trim, type text},
            {"PeerGroup", Text.Trim, type text},
            {"FundingArchetype", Text.Trim, type text}
        }
    )
in
    TrimmedText;

// -----------------------------------------------------------------------------
// 3. DimQuarter (16 Quarterly Snapshots: 2022-Q1 to 2025-Q4)
// -----------------------------------------------------------------------------
shared DimQuarter =
let
    Source = Csv.Document(
        File.Contents(pExportFolder & "\\DimQuarter.csv"),
        [Delimiter=",", Columns=7, Encoding=65001, QuoteStyle=QuoteStyle.None]
    ),
    PromotedHeaders = Table.PromoteHeaders(Source, [PromoteAllScalars=true]),
    ChangedType = Table.TransformColumnTypes(
        PromotedHeaders,
        {
            {"QuarterID", Int64.Type},
            {"QuarterLabel", type text},
            {"Year", Int64.Type},
            {"QuarterNum", Int64.Type},
            {"QuarterIndex", Int64.Type},
            {"QuarterStartDate", type date},
            {"FedFundsPct", type number}
        }
    )
in
    ChangedType;

// -----------------------------------------------------------------------------
// 4. DimAssetClass (5 Balance Sheet Classes + Deposit/Asset Repricing Betas)
// -----------------------------------------------------------------------------
shared DimAssetClass =
let
    Source = Csv.Document(
        File.Contents(pExportFolder & "\\DimAssetClass.csv"),
        [Delimiter=",", Columns=7, Encoding=65001, QuoteStyle=QuoteStyle.None]
    ),
    PromotedHeaders = Table.PromoteHeaders(Source, [PromoteAllScalars=true]),
    ChangedType = Table.TransformColumnTypes(
        PromotedHeaders,
        {
            {"AssetClassID", Int64.Type},
            {"AssetClass", type text},
            {"BalanceSheetSide", type text},
            {"FDICSchedule", type text},
            {"RepricingBeta", type number},
            {"BaseSpreadPct", type number},
            {"RateSensitivityBucket", type text}
        }
    )
in
    ChangedType;

// -----------------------------------------------------------------------------
// 5. DimSecurityMap (1:* Dynamic RLS Bridge on PeerGroup)
// -----------------------------------------------------------------------------
shared DimSecurityMap =
let
    Source = Csv.Document(
        File.Contents(pExportFolder & "\\DimSecurityMap.csv"),
        [Delimiter=",", Columns=6, Encoding=65001, QuoteStyle=QuoteStyle.None]
    ),
    PromotedHeaders = Table.PromoteHeaders(Source, [PromoteAllScalars=true]),
    ChangedType = Table.TransformColumnTypes(
        PromotedHeaders,
        {
            {"SecurityID", Int64.Type},
            {"PeerGroup", type text},
            {"TreasuryEmail", type text},
            {"GroupCROEmail", type text},
            {"RoleTitle", type text},
            {"CRORoleTitle", type text}
        }
    ),
    NormalizedEmails = Table.TransformColumns(
        ChangedType,
        {
            {"TreasuryEmail", each Text.Lower(Text.Trim(_)), type text},
            {"GroupCROEmail", each Text.Lower(Text.Trim(_)), type text}
        }
    )
in
    NormalizedEmails;

// -----------------------------------------------------------------------------
// 6. FactCallReports (Grain: BankID x QuarterID x AssetClassID)
//    Demonstrates standardizing numeric types & unpivoting quarterly balance/flow
//    attributes cleanly before loading into Power BI Star Schema.
// -----------------------------------------------------------------------------
shared FactCallReports =
let
    Source = Csv.Document(
        File.Contents(pExportFolder & "\\FactCallReports.csv"),
        [Delimiter=",", Columns=12, Encoding=65001, QuoteStyle=QuoteStyle.None]
    ),
    PromotedHeaders = Table.PromoteHeaders(Source, [PromoteAllScalars=true]),
    ChangedType = Table.TransformColumnTypes(
        PromotedHeaders,
        {
            {"CallReportLineID", Int64.Type},
            {"BankID", Int64.Type},
            {"QuarterID", Int64.Type},
            {"AssetClassID", Int64.Type},
            {"PeerGroup", type text},
            {"AverageBalanceUSD_M", type number},
            {"BaseRatePct", type number},
            {"RepricingBeta", type number},
            {"AnnualizedInterestFlowUSD_M", type number},
            {"QuarterlyInterestFlowUSD_M", type number},
            {"SignedAnnualNIIUSD_M", type number},
            {"SignedQuarterlyNIIUSD_M", type number}
        }
    ),
    ValidatedRows = Table.SelectRows(
        ChangedType,
        each [AverageBalanceUSD_M] >= 0 and [QuarterID] <> null and [BankID] <> null
    )
in
    ValidatedRows;
