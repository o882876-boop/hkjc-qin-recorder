import sys, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import recorder

HK = timezone(timedelta(hours=8))
MTG = "MTG_20261216_0001"


def pool(kind, n, status, nodes=()):
    return {"id": f"{MTG}{kind}{n}", "oddsType": kind, "status": status, "sellStatus": "STOP_SELL",
            "leg": {"races": [n]}, "lastUpdateTime": "t", "oddsLastUpdateTime": "t", "oddsNodes": list(nodes)}


class ConfigFingerprint(unittest.TestCase):
    def test_stable_and_order_independent(self):
        a = recorder.config_fingerprint({"cap": 1, "lower": 10})
        b = recorder.config_fingerprint({"lower": 10, "cap": 1})
        self.assertEqual(a["sha256"], b["sha256"])
        self.assertNotEqual(a["sha256"], recorder.config_fingerprint({"cap": 2, "lower": 10})["sha256"])
        self.assertEqual(len(a["sha256"]), 64)

    def test_rules_never_stored(self):
        self.assertNotIn("lower", recorder.config_fingerprint({"lower": 10}))

    def test_non_dict_is_none(self):
        self.assertIsNone(recorder.config_fingerprint(None))
        self.assertIsNone(recorder.config_fingerprint([1]))


class ResultRecord(unittest.TestCase):
    cap = datetime(2026, 12, 16, 19, 0, tzinfo=HK)

    def test_complete_when_all_settled(self):
        pools = [pool("WIN", 3, "PAYOUT", [{"combString": "5", "oddsValue": "35.5"}]), pool("QIN", 3, "PAYOUT"),
                 pool("TCE", 3, "PAYOUT"), pool("PLA", 3, "REFUND")]
        rec, ok = recorder.result_record("2026-12-16", "HV", MTG, 3, pools, self.cap)
        self.assertTrue(ok)
        self.assertEqual(sorted(rec["pools"]), ["PLA", "QIN", "TCE", "WIN"])
        self.assertEqual(rec["pools"]["WIN"]["nodes"][0]["oddsValue"], "35.5")

    def test_incomplete_when_a_pool_still_open(self):
        rec, ok = recorder.result_record("2026-12-16", "HV", MTG, 3,
                                         [pool("WIN", 3, "PAYOUT"), pool("QIN", 3, "START_SELL")], self.cap)
        self.assertFalse(ok)

    def test_needs_win_and_qin(self):
        _, ok = recorder.result_record("2026-12-16", "HV", MTG, 3, [pool("TCE", 3, "PAYOUT")], self.cap)
        self.assertFalse(ok)

    def test_ignores_other_races_and_foreign_ids(self):
        other = pool("WIN", 4, "PAYOUT")
        foreign = dict(pool("QIN", 3, "PAYOUT"), id="MTG_20261216_0002QIN3")
        rec, ok = recorder.result_record("2026-12-16", "HV", MTG, 3, [other, foreign], self.cap)
        self.assertEqual(rec["pools"], {})
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
