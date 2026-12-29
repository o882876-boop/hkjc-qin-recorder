"""How good is the odds board? Same target for every candidate: WIN ends >= 10% shorter than at the board's point.

    python3 research/board/evaluate.py --data <odds-data checkout> [--exclude 2026-11-14_ST,2026-11-18_HV]

Reads the race records (boards and the predictions stored before each race), dbl-history (the frozen Double) and
post-race (placings). Prints (1) top-3 quality of each way of ordering the rows, (2) the yellow ▲ highlight,
(3) each board column's green cells, (4) a time-split refit of the Double models. Standard library only; (4) needs numpy.
"""
import argparse
import json
import math
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import odds_board  # noqa: E402
import windrop  # noqa: E402


def load(data, exclude=()):
    """[(day, race, state, previous state, {horse: placing})] in the recorder's state layout."""
    root, out = Path(data), []
    read = lambda f: json.loads(f.read_text(encoding="utf-8"))
    for folder in sorted((root / "qin-history").glob("*")):
        if folder.name in exclude:
            continue
        states = {}
        for f in sorted(folder.glob("race-*.json")):
            n = int(re.search(r"race-(\d+)", f.name).group(1))
            states[n] = odds_board.state_from_record(read(f))
        for f in sorted((root / "dbl-history" / folder.name).glob("race-*.json")):
            d = read(f)
            n = d.get("leg1")
            if n in states:
                states[n]["dbl"] = d
        for n, s in sorted(states.items()):
            placing, path = {}, root / "post-race" / folder.name / f"race-{n:02}.json"
            if path.exists():
                record = read(path)
                runners = next((v for v in record.values() if isinstance(v, list) and v and "final_position" in v[0]), [])
                placing = {str(r["horse_no"]): int(r["final_position"]) for r in runners
                           if str(r.get("final_position") or "").isdigit()}
            out.append((folder.name, n, s, states.get(n - 1), placing))
    return out


def outcomes(state, point, horses):
    now = ((state["win_points"].get(point) or {}).get("odds")) or {}
    close = ((state["win_points"].get("after_start") or {}).get("odds")) or {}
    return {h: (now[h] - close[h]) / now[h] >= 0.10 for h in horses if now.get(h) and close.get(h)}


def orderings(state, prev, point, rows):
    """{name: horses best first} for every candidate that exists for this race and point."""
    out = {}
    stored = {"淨孖寶模型": f"windrop_dbl_{point}", "合併模型": f"windrop_combo_{point}", "連贏模型": f"windrop_{point}",
              "孖寶早段模型": "windrop_dbl_first"}
    have = {r["horse"] for r in rows}
    for name, key in stored.items():
        ranked = (state.get(key) or {}).get("horses")
        if ranked:
            out[name] = [r["horse"] for r in sorted(ranked, key=lambda r: -r["score"]) if r["horse"] in have]
    by = lambda value: [r["horse"] for r in sorted((r for r in rows if value(r) is not None), key=value, reverse=True)]
    if any(r["dbl"] for r in rows):
        out["即時孖寶edge"] = by(lambda r: None if r["dbl"] is None else r["win"] / r["dbl"])
    out["連贏賠／獨贏"] = by(lambda r: r["win"] / r["qin"])
    if any(r["drop"] is not None for r in rows):
        out["實際落飛最多"] = by(lambda r: r["drop"])
    out["熱門次序"] = by(lambda r: -r["win"])
    return out


def pct(hit, n):
    return f"{100 * hit / n:.0f}% ({hit}/{n})" if n else "-"


def report(races):
    order = defaultdict(lambda: [0, 0, 0, 0, 0])            # races, picks, shortened, placed picks, picks with a placing
    cells = defaultdict(lambda: [0, 0])
    for day, n, s, prev, placing in races:
        for point in odds_board.POINTS:
            data = odds_board.table(n, point, s, prev)
            if not data or n == 1:
                continue
            y = outcomes(s, point, [r["horse"] for r in data["rows"]])
            if len(y) < windrop.MIN_HORSES:
                continue
            for name, ranked in orderings(s, prev, point, data["rows"]).items():
                top = [h for h in ranked if h in y][:3]
                if len(top) < 3:
                    continue
                t = order[point, name]
                t[0] += 1
                t[1] += 3
                t[2] += sum(y[h] for h in top)
                if placing:
                    t[3] += sum(placing.get(h, 99) <= 3 for h in top)
                    t[4] += 3
            for r in data["rows"]:
                h = r["horse"]
                if h not in y:
                    continue
                up_q = odds_board.rose(r["qin_share"], r["qin_was"])
                up_d = odds_board.rose(r["dbl_share"], r["dbl_was"])
                flags = {"全部": True, "連贏▲": up_q, "孖寶▲": up_d, "兩樣▲": up_q and up_d,
                         "連贏賠綠": r["qin"] <= 0.95 * r["win"], "孖寶賠綠": r["dbl"] is not None and r["dbl"] <= 0.95 * r["win"],
                         "兩池綠底": r["qin"] < r["win"] and r["dbl"] is not None and r["dbl"] < r["win"],
                         "已落飛≥5%": (r["drop"] or 0) >= 0.05,
                         "孖寶綠＋連贏▲": up_q and r["dbl"] is not None and r["dbl"] <= 0.95 * r["win"]}
                for name, on in flags.items():
                    if on and (name not in ("連贏▲", "兩樣▲", "孖寶綠＋連贏▲", "已落飛≥5%") or r["qin_was"]):
                        cells[point, name][0] += 1
                        cells[point, name][1] += y[h]
    print("== 排序：頭三匹（第2場起） ==\n| 時間 | 排法 | 場數 | 落飛≥10% | 上名(前三) |\n|---|---|---|---|---|")
    for (point, name), t in sorted(order.items(), key=lambda kv: (odds_board.POINTS.index(kv[0][0]), -kv[1][2] / kv[1][1])):
        print(f"| {point} | {name} | {t[0]} | {pct(t[2], t[1])} | {pct(t[3], t[4])} |")
    print("\n== 顏色格：之後落飛≥10% ==\n| 時間 | 條件 | 比率 |\n|---|---|---|")
    for (point, name), (n_, hit) in sorted(cells.items(), key=lambda kv: (odds_board.POINTS.index(kv[0][0]), -kv[1][1] / kv[1][0])):
        print(f"| {point} | {name} | {pct(hit, n_)} |")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True)
    ap.add_argument("--exclude", default="2026-11-14_ST,2026-11-18_HV", help="days the coefficients were fitted on")
    args = ap.parse_args()
    races = load(args.data, set(args.exclude.split(",")))
    print(f"{len(races)} races, {len({r[0] for r in races})} race days\n")
    report(races)


if __name__ == "__main__":
    main()
