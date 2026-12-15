"""Forward scorecard for the private T-2 alert rules (A / B / C) and the tracked Tierce layouts.

    python3 research/windrop/forward_scorecard.py --data odds-data [--freeze-from 2026-12-16] [--out scorecard.md]

Rebuilds, for every race record in `<data>/qin-history`, the bets the private rules in `<data>/config/summary.json` would have
produced at T-2 (the same `windrop_summary.tickets` / `support` code the live summary uses, so nothing can drift), settles them
against official dividends and prints one markdown scorecard. Nothing is fitted here and no rule is changed by this script.

Periods (fixed in this file, so the verdict cannot be moved after looking at results):
  DEV      races up to DEV_END     the days the rules were tuned on: do not quote as evidence
  MID      races up to --freeze-from   days in between: rule freeze not confirmed, shown but not judged
  FORWARD  races on/after --freeze-from   the only part the verdict uses

Settlement: official dividends from `racing-data/official_dividends.csv.gz` plus any `racing-data/official_dividends_backfill*.csv`
(the official table is missing races whose result page was captured mid-meeting). A bet whose official dividend is still missing is
settled from the final board and counted as `approx`; a Tierce hit with no dividend at all is reported separately and left out of the
return, so the ROI is then a lower bound. Order of finish for a miss comes from `post-race/` (scratched runners, position 0, excluded).
Only the Python standard library is needed.
"""
import argparse
import csv
import gzip
import itertools
import json
import math
import random
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import windrop_summary as ws  # noqa: E402

DEV_END = "2026-12-09"            # last day the rules were tuned on
FREEZE_FROM = "2026-12-16"        # first day counted as forward (override with --freeze-from)
MIN_FORWARD_RACES = 60            # races with an A pick before any verdict is given
TCE_BASELINE_HIT = 0.07           # long-run hit rate of this Tierce structure: 7.5% / 7.4% / 7.0% for banker = 1st/2nd/3rd favourite (2,491 races, 2023-09..2026-07)
UNIT = 10
BOOTSTRAP = 5000


# ---------------------------------------------------------------- loading
def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_records(data, since):
    """One race record per (day, race): the attempt with the most WIN boards (later attempt wins ties)."""
    best = {}
    for day in sorted((Path(data) / "qin-history").glob("*_*")):
        if day.name[:10] < since:
            continue
        for f in sorted(day.glob("race-*.json")):
            m = re.match(r"race-(\d+)-", f.name)
            if not m:
                continue
            rec = read_json(f)
            key = (rec["date"], int(m.group(1)))
            if key not in best or len(rec.get("win_points") or {}) >= len(best[key].get("win_points") or {}):
                best[key] = rec
    return [best[k] for k in sorted(best)]


def load_result(data, rec):
    """({horse: finishing position >= 1}, {horse: {final_win, final_place}}) from the post-race page, or ({}, {})."""
    f = Path(data) / "post-race" / f"{rec['date']}_{rec['venue']}" / f"race-{int(rec['race']):02d}.json"
    if not f.exists():
        return {}, {}
    fin, boards = {}, {}
    for h in read_json(f).get("horses", []):
        no = str(h.get("horse_no"))
        pos = h.get("final_position")
        if isinstance(pos, (int, float)) and pos >= 1:
            fin[no] = int(pos)
        boards[no] = {"win": h.get("final_win"), "place": h.get("final_place")}
    return fin, boards


def load_dividends(data):
    """{(date, race_no): {pool: [(combination, dividend per $10)]}} from the official table plus backfill files."""
    out = defaultdict(lambda: defaultdict(list))
    root = Path(data) / "racing-data"
    sources = []
    main = root / "official_dividends.csv.gz"
    if main.exists():
        sources.append(("gz", main))
    sources += [("csv", p) for p in sorted(root.glob("official_dividends_backfill*.csv"))]
    seen = set()
    for kind, path in sources:
        opener = (lambda p: gzip.open(p, "rt", encoding="utf-8-sig", newline="")) if kind == "gz" else (lambda p: open(p, encoding="utf-8-sig", newline=""))
        with opener(path) as fh:
            for row in csv.DictReader(fh):
                try:
                    value = float(row["dividend_hkd"])
                    verified = str(row.get("result_identity_verified", "1")) in ("1", "1.0", "True", "true")
                except (TypeError, ValueError):
                    continue
                if not verified:
                    continue
                key = (row["date"], int(row["race_no"]), row["pool"], row["combination"])
                if key in seen:     # the first source wins: the backfill never overrides an existing official row
                    continue
                seen.add(key)
                out[(row["date"], int(row["race_no"]))][row["pool"]].append((row["combination"], value))
    return out


