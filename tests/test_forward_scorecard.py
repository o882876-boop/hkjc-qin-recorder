"""Forward scorecard: Tierce layouts, settlement, backfill precedence and the fixed period split."""
import csv
import gzip
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("forward_scorecard", ROOT / "research" / "windrop" / "forward_scorecard.py")
fs = importlib.util.module_from_spec(spec)
sys.modules["forward_scorecard"] = fs
spec.loader.exec_module(fs)

ORDER = ["1", "2", "3", "4", "5", "6"]


class Layouts(unittest.TestCase):
    def cfg(self, **plan):
        return {"tracking": [dict({"tag": "A", "pool": "TCE", "slot": 2, "legs": 4}, **plan)]}

    def test_single_candidate_twelve_tickets_with_banker_second(self):
        bets = fs.tce_layouts(self.cfg(), {"A": ["3"]}, ORDER)["A TCE slot 2 legs 4"]
        self.assertEqual(len(bets), 12)
        self.assertTrue(all(b[1] == "3" and "3" not in (b[0], b[2]) for b in bets))
        self.assertEqual({b[0] for b in bets}, {"1", "2", "4", "5"})

    def test_two_candidates_use_three_legs_each(self):
        bets = fs.tce_layouts(self.cfg(candidate_legs={"2": 3}), {"A": ["1", "2"]}, ORDER)["A TCE slot 2 legs 4"]
        self.assertEqual(len(bets), 12)
        self.assertEqual({b[1] for b in bets}, {"1", "2"})

    def test_fixed_second_and_third(self):
        cfg = {"tracking": [{"tag": "A", "pool": "TCE", "slot": 2, "legs": 2, "extra_slots": {"3": "B"}}]}
        bets = list(fs.tce_layouts(cfg, {"A": ["1"], "B": ["2"]}, ORDER).values())[0]
        self.assertEqual(bets, [("3", "1", "2"), ("4", "1", "2")])


class Settlement(unittest.TestCase):
    def test_tierce_official_wins_over_finish_order(self):
        bets = [("2", "1", "3")]
        self.assertEqual(fs.settle_tce({"TIERCE": [("2,1,3", 500.0)]}, {"1": 2, "2": 1, "3": 3}, bets), (500.0, True, "official"))
        self.assertEqual(fs.settle_tce({"TIERCE": [("9,1,3", 500.0)]}, {"2": 1, "1": 2, "3": 3}, bets), (0.0, False, "official"))

    def test_tierce_hit_without_dividend_is_marked_missing(self):
        pay, hit, src = fs.settle_tce({}, {"2": 1, "1": 2, "3": 3, "4": 4}, [("2", "1", "3")])
        self.assertEqual((pay, hit, src), (None, True, "missing"))

    def test_scratched_runner_never_counts_as_a_finisher(self):
        # load_result keeps positions >= 1 only; settlement of a miss needs no dividend
        self.assertEqual(fs.settle_tce({}, {"2": 1, "1": 2, "3": 3}, [("5", "1", "3")]), (0.0, False, "exact"))

    def test_simple_pools(self):
        fin = {"4": 1, "2": 2, "7": 3, "1": 4, "3": 5, "5": 6, "6": 7}
        self.assertEqual(fs.settle_simple({"WIN": [("4", 55.0)]}, {}, fin, {}, "W", ("4",)), (55.0, "official"))
        self.assertEqual(fs.settle_simple({}, {"4": {"win": 5.5}}, fin, {}, "W", ("4",)), (55.0, "approx"))
        self.assertEqual(fs.settle_simple({}, {}, fin, {}, "W", ("2",)), (0.0, "exact"))
        self.assertEqual(fs.settle_simple({"PLACE": [("7", 31.0)]}, {}, fin, {}, "P", ("7",)), (31.0, "official"))
        self.assertEqual(fs.settle_simple({}, {}, fin, {}, "P", ("1",)), (0.0, "exact"))
        self.assertEqual(fs.settle_simple({"QUINELLA": [("2,4", 80.0)]}, {}, fin, {}, "Q", ("2", "4")), (80.0, "official"))


class Data(unittest.TestCase):
    def test_backfill_fills_gaps_but_never_overrides_the_official_row(self):
        fields = ["date", "venue", "race_no", "pool", "combination", "dividend_hkd", "result_identity_verified"]
        with tempfile.TemporaryDirectory() as tmp:
            racing = Path(tmp) / "racing-data"
            racing.mkdir()
            with gzip.open(racing / "official_dividends.csv.gz", "wt", encoding="utf-8-sig", newline="") as fh:
                w = csv.DictWriter(fh, fields)
                w.writeheader()
                w.writerow(dict(date="2026-11-22", venue="ST", race_no=1, pool="TIERCE", combination="1,2,3", dividend_hkd=100, result_identity_verified=1))
            with open(racing / "official_dividends_backfill_x.csv", "w", encoding="utf-8", newline="") as fh:
                w = csv.DictWriter(fh, fields)
                w.writeheader()
                w.writerow(dict(date="2026-11-22", venue="ST", race_no=1, pool="TIERCE", combination="1,2,3", dividend_hkd=999, result_identity_verified=1))
                w.writerow(dict(date="2026-11-22", venue="ST", race_no=5, pool="TIERCE", combination="9,1,2", dividend_hkd=1057, result_identity_verified=1))
                w.writerow(dict(date="2026-11-22", venue="ST", race_no=6, pool="TIERCE", combination="4,7,9", dividend_hkd=7634, result_identity_verified=0))
            d = fs.load_dividends(tmp)
        self.assertEqual(d[("2026-11-22", 1)]["TIERCE"], [("1,2,3", 100.0)])
        self.assertEqual(d[("2026-11-22", 5)]["TIERCE"], [("9,1,2", 1057.0)])
        self.assertNotIn(("2026-11-22", 6), d)


class Periods(unittest.TestCase):
    def test_split_is_fixed(self):
        self.assertEqual(fs.period_of("2026-12-09", "2026-12-16"), "DEV")
        self.assertEqual(fs.period_of("2026-12-13", "2026-12-16"), "MID")
        self.assertEqual(fs.period_of("2026-12-16", "2026-12-16"), "FORWARD")

    def test_binomial_tail(self):
        self.assertAlmostEqual(fs.binom_sf(0, 10, 0.5), 1.0)
        self.assertAlmostEqual(fs.binom_sf(10, 10, 0.5), 0.5 ** 10)


if __name__ == "__main__":
    unittest.main()
