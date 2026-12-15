-- =============================================================================
-- Banking Treasury Liquidity, NIM & Rate-Shock ALM Star Schema Warehouse
-- Compatible with DuckDB & ANSI SQL (PL-300 / FFIEC Call Report Warehouse)
-- =============================================================================

CREATE OR REPLACE TABLE DimBank (
    BankID                  INTEGER PRIMARY KEY,
    FDICCertID              INTEGER NOT NULL UNIQUE,
    BankName                VARCHAR NOT NULL,
    PeerGroup               VARCHAR NOT NULL,
    CharterType             VARCHAR NOT NULL,
    AssetTier               VARCHAR NOT NULL,
    FundingArchetype        VARCHAR NOT NULL,
    BaseEarningAssetsUSD_M  DOUBLE NOT NULL
);

CREATE OR REPLACE TABLE DimQuarter (
    QuarterID               INTEGER PRIMARY KEY,
    QuarterLabel            VARCHAR NOT NULL UNIQUE,
    Year                    INTEGER NOT NULL,
    QuarterNum              INTEGER NOT NULL,
    QuarterIndex            INTEGER NOT NULL,
    QuarterStartDate        DATE NOT NULL,
    FedFundsPct             DOUBLE NOT NULL
);

CREATE OR REPLACE TABLE DimAssetClass (
    AssetClassID            INTEGER PRIMARY KEY,
    AssetClass              VARCHAR NOT NULL UNIQUE,
    BalanceSheetSide        VARCHAR NOT NULL CHECK (BalanceSheetSide IN ('Asset', 'Liability')),
    FDICSchedule            VARCHAR NOT NULL,
    RepricingBeta           DOUBLE NOT NULL,
    BaseSpreadPct           DOUBLE NOT NULL,
    RateSensitivityBucket   VARCHAR NOT NULL
);

CREATE OR REPLACE TABLE DimSecurityMap (
    SecurityID              INTEGER PRIMARY KEY,
    PeerGroup               VARCHAR NOT NULL UNIQUE,
    TreasuryEmail           VARCHAR NOT NULL,
    GroupCROEmail           VARCHAR NOT NULL,
    RoleTitle               VARCHAR NOT NULL,
    CRORoleTitle            VARCHAR NOT NULL
);

CREATE OR REPLACE TABLE FactCallReports (
    CallReportLineID            INTEGER PRIMARY KEY,
    BankID                      INTEGER NOT NULL REFERENCES DimBank(BankID),
    QuarterID                   INTEGER NOT NULL REFERENCES DimQuarter(QuarterID),
    AssetClassID                INTEGER NOT NULL REFERENCES DimAssetClass(AssetClassID),
    PeerGroup                   VARCHAR NOT NULL REFERENCES DimSecurityMap(PeerGroup),
    AverageBalanceUSD_M         DOUBLE NOT NULL,
    BaseRatePct                 DOUBLE NOT NULL,
    RepricingBeta               DOUBLE NOT NULL,
    AnnualizedInterestFlowUSD_M DOUBLE NOT NULL,
    QuarterlyInterestFlowUSD_M  DOUBLE NOT NULL,
    SignedAnnualNIIUSD_M        DOUBLE NOT NULL,
    SignedQuarterlyNIIUSD_M     DOUBLE NOT NULL
);

-- =============================================================================
-- Analytical View: Bank-Quarter NII, NIM, Deposit Beta & +100 / +200 Bps Shocks
-- =============================================================================
CREATE OR REPLACE VIEW vw_bank_quarter_alm AS
WITH base_agg AS (
    SELECT
        f.BankID,
        b.FDICCertID,
        b.BankName,
        f.PeerGroup,
        b.CharterType,
        b.AssetTier,
        b.FundingArchetype,
        f.QuarterID,
        q.QuarterLabel,
        q.Year,
        q.QuarterNum,
        q.QuarterIndex,
        q.FedFundsPct,
        SUM(CASE WHEN a.BalanceSheetSide = 'Asset' THEN f.AverageBalanceUSD_M ELSE 0.0 END) AS EarningAssets_M,
        SUM(CASE WHEN a.BalanceSheetSide = 'Liability' THEN f.AverageBalanceUSD_M ELSE 0.0 END) AS InterestBearingLiab_M,
        SUM(CASE WHEN a.AssetClass = 'Retail CASA Deposits' THEN f.AverageBalanceUSD_M ELSE 0.0 END) AS RetailCASA_M,
        SUM(CASE WHEN a.AssetClass = 'Wholesale Term Deposits' THEN f.AverageBalanceUSD_M ELSE 0.0 END) AS WholesaleTerm_M,
        SUM(CASE WHEN a.BalanceSheetSide = 'Asset' THEN f.AverageBalanceUSD_M * f.RepricingBeta ELSE 0.0 END) AS WeightedAssetBetaNum,
        SUM(CASE WHEN a.BalanceSheetSide = 'Liability' THEN f.AverageBalanceUSD_M * f.RepricingBeta ELSE 0.0 END) AS WeightedLiabBetaNum,
        SUM(f.SignedAnnualNIIUSD_M) AS NII_Base_M,
        SUM(
            CASE
                WHEN a.BalanceSheetSide = 'Asset'
                THEN f.AverageBalanceUSD_M * GREATEST(0.0, f.BaseRatePct + f.RepricingBeta * 1.0) / 100.0
                ELSE -f.AverageBalanceUSD_M * GREATEST(0.0, f.BaseRatePct + f.RepricingBeta * 1.0) / 100.0
            END
        ) AS NII_Plus100_M,
        SUM(
            CASE
                WHEN a.BalanceSheetSide = 'Asset'
                THEN f.AverageBalanceUSD_M * GREATEST(0.0, f.BaseRatePct + f.RepricingBeta * 2.0) / 100.0
                ELSE -f.AverageBalanceUSD_M * GREATEST(0.0, f.BaseRatePct + f.RepricingBeta * 2.0) / 100.0
            END
        ) AS NII_Plus200_M
    FROM FactCallReports AS f
    INNER JOIN DimBank AS b ON f.BankID = b.BankID
    INNER JOIN DimQuarter AS q ON f.QuarterID = q.QuarterID
    INNER JOIN DimAssetClass AS a ON f.AssetClassID = a.AssetClassID
    GROUP BY
        f.BankID, b.FDICCertID, b.BankName, f.PeerGroup, b.CharterType, b.AssetTier,
        b.FundingArchetype, f.QuarterID, q.QuarterLabel, q.Year, q.QuarterNum,
        q.QuarterIndex, q.FedFundsPct
),

