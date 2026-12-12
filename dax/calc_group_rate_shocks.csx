// =============================================================================
// Tabular Editor 2 C# Script: Rate-Shock & Time-Intelligence Calculation Group
// File: dax/calc_group_rate_shocks.csx
// Creates Calculation Group: "ALM Rate Shock & Trend"
// Items:
//   1. Actual
//   2. QoQ Bps Change
//   3. YoY Bps Change
//   4. +100 Bps Shock
//   5. +200 Bps Shock
// =============================================================================

var cgName = "ALM Rate Shock & Trend";
var existing = Model.Tables.OfType<CalculationGroupTable>().FirstOrDefault(t => t.Name == cgName);
if (existing != null) {
    existing.Delete();
}

var cg = Model.AddCalculationGroup(cgName);
cg.Columns[0].Name = "ALM Scenario";
cg.Description = "Switches NIM / NII measures across Actual, QoQ/YoY Bps Change, and +100/+200 Bps Deposit-Beta Shocks.";

// 1. Actual (Ordinal 0)
var itemActual = cg.AddCalculationItem("Actual", "SELECTEDMEASURE()");
itemActual.Ordinal = 0;

// 2. QoQ Bps Change (Ordinal 1)
var itemQoQ = cg.AddCalculationItem(
    "QoQ Bps Change",
    @"
    VAR _curIdx = MAX(DimQuarter[QuarterIndex])
    VAR _curVal = SELECTEDMEASURE()
    VAR _prevVal =
        CALCULATE(
            SELECTEDMEASURE(),
            REMOVEFILTERS(DimQuarter),
            DimQuarter[QuarterIndex] = _curIdx - 1
        )
    RETURN
        IF(
            ISSELECTEDMEASURE([Base NIM (Bps)]),
            IF(NOT ISBLANK(_prevVal), _curVal - _prevVal, BLANK()),
            _curVal - _prevVal
        )
    "
);
itemQoQ.Ordinal = 1;
itemQoQ.FormatStringExpression = "\"+0.0;-0.0;0.0\"";

// 3. YoY Bps Change (Ordinal 2)
var itemYoY = cg.AddCalculationItem(
    "YoY Bps Change",
    @"
    VAR _curIdx = MAX(DimQuarter[QuarterIndex])
    VAR _curVal = SELECTEDMEASURE()
    VAR _prevYrVal =
        CALCULATE(
            SELECTEDMEASURE(),
            REMOVEFILTERS(DimQuarter),
            DimQuarter[QuarterIndex] = _curIdx - 4
        )
    RETURN
        IF(
            ISSELECTEDMEASURE([Base NIM (Bps)]),
            IF(NOT ISBLANK(_prevYrVal), _curVal - _prevYrVal, BLANK()),
            _curVal - _prevYrVal
        )
    "
);
itemYoY.Ordinal = 2;
itemYoY.FormatStringExpression = "\"+0.0;-0.0;0.0\"";

// 4. +100 Bps Shock (Ordinal 3)
var itemShock100 = cg.AddCalculationItem(
    "+100 Bps Shock",
    @"
    IF(
        ISSELECTEDMEASURE([Base NII ($M)]),
        [NII +100 Bps Shock ($M)],
        IF(
            ISSELECTEDMEASURE([Base NIM (Bps)]),
            [NIM +100 Bps Shock (Bps)],
            SELECTEDMEASURE()
        )
    )
    "
);
itemShock100.Ordinal = 3;

// 5. +200 Bps Shock (Ordinal 4)
var itemShock200 = cg.AddCalculationItem(
    "+200 Bps Shock",
    @"
    IF(
        ISSELECTEDMEASURE([Base NII ($M)]),
        [NII +200 Bps Shock ($M)],
        IF(
            ISSELECTEDMEASURE([Base NIM (Bps)]),
            [NIM +200 Bps Shock (Bps)],
            SELECTEDMEASURE()
        )
    )
    "
);
itemShock200.Ordinal = 4;
