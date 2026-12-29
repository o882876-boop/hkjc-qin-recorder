"""Colour table: ordering by the predicted 落飛 chance, rise highlight, Double columns, and safe publishing."""
import os
import sys
import unittest
from datetime import datetime
from xml.dom.minidom import parseString

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import odds_board  # noqa: E402
import recorder as rec  # noqa: E402

QIN_EARLY = {"1-2": 4.0, "1-3": 8.0, "2-3": 8.0}
QIN_LATE = {"1-2": 4.0, "1-3": 8.0, "2-3": 4.0}       # money moves onto horse 3


def board(odds):
    return {"odds": odds, "observed_at": "2026-12-29T20:00:00+08:00"}


def race():
    return {"post": datetime(2026, 12, 29, 20, 10, tzinfo=rec.HK),
            "points": {"t10": board(QIN_EARLY), "t2": board(QIN_LATE)},
            "win_points": {"t10": board({"1": 2.0, "2": 4.0, "3": 8.0}), "t2": board({"1": 2.0, "2": 4.0, "3": 6.0})},
            "windrop_t2": {"horses": [{"horse": "1", "shorten_prob_10pct": 0.1},
                                      {"horse": "3", "shorten_prob_10pct": 0.8, "flagged": True},
                                      {"horse": "2", "shorten_prob_10pct": 0.3}]}}


def previous():
    dbl = {f"{a}-{b}": 10.0 for a in (1, 2) for b in (1, 2, 3)}
    return {"win_points": {"after_start": board({"1": 2.0, "2": 4.0})},
            "dbl": {"points": {"t10": board(dbl), "t2": board(dbl)}}}


class Table(unittest.TestCase):
    def test_order_follows_predicted_chance_and_rise_is_from_t10(self):
        data = odds_board.table(2, "t2", race(), previous())
        self.assertEqual([r["horse"] for r in data["rows"]], ["3", "2", "1"])
        third = data["rows"][0]
        self.assertAlmostEqual(third["drop"], 0.25)
        self.assertTrue(odds_board.rose(third["qin_share"], third["qin_was"]))
        self.assertEqual((data["win_from"], data["qin_from"], data["dbl_from"]), ("t10", "t10", "t10"))

    def test_double_prices_share_the_win_overround(self):
        rows = odds_board.table(2, "t2", race(), previous())["rows"]
        self.assertAlmostEqual(sum(1 / r["dbl"] for r in rows), sum(1 / r["win"] for r in rows))

    def test_first_race_has_no_double_and_missing_boards_give_nothing(self):
        data = odds_board.table(1, "t2", race(), None)
        self.assertTrue(all(r["dbl"] is None for r in data["rows"]))
        self.assertIsNone(odds_board.render(1, "t5", race(), None, {}))

    def test_svg_is_well_formed_and_escapes_names(self):
        svg = odds_board.render(2, "t2", race(), previous(), {"3": "A<&>"})
        parseString(svg)
        self.assertIn("A&lt;&amp;&gt;", svg)


class Publishing(unittest.TestCase):
    MEETING = {"races": [{"no": 1, "runners": [{"no": "1", "name_ch": "甲"}]}]}

    class Archive:
        def __init__(self, ok):
            self.ok, self.files = ok, []

        def put_text(self, path, text, message):
            self.files.append(path)
            return self.ok

    def run_once(self, ok):
        recorder = rec.Recorder({1: race()})
        archive = self.Archive(ok)
        for _ in range(2):                        # queue, then collect the result
            rec.publish_boards(recorder, archive, "2026-12-29", "HV", self.MEETING)
            for task in recorder.board_jobs.values():
                task.result()
        rec.flush_boards(recorder)
        return recorder, archive

    def test_each_point_written_once_with_latest(self):
        recorder, archive = self.run_once(True)
        self.assertEqual(archive.files, ["boards/2026-12-29_HV/race-01-t10.svg", "boards/latest.svg",
                                         "boards/2026-12-29_HV/race-01-t2.svg", "boards/latest.svg"])
        self.assertTrue(recorder.state[1]["board_t2_published"])

    def test_failed_upload_is_retried_and_never_raises(self):
        recorder, archive = self.run_once(False)
        self.assertNotIn("board_t2_published", recorder.state[1])
        rec.publish_boards(recorder, None, "2026-12-29", "HV", {})


if __name__ == "__main__":
    unittest.main()