with_ratios AS (
    SELECT
        *,
        (NII_Base_M / NULLIF(EarningAssets_M, 0.0)) * 10000.0 AS NIM_Base_Bps,
        (NII_Plus100_M / NULLIF(EarningAssets_M, 0.0)) * 10000.0 AS NIM_Plus100_Bps,
        (NII_Plus200_M / NULLIF(EarningAssets_M, 0.0)) * 10000.0 AS NIM_Plus200_Bps,
        WeightedAssetBetaNum / NULLIF(EarningAssets_M, 0.0) AS BlendedAssetBeta,
        WeightedLiabBetaNum / NULLIF(InterestBearingLiab_M, 0.0) AS BlendedDepositBeta,
        (RetailCASA_M / NULLIF(InterestBearingLiab_M, 0.0)) * 100.0 AS CASASharePct
    FROM base_agg
),

final_metrics AS (
    SELECT
        *,
        (NIM_Plus100_Bps - NIM_Base_Bps) AS NIM_Delta_Plus100_Bps,
        (NIM_Plus200_Bps - NIM_Base_Bps) AS NIM_Delta_Plus200_Bps,
        NIM_Base_Bps - LAG(NIM_Base_Bps, 1) OVER (PARTITION BY BankID ORDER BY QuarterIndex) AS NIM_QoQ_Bps_Change,
        NIM_Base_Bps - LAG(NIM_Base_Bps, 4) OVER (PARTITION BY BankID ORDER BY QuarterIndex) AS NIM_YoY_Bps_Change
    FROM with_ratios
)

SELECT * FROM final_metrics;

-- =============================================================================
-- Analytical View: Peer Group Rate-Shock & Deposit Beta Summary
-- =============================================================================
CREATE OR REPLACE VIEW vw_peer_group_rate_shock AS
SELECT
    QuarterID,
    QuarterLabel,
    PeerGroup,
    COUNT(DISTINCT BankID) AS BankCount,
    SUM(EarningAssets_M) AS TotalEarningAssets_M,
    SUM(InterestBearingLiab_M) AS TotalLiabilities_M,
    SUM(NII_Base_M) AS Total_NII_Base_M,
    SUM(NII_Plus100_M) AS Total_NII_Plus100_M,
    SUM(NII_Plus200_M) AS Total_NII_Plus200_M,
    (SUM(NII_Base_M) / NULLIF(SUM(EarningAssets_M), 0.0)) * 10000.0 AS Peer_NIM_Base_Bps,
    (SUM(NII_Plus100_M) / NULLIF(SUM(EarningAssets_M), 0.0)) * 10000.0 AS Peer_NIM_Plus100_Bps,
    (SUM(NII_Plus200_M) / NULLIF(SUM(EarningAssets_M), 0.0)) * 10000.0 AS Peer_NIM_Plus200_Bps,
    ((SUM(NII_Plus100_M) - SUM(NII_Base_M)) / NULLIF(SUM(EarningAssets_M), 0.0)) * 10000.0 AS Peer_NIM_Delta_Plus100_Bps,
    ((SUM(NII_Plus200_M) - SUM(NII_Base_M)) / NULLIF(SUM(EarningAssets_M), 0.0)) * 10000.0 AS Peer_NIM_Delta_Plus200_Bps,
    SUM(WeightedLiabBetaNum) / NULLIF(SUM(InterestBearingLiab_M), 0.0) AS Peer_BlendedDepositBeta,
    (SUM(RetailCASA_M) / NULLIF(SUM(InterestBearingLiab_M), 0.0)) * 100.0 AS Peer_CASASharePct
FROM vw_bank_quarter_alm
GROUP BY QuarterID, QuarterLabel, PeerGroup;
