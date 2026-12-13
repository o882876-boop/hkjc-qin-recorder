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

    def test_optional_routes(self):
        opts = dict(self.cfg, unit=5, partners=1, rise_limit=1,
                    alerts=[dict(tag=t, conditions=[c], pools=["Q"]) for t,c in (("X","qin"),("Y","double"))])
        cfg = view.settings(opts)
        rows = [{"horse": h, "qin_rise_from_t5_pct": 0} for h in self.win]
        self.s["windrop_t2"] = {"horses": rows, "flagged": ["3"]}
        self.s["windrop_dbl_t2"]["horses"] = rows
        self.assertEqual(view.tickets(self.win,self.s["windrop_t2"],self.s["windrop_dbl_t2"],set(),cfg),
                         {("Q","1","3"):["X","Y"]})
        def preview():
            return "\n".join(view.focus(2,self.s,cfg))
        self.assertIn("1 注共 $5",preview())
        self.s["close"] = True
        self.assertNotIn("試行投注提示",preview())
        del self.s["close"]
        self.s["superseded"] = [{"point":"t2"}]
        self.assertNotIn("試行投注提示",preview())
        del self.s["superseded"]
        del rows[0]["qin_rise_from_t5_pct"]
        self.assertNotIn("試行投注提示",preview())
        self.assertNotIn("alerts", view.settings(dict(opts, partners=-1)))

    def test_tracking_uses_configured_positions_and_outgoing_board(self):
        plans = [dict(pool="TCE", tag="X", slot=3, legs=3),
                 dict(pool="QTT", tag="X", slot=1, legs=3),
                 dict(pool="DBL", tag="X", legs=1)]
        opts = dict(self.cfg, unit=5, partners=1, rise_limit=1, tracking=plans,
                    alerts=[dict(tag="X", conditions=["qin"], pools=["P"])])
        cfg = view.settings(view.settings(opts))
        rows = [{"horse": h, "qin_rise_from_t5_pct": 0} for h in self.win]
        self.s["windrop_t2"] = {"horses": rows, "flagged": ["3"]}
        self.s["windrop_dbl_t2"]["horses"] = rows
        odds = {f"{h}-{i}": 50 for h in self.win for i in (1, 2)}
        odds.update({"3-2": 25, "1-1": 2})
        board = dict(odds=odds, sell_status="START_SELL", field_check="matches_declared_runners",
                     leg1_runners=list(range(1, 5)), leg2_runners=[1, 2])
        self.s["dbl"] = {"points": {"t2": board}}
        def render():
            return "\n".join(view.focus(2, self.s, cfg, {"names": {"2": "馬乙"}}))
        self.assertIn("固定第 3 名 **3**", render())
        self.assertIn("固定第 1 名 **3**", render())
        self.assertEqual(render().count("6 注 / $30"), 2)
        self.assertIn("R2 3 → R3 2 馬乙", render())
        self.assertIn("1 注共 $5", render())
        self.assertIn("無下一場", "\n".join(view.focus(2, self.s, cfg)))
        del odds["1-2"]
        self.assertNotIn("→", render())
        self.assertIn("三重彩", render())
        self.s["close"] = True
        self.assertNotIn("前瞻跟蹤", render())
        plans[0]["slot"] = 0
        self.assertNotIn("tracking", view.settings(opts))

    def test_tracking_varies_leg_count_with_available_candidates(self):
        opts = dict(self.cfg, unit=5, partners=1, rise_limit=1,
                    alerts=[dict(tag="X", conditions=["qin"], pools=["P"])],
                    tracking=[dict(pool="TCE", tag="X", slot=1, legs=3,
                                   candidate_legs={"2": 2})])
        rows = [{"horse": h, "qin_rise_from_t5_pct": 0} for h in self.win]
        self.s["windrop_t2"] = {"horses": rows, "flagged": ["2", "3", "1"]}
        self.s["windrop_dbl_t2"]["horses"] = rows
        cfg = view.settings(view.settings(opts))
        output = "\n".join(view.focus(2, self.s, cfg))
        self.assertIn("固定第 1 名 **3**　其餘位互換 1、4 ／ **1**　其餘位互換 3、4", output)
        self.assertIn("4 注 / $20", output)
        self.assertIn("**位置**　3 (X)　共 1 注", output)
        self.s["windrop_t2"]["flagged"] = ["3"]
        output = "\n".join(view.focus(2, self.s, cfg))
        self.assertIn("固定第 1 名 **3**　其餘位互換 1、4、2　6 注 / $30", output)
        opts["tracking"][0]["candidate_legs"] = {"2": 1}
        self.assertNotIn("tracking", view.settings(opts))

    def test_ordered_tracking_can_lock_multiple_distinct_slots(self):
        opts = dict(self.cfg, unit=5, partners=1, rise_limit=1,
                    alerts=[dict(tag=t, conditions=[c], pools=["P"])
                            for t, c in (("X", "qin"), ("Y", "double"))],
                    tracking=[dict(pool="TCE", tag="X", slot=1, legs=3),
                              dict(pool="TCE", tag="X", slot=1, legs=2, extra_slots={"3": "Y"})])
        rows = [{"horse": h, "qin_rise_from_t5_pct": 0} for h in self.win]
        self.s["windrop_t2"] = {"horses": rows, "flagged": ["3"]}
        self.s["windrop_dbl_t2"]["horses"] = rows
        cfg = view.settings(view.settings(opts))
        output = "\n".join(view.focus(2, self.s, cfg))
        self.assertIn("固定第 1 名 **3** (X)　固定第 3 名 **1** (Y)　第 2 名 4、2　2 注 / $10", output)
        self.assertIn("6 注 / $30", output)
        self.s["windrop_dbl_t2"]["flagged"] = ["3"]
        self.assertNotIn("2 注 / $10", "\n".join(view.focus(2, self.s, cfg)))
        opts["tracking"][1]["extra_slots"] = {"1": "Y"}
        self.assertNotIn("tracking", view.settings(opts))