# ---------------------------------------------------------------- bets
def tce_layouts(cfg, bankers, order):
    """{label: [(first, second, third), ...]} for the configured Tierce tracking plans (same rules as windrop_summary.tracking_lines)."""
    out = {}
    for plan in cfg.get("tracking", []):
        if plan.get("pool") != "TCE":
            continue
        eligible = bankers.get(plan["tag"])
        if not eligible:
            continue
        slot, count, extra = plan["slot"], plan["legs"], plan.get("extra_slots", {})
        label = f"{plan['tag']} TCE slot {slot} legs {count}" + (f" + {','.join(f'{t}@{p}' for p, t in sorted(extra.items()))}" if extra else "")
        bets = []
        if extra:
            if any(not bankers.get(t) for t in extra.values()):
                continue
            fixed = {slot: eligible[0], **{int(p): bankers[t][0] for p, t in extra.items()}}
            if len(set(fixed.values())) != len(fixed):
                continue
            legs = [i for i in order if i not in set(fixed.values())][:count]
            if len(legs) != count:
                continue
            free = [p for p in (1, 2, 3) if p not in fixed]
            for perm in itertools.permutations(legs, len(free)):
                combo = dict(fixed)
                combo.update(dict(zip(free, perm)))
                bets.append(tuple(combo[p] for p in (1, 2, 3)))
        else:
            layouts = {1: count, **{int(n): legs for n, legs in plan.get("candidate_legs", {}).items()}}
            n_cand = max(n for n in layouts if n <= len(eligible))
            count = layouts[n_cand]
            if len(order) <= count:
                continue
            for cand in eligible[:n_cand]:
                legs = [i for i in order if i != cand][:count]
                free = [p for p in (1, 2, 3) if p != slot]
                for perm in itertools.permutations(legs, 2):
                    combo = {slot: cand, free[0]: perm[0], free[1]: perm[1]}
                    bets.append(tuple(combo[p] for p in (1, 2, 3)))
        out[label] = sorted(set(bets))
    return out


def settle_simple(dividends, boards, fin, qboard, pool, key):
    """(payout per $10, source) for a W / P / Q bet. source: exact (lost), official, approx, missing."""
    if pool == "W":
        h = key[0]
        if fin.get(h) != 1:
            return 0.0, "exact"
        for comb, v in dividends.get("WIN", []):
            if h in comb.split(","):
                return v, "official"
        w = boards.get(h, {}).get("win")
        return (w * UNIT, "approx") if w else (None, "missing")
    if pool == "P":
        h = key[0]
        limit = 3 if len(fin) >= 7 else 2
        if not 1 <= fin.get(h, 99) <= limit:
            return 0.0, "exact"
        for comb, v in dividends.get("PLACE", []):
            if h in comb.split(","):
                return v, "official"
        p = boards.get(h, {}).get("place")
        return (p * UNIT, "approx") if p else (None, "missing")
    if pool == "Q":
        a, b = key
        top2 = sorted(fin, key=fin.get)[:2]
        if set(top2) != {a, b}:
            return 0.0, "exact"
        for comb, v in dividends.get("QUINELLA", []):
            if set(comb.split(",")) == {a, b}:
                return v, "official"
        o = qboard.get("-".join(sorted((a, b), key=int)))
        return (o * UNIT, "approx") if o else (None, "missing")
    raise ValueError(pool)


def settle_tce(dividends, fin, bets):
    """(payout per $10 ticket set, hit, source). Official combinations decide when present, else the finishing order."""
    official = dividends.get("TIERCE")
    if official:
        pay = 0.0
        hit = False
        for comb, v in official:
            if tuple(comb.split(",")) in set(bets):
                pay += v
                hit = True
        return pay, hit, "official"
    top3 = tuple(sorted(fin, key=fin.get)[:3])
    if len(top3) == 3 and top3 in set(bets):
        return None, True, "missing"
    return 0.0, False, "exact"


