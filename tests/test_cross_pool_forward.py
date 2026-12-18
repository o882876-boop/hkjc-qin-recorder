import itertools
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch
from urllib.error import HTTPError

import cross_pool_forward as forward
from recorder import Archive, store_forward
from windrop_summary import build_summary


class CrossPoolForwardTest(unittest.TestCase):
    def setUp(self):
        self.post = datetime(2026, 12, 20, 13, tzinfo=timezone(timedelta(hours=8)))
        self.runners = [str(h) for h in range(1, 9)]
        self.win = {h: 12 for h in self.runners}
        self.pairs = {f"{a}-{b}": 50 for a, b in itertools.combinations(self.runners, 2)}

    def board(self, odds, received, offset=5):
        return {"observed_at": received.isoformat(), "source_odds_at": (received-timedelta(seconds=offset)).isoformat(),
                "runners_on_board": self.runners, "odds": odds}

    def state(self):
        t5 = self.post - timedelta(minutes=5)
        wb, qb = [dict(self.board(o, t5), target_at=t5.isoformat(), basis="open_board") for o in (self.win, self.pairs)]
        return {"post": self.post, "research_field": self.runners, "names": {"1": "測試馬"}, "research_open": True,
                "win_points": {"t5": wb}, "points": {"t5": qb}, "qpl_points": {"t5": qb}, "forward_candidates": {}}

    def add(self, s, stage, strength, qpl_strength=None):
        target = self.post - timedelta(minutes=forward.STAGES[stage])
        received = target - timedelta(seconds=4)
        w = self.board(self.win, received)
        q = self.board({p: strength if p.startswith('1-') else o for p, o in self.pairs.items()}, received)
        p = self.board({p: qpl_strength if p.startswith('1-') else o for p, o in self.pairs.items()}, received) if qpl_strength else None
        s['forward_candidates'][stage] = forward.candidate(w, q, p, received, target)
        return target

    def test_cutoff_excludes_even_microsecond_late_and_stale(self):
        target = self.post - timedelta(minutes=2)
        late = target + timedelta(microseconds=1)
        self.assertIsNone(forward.candidate(self.board(self.win, late), self.board(self.pairs, late), None, late, target))
        self.assertIsNone(forward.candidate(self.board(self.win, target), self.board(self.pairs, target, 61), None, target, target))
        separate_late = self.board(self.pairs, late)
        result = forward.candidate(self.board(self.win, target), self.board(self.pairs, target), separate_late, target, target)
        self.assertNotIn('QPL', result)

    def test_a_b_qpl_direction_and_all_rows(self):
        s = self.state()
        t3 = self.add(s, 'A', 44, 55)
        t2 = self.add(s, 'B', 42, 38)
        a = forward.build('A', s, t3)
        b = forward.build('B', s, t2)
        self.assertEqual(len(a['rows']), 8)
        self.assertIn('negative', {row['status'] for row in a['rows']})
        self.assertIn('qin_qpl_opposite', a['rows'][0]['types'])
        self.assertIn('qin_broad_persistent', b['rows'][0]['types'])
        self.assertIn('qin_leads_qpl', b['rows'][0]['types'])
        self.assertEqual(set(a['timing']), {'A', 'T−5'})
        self.assertEqual(a['rows'][0]['qin']['windows'][0]['fall_count'], 7)

    def test_no_qpl_or_late_run(self):
        s = self.state()
        t3 = self.add(s, 'A', 44)
        self.assertIn('QPL', forward.build('A', s, t3)['issues'])
        late = forward.build('A', s, t3 + timedelta(seconds=26))
        self.assertEqual(late['status'], 'PASS')
        self.assertEqual({r['status'] for r in late['rows']}, {'unavailable'})

    def test_finish_uses_only_draft_ready_before_cutoff(self):
        s = self.state()
        cutoff = self.add(s, 'A', 44)
        before = cutoff - timedelta(seconds=2)
        draft = forward.build('A', s, before, precompute=True)
        self.assertIn('qin_leads_win', draft['rows'][0]['types'])
        draft['signal_ready_at'] = before.isoformat()
        s['forward_drafts'] = {'A': draft}
        a = forward.finish('A', s, cutoff + timedelta(seconds=2))
        self.assertEqual(a['signal_ready_at'], before.isoformat())
        draft['signal_ready_at'] = (cutoff + timedelta(microseconds=1)).isoformat()
        after = forward.finish('A', s, cutoff + timedelta(seconds=2))
        self.assertEqual(after['status'], 'PASS')
        self.assertEqual({r['status'] for r in after['rows']}, {'unavailable'})

    def test_pass_archive_created_once_and_existing_record_read_back(self):
        archive = object.__new__(Archive)
        archive.ok_once = False
        archive._call = Mock(side_effect=[HTTPError('', 422, '', None, None), {'sha': 'existing'}])
        archive.read = Mock(return_value={'status': 'PASS'})
        with patch('recorder.log'):
            record = store_forward(archive, 'pass.json', {'race': 1, 'stage': 'B'})
        self.assertEqual(record['status'], 'PASS')
        body = archive._call.call_args_list[0].args[2]
        self.assertNotIn('sha', body)
        self.assertEqual(archive._call.call_args_list[1].args[0], 'GET')

    def test_summary_reports_missing_and_immutable_link(self):
        s = self.state()
        t3 = self.add(s, 'A', 44)
        s['forward_research'] = {'A': forward.build('A', s, t3)}
        config = dict(cap=100, min_pairs=3, min_pct=75, lower=10, upper=20, forward_research_start='2026-12-20')
        text = build_summary('2026-12-20', 'ST', {1: s}, config)
        self.assertIn('研究用途，尚未通過正式採用驗證', text)
        self.assertIn('缺可比盤', text)
        self.assertIn('待出／旗標未齊', text)
        self.assertIn('cross-pool-2026-12-20-v1/race-01-A.json', text)
        self.assertIn('1 測試馬', text)


if __name__ == '__main__':
    unittest.main()
