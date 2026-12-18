from copy import deepcopy
from datetime import timedelta
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pool_support
import recorder
import windrop_summary
from tests.test_recorder import M, MID, P1, card, meeting_at


WATCH = {"min_rise_pct": 4, "max_pullback_pct": 1.5, "max_win_drop_pct": 1}
CONFIG = dict(cap=100, min_pairs=3, min_pct=75, lower=10, upper=20, pool_support_watch=WATCH)


def fixture():
    state = {"post": P1, "names": {"1": "測試馬"}, "win_points": {}, "points": {}, "qpl_points": {}}
    runners = ["1", "2", "3", "4", "5"]
    for (point, minutes), price in zip(pool_support.POINTS.items(), (20, 16, 16.1)):
        target = P1 - M(minutes)
        source = target - timedelta(seconds=10)
        fields = dict(target_at=target.isoformat(), observed_at=target.isoformat(),
                      source_odds_at=source.isoformat(), basis="open_board", runners_on_board=runners)
        state["win_points"][point] = dict(fields, odds=dict.fromkeys(runners, 8.0))
        pair_odds = {f"{a}-{b}": price if a == "1" else 20
                     for a in runners for b in runners if a < b}
        state["points"][point] = dict(fields, odds=pair_odds)
        state["qpl_points"][point] = deepcopy(state["points"][point])
    return state


class PoolSupport(unittest.TestCase):
    def test_confirmation_is_independent_by_pool_and_uses_only_pre_off_points(self):
        state = fixture()
        result = pool_support.compare(state, WATCH)
        self.assertEqual(list(result["signals"]), ["1"])
        self.assertEqual(set(result["signals"]["1"]), {"QIN", "QPL"})
        state["win_points"]["after_start"] = {"odds": {"1": 1}}
        self.assertEqual(pool_support.compare(state, WATCH), result)
        state["points"].clear()
        self.assertEqual(set(pool_support.compare(state, WATCH)["signals"]["1"]), {"QPL"})
        state["qpl_points"].clear()
        self.assertEqual(pool_support.compare(state, WATCH)["available"], {"QIN": False, "QPL": False})

    def test_rejects_a_quick_reversal_and_win_that_already_moved(self):
        state = fixture()
        for key in ("points", "qpl_points"):
            state[key]["t2"]["odds"] = state[key]["t5"]["odds"]
        self.assertFalse(pool_support.compare(state, WATCH)["signals"])
        state = fixture()
        state["win_points"]["t3"]["odds"]["1"] = 7.5
        self.assertFalse(pool_support.compare(state, WATCH)["signals"])

    def test_stale_mismatched_and_incomplete_snapshots_are_labeled(self):
        state = fixture()
        state["qpl_points"]["t2"]["source_odds_at"] = state["qpl_points"]["t3"]["source_odds_at"]
        state["points"]["t2"]["odds"].update({"1-2": 999, "1-3": 999})
        self.assertEqual(pool_support.compare(state, WATCH)["available"], {"QIN": False, "QPL": False})
        state = fixture()
        state["win_points"]["t3"]["odds"].pop("1")
        self.assertIsNone(pool_support.compare(state, WATCH))
        self.assertIsNone(pool_support.compare(dict(fixture(), post=P1 + M(1)), WATCH))

    def test_summary_renders_only_when_enabled(self):
        state = fixture()
        text = windrop_summary.build_summary("2026-11-11", "HV", {1: state}, CONFIG)
        self.assertIn(windrop_summary.POOL_WATCH_TITLE, text)
        self.assertIn("1 測試馬 | 8／+0.0%", text)
        self.assertIn("無已驗證訊號", text)
        self.assertIn("縮價", text)
        self.assertIn("觸發與持續性", text)
        self.assertNotIn(windrop_summary.POOL_WATCH_TITLE,
                         windrop_summary.build_summary("2026-11-11", "HV", {1: state}))

    def test_qpl_is_archived_and_rescheduling_invalidates_old_snapshots(self):
        rec = recorder.Recorder()
        races = card(1, {1: {"delay": 2, "post_shown": lambda at: P1 if at < P1 - M(2) else P1 + M(2)}})
        for t in (P1 - M(5), P1 - M(3), P1 - M(2), P1 - M(1), P1):
            meeting, pools = meeting_at(races, t)
            pools.append(dict(pools[0], oddsType="QPL", id=MID + "QPL1"))
            rec.observe(meeting, pools, t)
        state = rec.state[1]
        self.assertEqual(state["qpl_points"]["t2"]["target_at"], P1.isoformat())
        self.assertEqual(state["qpl_points"]["t3"]["target_at"], (P1 - M(1)).isoformat())
        self.assertTrue(state["qpl_superseded"])
        record = rec.record(1, "2026-11-11", "HV", MID)
        self.assertEqual(record["qpl_points"], state["qpl_points"])

    def test_publication_at_t2_does_not_wait_for_the_summary_throttle(self):
        state = fixture()
        at = P1 - M(2)
        writer = SimpleNamespace(state={1: state}, summary_at=at - timedelta(seconds=5),
                                 summary_text="### R1 · T-3")
        archive = SimpleNamespace(summary_config=CONFIG, put_text=Mock(return_value=True))
        with patch.object(recorder, "now", return_value=at):
            recorder.publish_summary(writer, archive, "2026-11-11", "HV")
        archive.put_text.assert_called_once()
        target, text, _ = archive.put_text.call_args.args
        self.assertEqual(target, "predictions/2026-11-11_HV/summary.md")
        self.assertIn(windrop_summary.POOL_WATCH_TITLE, text)

    def test_cutoff_archive_uses_receipt_time_and_keeps_existing_t2(self):
        rec = recorder.Recorder()
        races = card(1)
        cutoff = P1 - M(2)
        for t in (cutoff-timedelta(seconds=30), cutoff-timedelta(seconds=7), cutoff+timedelta(seconds=1)):
            meeting, pools = meeting_at(races,t)
            pools.append(dict(pools[0], oddsType="QPL", id=MID + "QPL1"))
            for p in pools:
                p["oddsLastUpdateTime"] = (t-timedelta(seconds=2)).isoformat()
            rec.observe(meeting,pools,t,pair_cutoff=True)
        state = rec.state[1]
        archive = state["pair_cutoff"]
        self.assertEqual(archive["observed_at"], (cutoff-timedelta(seconds=7)).isoformat())
        self.assertEqual(archive["cutoff_at"], cutoff.isoformat())
        self.assertIn("QPL", archive)
        self.assertGreater(state["points"]["t2"]["observed_at"], archive["observed_at"])
        self.assertEqual(rec.record(1,"2026-11-11","HV",MID)["pair_cutoff"], archive)

    def test_optional_pool_failure_keeps_regular_request(self):
        regular = [{"pmPools": [{"oddsType": "QIN"}]}]
        with patch.object(recorder, "odds_pools", side_effect=[OSError, regular]) as source:
            self.assertEqual(recorder.race_pools("2026-11-11", "HV", True), regular)
        self.assertEqual(source.call_args_list[0].args[2], ("QIN", "WIN", "QPL"))
        self.assertEqual(source.call_args_list[1].args, ("2026-11-11", "HV"))


if __name__ == "__main__":
    unittest.main()
