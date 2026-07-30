"""Scoring maths + call construction on synthetic fixtures. No network."""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config                       # noqa: E402
from engine.score import score_result   # noqa: E402
from engine.calls import build_call     # noqa: E402


def q(revenue, pat, ebitda=None, eps=None, **kw):
    return {"revenue": revenue, "pat": pat,
            "ebitda_derived": ebitda if ebitda is not None else pat * 1.5,
            "eps_diluted": eps, "consolidated": "Consolidated",
            "exceptional": 0, "pbt": pat * 1.3, **kw}


BEAT_CONS = {"eps_forecast": 10.0, "rev_forecast": 1000.0}


class TestScore(unittest.TestCase):
    def test_strong_beat_positive(self):
        cur = q(1300, 130, eps=12.0)
        res = score_result(cur, q(1100, 100), q(1050, 95), q(1000, 90), BEAT_CONS)
        self.assertGreater(res.score, 30)
        self.assertIn("eps_surprise", res.components)

    def test_big_miss_negative(self):
        cur = q(800, 50, eps=6.0)
        res = score_result(cur, q(1100, 100), q(1050, 95), q(1000, 90), BEAT_CONS)
        self.assertLess(res.score, -30)

    def test_inline_near_neutral(self):
        cur = q(1010, 101, eps=10.0)
        res = score_result(cur, q(1000, 100), q(995, 99), q(1000, 100), BEAT_CONS)
        self.assertLess(abs(res.score), config.NEUTRAL_BAND)

    def test_missing_consensus_renormalises(self):
        cur = q(1300, 130, eps=12.0)
        res = score_result(cur, q(1100, 100), q(1050, 95), q(1000, 90), None)
        self.assertNotIn("eps_surprise", res.components)
        self.assertGreater(res.score, 30)   # fundamentals still carry it

    def test_exceptional_damp(self):
        cur = q(1300, 130, eps=12.0)
        cur["exceptional"] = cur["pbt"] * 0.5
        damped = score_result(cur, q(1100, 100), q(1050, 95), q(1000, 90), None)
        self.assertTrue(any("exceptional" in m for m in damped.modifiers))

    def test_standalone_damp(self):
        cur = q(1300, 130, eps=12.0)
        cur["consolidated"] = "Standalone"
        res = score_result(cur, q(1100, 100), None, None, None)
        self.assertTrue(any("standalone" in m for m in res.modifiers))


class TestCalls(unittest.TestCase):
    CTX = {"price": 500.0, "atr": 10.0, "prev_close": 495.0, "smc": {}}

    def _score(self, val):
        cur = q(1300, 130, eps=12.0)
        res = score_result(cur, q(1100, 100), q(1050, 95), q(1000, 90), BEAT_CONS)
        res.score = val
        return res

    def test_overnight_long(self):
        filed = dt.datetime(2026, 7, 30, 20, 0)
        c = build_call("TEST", "2026-06-30", self._score(60), self.CTX,
                       None, lot_size=500, filed_at=filed)
        self.assertEqual(c.call_type, "OVERNIGHT")
        self.assertEqual(c.direction, "LONG")
        self.assertLess(c.stop, 500.0)
        self.assertGreater(c.target, 500.0)
        self.assertGreater(c.lots, 0)

    def test_intraday_contradiction_no_trade(self):
        filed = dt.datetime(2026, 7, 30, 11, 0)
        reaction = {"direction": -1, "change_pct": -3.0, "volume_confirmed": True}
        c = build_call("TEST", "2026-06-30", self._score(60), self.CTX,
                       reaction, lot_size=500, filed_at=filed)
        self.assertEqual(c.call_type, "INTRADAY")
        self.assertEqual(c.direction, "NO-TRADE")

    def test_neutral_band_no_trade(self):
        c = build_call("TEST", "2026-06-30", self._score(5), self.CTX,
                       None, lot_size=500,
                       filed_at=dt.datetime(2026, 7, 30, 20, 0))
        self.assertEqual(c.direction, "NO-TRADE")

    def test_short_call_levels(self):
        c = build_call("TEST", "2026-06-30", self._score(-70), self.CTX,
                       None, lot_size=500,
                       filed_at=dt.datetime(2026, 7, 30, 20, 0))
        self.assertEqual(c.direction, "SHORT")
        self.assertGreater(c.stop, 500.0)
        self.assertLess(c.target, 500.0)

    def test_risk_sizing(self):
        c = build_call("TEST", "2026-06-30", self._score(60), self.CTX,
                       None, lot_size=500,
                       filed_at=dt.datetime(2026, 7, 30, 20, 0))
        # risk = |price-stop| * lot * lots must not exceed the budget
        risk = abs(500.0 - c.stop) * 500 * c.lots
        self.assertLessEqual(risk,
                             config.CAPITAL * config.RISK_PER_TRADE_PCT / 100.0)


if __name__ == "__main__":
    unittest.main()
