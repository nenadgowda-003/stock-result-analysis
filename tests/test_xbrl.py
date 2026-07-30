"""XBRL parser tests against the verified Siyaram Q1 FY27 filing."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ingest import xbrl  # noqa: E402

_FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "siyaram_q1fy27.xml")


class TestXbrlParse(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(_FIXTURE, "rb") as fh:
            cls.parsed = xbrl.parse_filing(fh.read())

    def test_identity(self):
        self.assertEqual(self.parsed["symbol"], "SIYSIL")
        self.assertEqual(self.parsed["period_start"], "2026-04-01")
        self.assertEqual(self.parsed["period_end"], "2026-06-30")
        self.assertEqual(self.parsed["consolidated"], "Consolidated")

    def test_exact_values(self):
        self.assertEqual(self.parsed["revenue"], 4456602000.0)
        self.assertEqual(self.parsed["pat"], 110110000.0)
        self.assertEqual(self.parsed["eps_diluted"], 2.43)
        self.assertEqual(self.parsed["pbt"], 143970000.0)

    def test_dimensioned_contexts_excluded(self):
        # OtherExpenses appears 4x (1 primary + 3 breakdown rows). The primary
        # context value is 2,040,007,000; breakdown rows must not overwrite it.
        self.assertEqual(self.parsed["expenses"], 4529481000.0)

    def test_ebitda_derived(self):
        # PBT_before_exceptional + finance + depreciation - other income
        expected = 143970000 + 73302000 + 180175000 - 216849000
        self.assertAlmostEqual(self.parsed["ebitda_derived"], expected)

    def test_notes_stripped(self):
        self.assertIn("Ind AS", self.parsed["notes_text"])
        self.assertNotIn("<br", self.parsed["notes_text"])

    def test_quarter_row(self):
        row = xbrl.to_quarter_row(self.parsed)
        self.assertEqual(row["symbol"], "SIYSIL")
        self.assertEqual(row["qe_date"], "2026-06-30")
        self.assertEqual(row["source"], "nse")


if __name__ == "__main__":
    unittest.main()