def build(data, since):
    cfg = ws.settings(read_json(Path(data) / "config" / "summary.json"))
    if not cfg or not cfg.get("alerts"):
        sys.exit("config/summary.json has no usable alert rules")
    dividends = load_dividends(data)
    simple, tce, controls, skipped = [], [], [], defaultdict(int)
    for rec in load_records(data, since):
        date, n = rec["date"], int(rec["race"])
        wp, qp = rec.get("win_points") or {}, rec.get("points") or {}
        t2 = (wp.get("t2") or {}).get("odds")
        q = (rec.get("windrop") or {}).get("t2")
        d = (rec.get("windrop_dbl") or {}).get("t2")
        fin, boards = load_result(data, rec)
        if not t2 or not fin:
            skipped["no T-2 WIN board or no result"] += 1
            continue
        win = {h: float(v) for h, v in t2.items()}
        order = sorted(win, key=lambda h: (win[h], int(h)))
        div = dividends.get((date, n), {})
        qboard = {c["combination"]: (c["odds"].get("after_start") or c["odds"].get("final_open")) for c in rec.get("combinations", [])}
        counts = ws.support(win, (qp.get("t2") or {}).get("odds") or {}, cfg)
        strong = {h for h, (hits, tot) in counts.items() if tot >= cfg["min_pairs"] and hits * 100 >= tot * cfg["min_pct"]} if counts else set()
        bankers = {}
        recs = ws.tickets(win, q, d, strong, cfg, bankers) if (counts and ws._ok(q) and ws._ok(d)) else None
        for key, tags in (recs or {}).items():
            pool, *hs = key
            pay, src = settle_simple(div, boards, fin, qboard, pool, tuple(hs))
            for tag in sorted(set(tags)):
                simple.append(dict(date=date, race=n, rule=f"{tag}-{pool}", pay=pay, src=src))
        if recs is not None:
            for label, bets in tce_layouts(cfg, bankers, order).items():
                pay, hit, src = settle_tce(div, fin, bets)
                tce.append(dict(date=date, race=n, rule=label, bets=len(bets), hit=hit, pay=pay, src=src,
                                a_odds=[win[h] for h in (bankers.get("A") or [])[:2]]))
        # controls: same period, no rule, plain market structure
        hot = [h for h in order if win[h] < 10]
        mid = [h for h in order if 10 <= win[h] < 20]
        ctrl = []
        if hot:
            ctrl.append(("control P favourite", [("P", (hot[0],))]))
            ctrl.append(("control Q favourite + 3 hottest", [("Q", tuple(sorted((hot[0], o), key=int))) for o in [i for i in order if i != hot[0]][:3]]))
        if mid:
            ctrl.append(("control W lowest 10-20x", [("W", (mid[0],))]))
        for name, items in ctrl:
            for pool, key in items:
                pay, src = settle_simple(div, boards, fin, qboard, pool, key)
                controls.append(dict(date=date, race=n, rule=name, pay=pay, src=src))
        if hot:
            c = hot[0]
            legs = [i for i in order if i != c][:4]
            bets = sorted({(f, c, t) for f, t in itertools.permutations(legs, 2)})
            pay, hit, src = settle_tce(div, fin, bets)
            controls.append(dict(date=date, race=n, rule="control TCE favourite 2nd, 4 hottest", pay=pay, src=src, tce=True, hit=hit, bets=len(bets)))
    return cfg, simple, tce, controls, skipped


# ---------------------------------------------------------------- statistics
def period_of(date, freeze_from):
    if date <= DEV_END:
        return "DEV"
    return "MID" if date < freeze_from else "FORWARD"


def binom_sf(k, n, p):
    """P(X >= k) for X ~ Binomial(n, p)."""
    return sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k, n + 1))


