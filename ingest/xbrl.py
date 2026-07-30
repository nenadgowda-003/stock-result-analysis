"""
Parse SEBI Integrated Filing XBRL instances (in-capmkt taxonomy).

One quarter per file. Facts are resolved via their contextRef: only contexts
without scenario/segment dimensions refer to the primary reporting period —
dimensioned contexts (e.g. OneExpenses1D) repeat tags like OtherExpenses for
breakdown rows and must be excluded.

Values are absolute INR despite the LevelOfRounding tag.
"""
from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from typing import Any

_XBRLI = "{http://www.xbrl.org/2003/instance}"

# local tag name -> output field (numeric facts, INR / INR-per-share)
_NUM_TAGS = {
    "RevenueFromOperations": "revenue",
    "OtherIncome": "other_income",
    "Income": "total_income",
    "Expenses": "expenses",
    "EmployeeBenefitExpense": "employee_cost",
    "FinanceCosts": "finance_cost",
    "DepreciationDepletionAndAmortisationExpense": "depreciation",
    "ProfitBeforeExceptionalItemsAndTax": "pbt_before_exceptional",
    "ExceptionalItemsBeforeTax": "exceptional",
    "ProfitBeforeTax": "pbt",
    "TaxExpense": "tax",
    "ProfitLossForPeriod": "pat",
    "BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations": "eps_basic",
    "DilutedEarningsLossPerShareFromContinuingAndDiscontinuedOperations": "eps_diluted",
}

_TEXT_TAGS = {
    "Symbol": "symbol",
    "ReportingQuarter": "reporting_quarter",
    "DateOfStartOfReportingPeriod": "period_start",
    "DateOfEndOfReportingPeriod": "period_end",
    "NatureOfReportStandaloneConsolidated": "consolidated",
    "DateOfBoardMeetingWhenFinancialResultsWereApproved": "board_meeting_date",
    "EndTimeOfBoardMeeting": "board_meeting_end",
    "DisclosureOfNotesOnFinancialResultsExplanatoryTextBlock": "notes_text",
}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _plain_contexts(root: ET.Element) -> set[str]:
    """Context ids with no scenario/segment dimensions (primary period facts)."""
    plain: set[str] = set()
    for ctx in root.iter(f"{_XBRLI}context"):
        if ctx.find(f"{_XBRLI}scenario") is None and \
           ctx.find(f".//{_XBRLI}segment") is None:
            plain.add(ctx.get("id", ""))
    return plain


def parse_filing(xml_bytes: bytes) -> dict[str, Any]:
    """Extract the primary-quarter facts from one XBRL instance."""
    root = ET.fromstring(xml_bytes)
    plain = _plain_contexts(root)
    out: dict[str, Any] = {}
    for el in root:
        name = _local(el.tag)
        ctx = el.get("contextRef")
        if ctx is None or ctx not in plain:
            continue
        if name in _NUM_TAGS:
            try:
                out[_NUM_TAGS[name]] = float(el.text)      # type: ignore[arg-type]
            except (TypeError, ValueError):
                pass
        elif name in _TEXT_TAGS and el.text:
            key = _TEXT_TAGS[name]
            val = el.text.strip()
            if key == "notes_text":
                val = re.sub(r"<[^>]+>", " ", html.unescape(val))
                val = re.sub(r"\s+", " ", val).strip()
            out[key] = val

    # EBITDA = PBT(before exceptional) + finance cost + depreciation - other income
    pbt_be = out.get("pbt_before_exceptional")
    if pbt_be is not None:
        out["ebitda_derived"] = (pbt_be
                                 + (out.get("finance_cost") or 0.0)
                                 + (out.get("depreciation") or 0.0)
                                 - (out.get("other_income") or 0.0))
    return out


def to_quarter_row(parsed: dict[str, Any]) -> dict[str, Any]:
    """Map a parsed filing to a `quarters` table row."""
    return {
        "symbol": parsed.get("symbol"),
        "qe_date": parsed.get("period_end"),
        "consolidated": parsed.get("consolidated") or "Standalone",
        "revenue": parsed.get("revenue"),
        "other_income": parsed.get("other_income"),
        "total_income": parsed.get("total_income"),
        "expenses": parsed.get("expenses"),
        "employee_cost": parsed.get("employee_cost"),
        "finance_cost": parsed.get("finance_cost"),
        "depreciation": parsed.get("depreciation"),
        "pbt": parsed.get("pbt"),
        "exceptional": parsed.get("exceptional"),
        "tax": parsed.get("tax"),
        "pat": parsed.get("pat"),
        "eps_basic": parsed.get("eps_basic"),
        "eps_diluted": parsed.get("eps_diluted"),
        "ebitda_derived": parsed.get("ebitda_derived"),
        "notes_text": (parsed.get("notes_text") or "")[:4000],
        "source": "nse",
    }
