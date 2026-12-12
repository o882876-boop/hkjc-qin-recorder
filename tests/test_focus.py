import unittest

import windrop_summary as view


class QuickView(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(cap=40, min_pairs=2, min_pct=50, lower=6, upper=12)
        self.win = {"1": 6, "2": 12, "3": 4, "4": 8}
        self.pairs = {"1-2": 35, "1-3": 12, "1-4": 41, "2-3": 40, "2-4": 40, "3-4": 9}
        self.s = {"win_points": {"t2": {"odds": self.win}}, "points": {"t2": {"odds": self.pairs}},
                  "windrop_dbl_t2": {"horses": [{}], "flagged": ["1"]}}

    def card(self):
        return "\n".join(view.focus(2, self.s, self.cfg))

    def test_boundaries(self):
        counts = view.support(self.win, self.pairs, self.cfg)
        self.assertEqual(counts["1"], [1, 2])
        self.assertEqual(counts["2"], [2, 3])
        self.assertIn("**頭馬觀察**　1、4", self.card().splitlines())
        self.assertIn("**落飛雙訊號**　1", self.card())

    def test_earlier_preview_and_later_price(self):
        self.s["win_points"]["t1"] = {"odds": dict.fromkeys(self.win, 9)}
        self.assertIn("**落飛雙訊號**　1", self.card())
        self.s["win_points"]["t3"] = self.s["win_points"].pop("t2")
        self.s["points"]["t3"] = self.s["points"].pop("t2")
        self.s["windrop_dbl_t5"] = self.s.pop("windrop_dbl_t2")
        self.assertIn("孖寶 T-5", self.card())
        self.assertNotIn("雙訊號", self.card())

    def test_changed_field_and_incomplete_pairs(self):
        del self.pairs["1-2"]
        self.assertNotIn("雙訊號", self.card())
        self.s["win_points"]["t1"] = {"odds": {"2": 8}}
        self.assertIn("暫停", self.card())

    def test_no_filters(self):
        self.assertIsNone(view.settings(dict(self.cfg, min_pairs=0)))
        self.assertIsNone(view.settings(None))
        self.assertNotIn("雙訊號", "\n".join(view.focus(2, self.s, None)))