def roi_stats(pays, cost, seed=1):
    """(return, ROI, ROI without the largest payout, bootstrap P(ROI > 0)). pays: one payout per bet, None = unknown (counts 0)."""
    vals = [p or 0.0 for p in pays]
    ret = sum(vals)
    ex_top = (ret - max(vals)) / cost - 1 if vals and cost else float("nan")
    if not vals:
        return 0.0, float("nan"), float("nan"), float("nan")
    rng = random.Random(seed)
    wins = sum((sum(rng.choice(vals) for _ in vals) / cost - 1) > 0 for _ in range(BOOTSTRAP))
    return ret, ret / cost - 1, ex_top, wins / BOOTSTRAP


def pct(x):
    return "-" if x != x else f"{x * 100:+.0f}%"


def table(rows, freeze_from):
    """Per rule and period for simple bets."""
    by = defaultdict(list)
    for r in rows:
        by[(r["rule"], period_of(r["date"], freeze_from))].append(r)
    lines = ["| rule | period | races | bets | hits | return | ROI | ROI w/o top payout | P(ROI>0) boot | approx / missing |", "|---|---|---:|---:|---:|---:|---:|---:|---:|---|"]
    for (rule, per) in sorted(by, key=lambda k: (k[0], ["DEV", "MID", "FORWARD"].index(k[1]))):
        g = by[(rule, per)]
        ret, roi, ex, p = roi_stats([x["pay"] for x in g], len(g) * UNIT)
        lines.append(f"| {rule} | {per} | {len({(x['date'], x['race']) for x in g})} | {len(g)} | {sum(1 for x in g if (x['pay'] or 0) > 0)} | {ret:.0f} | {pct(roi)} | {pct(ex)} | "
                     f"{'-' if p != p else f'{p:.2f}'} | {sum(x['src'] == 'approx' for x in g)} / {sum(x['src'] == 'missing' for x in g)} |")
    return lines


def tce_table(rows, freeze_from, title):
    by = defaultdict(list)
    for r in rows:
        by[(r["rule"], period_of(r["date"], freeze_from))].append(r)
    lines = [f"### {title}", "", "| layout | period | races | cost | hits | hit rate | P(hits this high at 7%) | return | net | net w/o top payout | hits with no dividend |", "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for (rule, per) in sorted(by, key=lambda k: (k[0], ["DEV", "MID", "FORWARD"].index(k[1]))):
        g = by[(rule, per)]
        cost = sum(x["bets"] for x in g) * UNIT
        hits = [x for x in g if x["hit"]]
        pays = [x["pay"] or 0.0 for x in hits]
        ret = sum(pays)
        ex = ret - (max(pays) if pays else 0) - cost
        lines.append(f"| {rule} | {per} | {len(g)} | {cost} | {len(hits)} | {len(hits) / len(g):.1%} | {binom_sf(len(hits), len(g), TCE_BASELINE_HIT):.3f} | {ret:.0f} | {ret - cost:+.0f} | {ex:+.0f} | "
                     f"{sum(x['src'] == 'missing' for x in hits)} |")
    return lines


def per_day(rows):
    by = defaultdict(lambda: defaultdict(list))
    for r in rows:
        by[r["rule"]][r["date"]].append(r)
    lines = []
    for rule in sorted(by):
        lines.append(f"- **{rule}**: " + "；".join(f"{d[5:]} {sum(1 for x in g if (x['pay'] or 0) > 0)}/{len(g)} ({(sum(x['pay'] or 0 for x in g) / (len(g) * UNIT) - 1) * 100:+.0f}%)" for d, g in sorted(by[rule].items())))
    return lines


def per_day_tce(rows):
    by = defaultdict(lambda: defaultdict(list))
    for r in rows:
        by[r["rule"]][r["date"]].append(r)
    lines = []
    for rule in sorted(by):
        cells = []
        for d, g in sorted(by[rule].items()):
            cost = sum(x["bets"] for x in g) * UNIT
            ret = sum((x["pay"] or 0.0) for x in g if x["hit"])
            cells.append(f"{d[5:]} {sum(1 for x in g if x['hit'])}/{len(g)} ({ret - cost:+.0f})")
        lines.append(f"- **{rule}** (hits / races, net $): " + "；".join(cells))
    return lines


def verdict(tce, simple, freeze_from):
    fwd_a = {(r["date"], r["race"]) for r in tce if period_of(r["date"], freeze_from) == "FORWARD"}
    lines = [f"Forward races with an A pick: **{len(fwd_a)}** (a verdict needs {MIN_FORWARD_RACES}).", ""]
    if len(fwd_a) < MIN_FORWARD_RACES:
        return lines + ["**No verdict yet: sample too small.** Do not change a rule, threshold or layout meanwhile."]
    rows = [r for r in tce if period_of(r["date"], freeze_from) == "FORWARD" and r["rule"].startswith("A TCE slot 2 legs 4")]
    n, hits = len(rows), sum(1 for r in rows if r["hit"])
    pays = [r["pay"] or 0.0 for r in rows if r["hit"]]
    cost = sum(r["bets"] for r in rows) * UNIT
    p = binom_sf(hits, n, TCE_BASELINE_HIT)
    ex = sum(pays) - (max(pays) if pays else 0) - cost
    ok = p < 0.05 and ex > 0
    lines.append(f"Tierce A (slot 2): {hits}/{n} hits, P(at 7% baseline) = {p:.3f}, net without the top payout = {ex:+.0f}. Pass rule: P < 0.05 **and** net without top payout > 0 -> **{'PASS' if ok else 'FAIL'}**.")
    for rule in ("B-W", "A-Q", "A-P", "C-Q"):
        g = [r for r in simple if r["rule"] == rule and period_of(r["date"], freeze_from) == "FORWARD"]
        if g:
            _, roi, exr, pb = roi_stats([x["pay"] for x in g], len(g) * UNIT)
            lines.append(f"{rule}: {len(g)} bets, ROI {pct(roi)}, without top payout {pct(exr)}, bootstrap P(ROI>0) {pb:.2f} (informational, same-pool controls below).")
    return lines


def render(data, since, freeze_from):
    cfg, simple, tce, controls, skipped = build(data, since)
    tce_ctrl = [c for c in controls if c.get("tce")]
    simple_ctrl = [c for c in controls if not c.get("tce")]
    races = len({(r["date"], r["race"]) for r in tce})
    out = ["# Forward scorecard: private T-2 rules and Tierce layouts", "",
           f"Data: `{data}`, races from {since}. DEV up to {DEV_END} (tuned days, not evidence), MID between, FORWARD from {freeze_from}. "
           f"{races} races have an A pick. Skipped: " + (", ".join(f"{k} {v}" for k, v in skipped.items()) or "none") + ".", "",
           "## Verdict", ""] + verdict(tce, simple, freeze_from) + ["", "## Tierce", ""]
    out += tce_table(tce, freeze_from, "Tracked layouts (config `tracking`, unit $10)") + ["", ""]
    out += tce_table(tce_ctrl, freeze_from, "Control: favourite 2nd + 4 hottest legs, every race with a <10x favourite") + ["", "## Alert pools (W / P / Q, $10 a bet)", ""]
    out += table(simple, freeze_from) + ["", "Controls, same races, no rule:", ""] + table(simple_ctrl, freeze_from)
    out += ["", "## By day (hits / bets, ROI)", ""] + per_day(simple) + [""] + per_day_tce(tce) + [""]
    out += ["## Reading notes", "",
            "- Hit-rate baseline 7%: this Tierce structure over 2,491 races (2023-09..2026-07) hit 7.0-7.5% with ROI -10% to -18%.",
            "- `approx` = settled from the final board because the official dividend row is missing; `missing` = a winning bet with no dividend at all (return counted 0, ROI is a lower bound).",
            "- Bootstrap P(ROI>0) resamples the bets, so it ignores that one race day is correlated; treat it as optimistic.", ""]
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data", required=True, help="checkout of the private odds-data branch")
    ap.add_argument("--since", default="2026-11-22", help="first race day to rebuild (default: first day the rules existed)")
    ap.add_argument("--freeze-from", default=FREEZE_FROM, help="first day counted as forward")
    ap.add_argument("--out", help="write the markdown here as well")
    args = ap.parse_args(argv)
    text = render(args.data, args.since, args.freeze_from)
    print(text)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
