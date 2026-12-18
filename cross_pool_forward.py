"""Create immutable, cutoff-safe cross-pool research records, independent of forecasts."""

from datetime import timedelta
from itertools import combinations
from math import ceil, log
from statistics import median

from pool_support import timestamp, valid_price
from windrop import qin_shares

VERSION = "cross-pool-2026-12-20-v1"
STAGES = {"A": 3, "B": 2}
WINDOW = timedelta(seconds=25)
FRESH = timedelta(seconds=60)
POOLS = ("WIN", "QIN", "QPL")
LABELS = {
    "qin_leads_win": "連贏先動、獨贏未跌", "qpl_leads_win": "位置Q先動、獨贏未跌",
    "qin_leads_qpl": "連贏先於位置Q", "qpl_leads_qin": "位置Q先於連贏",
    "qin_only_first": "連贏首窗先動、位置Q未跟", "qpl_only_first": "位置Q首窗先動、連贏未跟",
    "qin_qpl_same": "連贏、位置Q同窗", "qin_qpl_opposite": "連贏、位置Q反向",
    "dbl_qin": "孖寶早段＋連贏再動", "dbl_both_pools": "孖寶早段＋兩池再動",
    "qin_reversal": "連贏完全回吐", "qpl_reversal": "位置Q完全回吐",
    "qin_partial": "連贏部分回吐", "qpl_partial": "位置Q部分回吐",
    "qin_broad_persistent": "連贏廣泛持續、獨贏未跌",
}


def metadata(board, cutoff):
    if not board:
        return None
    seen, source = map(timestamp, (board.get("observed_at"), board.get("source_odds_at")))
    return {"received_at": board.get("observed_at"), "source_at": board.get("source_odds_at"),
            "age_s": (seen - source).total_seconds() if seen and source else None,
            "seconds_to_cutoff": (cutoff - seen).total_seconds() if seen else None}


def fresh(board, deadline):
    meta = metadata(board, deadline)
    return bool(meta and meta["age_s"] is not None and 0 <= meta["age_s"] <= FRESH.total_seconds()
                and meta["seconds_to_cutoff"] >= 0)


def synchronized(win, other):
    return (abs(timestamp(win["source_odds_at"]) - timestamp(other["source_odds_at"])) <= FRESH
            and abs(timestamp(win["observed_at"]) - timestamp(other["observed_at"])) <= FRESH)


def same_field(board, field):
    return bool(board and {str(h) for h in board.get("runners_on_board", [])} == field)


def candidate(win, qin, qpl, received, target):
    if not target - WINDOW <= received <= target or not (fresh(win, target) and fresh(qin, target)):
        return None
    field = set(win["odds"])
    if not same_field(qin, field) or not synchronized(win, qin):
        return None
    result = {"target_at": target.isoformat(), "observed_at": received.isoformat(), "WIN": win, "QIN": qin}
    if fresh(qpl, target) and same_field(qpl, field) and synchronized(win, qpl) and synchronized(qin, qpl):
        result["QPL"] = qpl
    return result


def trajectory(boards, field):
    pairs = [f"{a}-{b}" for a, b in combinations(sorted(field, key=int), 2)]
    keys = [pair for pair in pairs if all(valid_price(b["odds"].get(pair)) for b in boards)]
    partners = {h: [k for k in keys if h in k.split("-")] for h in field}
    partners = {h: v for h, v in partners.items() if len(v) * 4 >= 3 * (len(field) - 1)}
    if not partners:
        return None
    paths = [qin_shares({k: b["odds"][k] for k in keys}) for b in boards]
    result = {h: {"shares_pct": [100 * p[h] for p in paths], "windows": []} for h in partners}
    for i, (a, b) in enumerate(zip(boards, boards[1:])):
        deltas = {h: paths[i + 1][h] - paths[i][h] for h in partners}
        leaders = sorted(deltas.values(), reverse=True)
        rank_cut = ceil(len(field) / 4)
        elapsed = (timestamp(b["observed_at"]) - timestamp(a["observed_at"])).total_seconds()
        for h, matched in partners.items():
            moves = {k: log(a["odds"][k] / b["odds"][k]) for k in matched}
            positive = {k: x for k, x in moves.items() if x > 0}
            largest = max(positive, key=positive.get) if positive else None
            rank = 1 + sum(value > deltas[h] for value in leaders)
            result[h]["windows"].append({
                "pp": 100 * deltas[h], "relative_pct": 100 * deltas[h] / paths[i][h],
                "pp_per_minute": 6000 * deltas[h] / elapsed if elapsed > 0 else None,
                "rank": rank, "move": rank <= rank_cut and deltas[h] > 0
                and sum(moves.values()) > 0,
                "fall_count": len(positive), "compared": len(matched), "possible": len(field) - 1,
                "dominant_pair": largest,
                "concentration": positive[largest] / sum(positive.values()) if largest else None,
            })
    return result


def double_support(grid, win1, win2, horse, leg, deadline):
    """Record count, magnitude and hot partner median separately; use the same two WIN boards per grid."""
    if not all(fresh(b, deadline) for b in (grid, win1, win2)):
        return None
    if grid.get("field_check") != "matches_declared_runners":
        return None
    if set(win1["odds"]) != {str(h) for h in grid["leg1_runners"]} or set(win2["odds"]) != {
            str(h) for h in grid["leg2_runners"]}:
        return None
    own, other = (win1, win2) if leg == 1 else (win2, win1)
    p = own["odds"].get(horse)
    if not valid_price(p):
        return None
    edges, hot, implied, weight = {}, {}, 0.0, 0.0
    for partner, price in other["odds"].items():
        k = f"{horse}-{partner}" if leg == 1 else f"{partner}-{horse}"
        double = grid["odds"].get(k)
        if valid_price(price) and valid_price(double):
            edges[partner] = 100 * (1 - double / (p * price))
            if price <= 10:
                hot[partner] = edges[partner]
                implied += double / (price * price)
                weight += 1 / price
    if not edges:
        return None
    positives = [value for value in edges.values() if value > 0]
    return {"positive_count": len(positives), "compared": len(edges), "possible": len(other["odds"]),
            "avg_positive_pct": sum(positives) / len(positives) if positives else None,
            "median_pct": median(edges.values()), "hot_median_pct": median(hot.values()) if hot else None,
            "hot_weighted_pct": 100 * (p / (implied / weight) - 1) if weight else None,
            "hot_compared": len(hot), "hot_partners": hot, "edges_pct": edges}


def evidence(previous, early, cut, horse, deadline):
    if not previous:
        return None
    grid, win1 = previous.get("DBL"), previous.get("WIN")
    first = double_support(grid, win1, early, horse, 2, deadline)
    last = double_support(grid, win1, cut, horse, 2, deadline)
    if first is None:
        return None
    first["still_supported_at_cutoff"] = last["hot_weighted_pct"] > 0 if last and last["hot_weighted_pct"] is not None else None
    seen_grid, seen_prior_win, seen_early = map(timestamp, (grid["observed_at"], win1["observed_at"], early["observed_at"]))
    first["known_since"] = max(seen_grid, seen_prior_win, seen_early).isoformat()
    if first["hot_weighted_pct"] is not None and first["hot_weighted_pct"] > 0 and first["still_supported_at_cutoff"]:
        first["observed_span_s"] = (timestamp(cut["observed_at"]) - timestamp(first["known_since"])).total_seconds()
    return first


def patterns(win_pct, qin, qpl, incoming):
    q_windows = qin["windows"]
    p_windows = qpl["windows"] if qpl else None
    hits = []
    if (incoming or {}).get("hot_weighted_pct") is not None and incoming["hot_weighted_pct"] > 0:
        if any(w["move"] for w in q_windows):
            hits.append("dbl_qin")
            if p_windows and any(w["move"] for w in p_windows):
                hits.append("dbl_both_pools")
    for prefix, info in (("qin", qin), ("qpl", qpl)):
        if not info or not info["windows"][0]["move"]:
            continue
        if win_pct[0] <= 0:
            hits.append(f"{prefix}_leads_win")
        rates = info["shares_pct"]
        if len(rates) > 2 and rates[2] < rates[1]:
            hits.append(f"{prefix}_reversal" if rates[2] <= rates[0] else f"{prefix}_partial")
    if p_windows:
        starts = [next((i for i, w in enumerate(ws) if w["move"]), None) for ws in (q_windows, p_windows)]
        if all(i is not None for i in starts):
            if starts[0] == starts[1]:
                hits.append("qin_qpl_same")
            else:
                hits.append("qin_leads_qpl" if starts[0] < starts[1] else "qpl_leads_qin")
        elif starts[0] == 0 or starts[1] == 0:
            hits.append("qin_only_first" if starts[0] == 0 else "qpl_only_first")
        if any(q["move"] and p["pp"] < 0 or p["move"] and q["pp"] < 0 for q, p in zip(q_windows, p_windows)):
            hits.append("qin_qpl_opposite")
    first = q_windows[0]
    if (len(q_windows) > 1 and first["move"] and first["fall_count"] >= 3
            and first["fall_count"] * 5 >= first["compared"] * 3 and first["concentration"] < 0.5
            and q_windows[1]["pp"] >= 0 and all(x <= 0 for x in win_pct)):
        hits.append("qin_broad_persistent")
    return hits


def build(stage, state, frozen_at, *, precompute=False):
    post = state["post"]
    target = post - timedelta(minutes=STAGES[stage])
    stages = ("A",) if stage == "A" else ("A", "B")
    captured = state.get("forward_candidates", {})
    latest = captured.get(stage) or {}
    roster = state.get("research_field") or ()
    field = set((latest.get("WIN") or {}).get("odds", {})) or set(roster)
    inputs = {"T−5": {"WIN": state.get("win_points", {}).get("t5"), "QIN": state.get("points", {}).get("t5"),
                      "QPL": state.get("qpl_points", {}).get("t5")}}
    inputs.update({key: captured.get(key) or {} for key in stages})
    path, issues = {}, {}
    t5 = post - timedelta(minutes=5)
    open_window = target - WINDOW <= frozen_at <= target if precompute else target <= frozen_at <= target + WINDOW
    offline = (state.get("void") or state.get("close") or state.get("start") or state.get("suspended_now")
               or state.get("research_open") is not True or not open_window)
    for pool in POOLS:
        seq = [x.get(pool) for x in inputs.values()]
        if offline:
            issues[pool] = "截止未能確認仍受注，或未於截止後25秒內封存"
        elif len(field) < 4 or set(roster) != field or not all(same_field(b, field) for b in seq):
            issues[pool] = "缺盤或名單不符"
        elif timestamp(seq[0].get("target_at")) != t5 or any(
                timestamp(captured.get(key, {}).get("target_at")) != post - timedelta(minutes=STAGES[key]) for key in stages):
            issues[pool] = "與封存排定時間不符"
        elif not all(fresh(b, target) for b in seq):
            issues[pool] = "過舊、遲收或未有來源時間"
        elif not all(timestamp(a["source_odds_at"]) < timestamp(b["source_odds_at"]) for a, b in zip(seq, seq[1:])):
            issues[pool] = "來源未按窗更新"
        elif pool == "WIN":
            path[pool] = seq
        elif "WIN" in path and all(synchronized(w, b) for w, b in zip(path["WIN"], seq)):
            stat = trajectory(seq, field)
            if stat is not None:
                path[pool] = stat
                if len(stat) < len(field):
                    issues[pool] = f"{len(field) - len(stat)}匹同批配搭不足75%"
            else:
                issues[pool] = "同批配搭不足75%"
        else:
            issues[pool] = "與獨贏時差過大或獨贏缺盤"
    metadata_by_point = {}
    for point, pools in inputs.items():
        meta = {pool: metadata(pools.get(pool), target) for pool in POOLS}
        sources = [timestamp(x["source_at"]) for x in meta.values() if x and timestamp(x["source_at"])]
        receipts = [timestamp(x["received_at"]) for x in meta.values() if x and timestamp(x["received_at"])]
        metadata_by_point[point] = {"pools": meta, "source_skew_s": (max(sources)-min(sources)).total_seconds() if len(sources)>1 else None,
                                    "receipt_skew_s": (max(receipts)-min(receipts)).total_seconds() if len(receipts)>1 else None}
    rows = []
    incoming = latest.get("incoming") or {}
    outgoing = latest.get("outgoing") or {}
    records = {h: state.get("names", {}).get(h, "") for h in sorted(set(roster) | field, key=int)}
    for h, name in records.items():
        prices = [b["odds"].get(h) for b in path.get("WIN", [])]
        changes = [100 * (1-b/a) for a, b in zip(prices, prices[1:])] if all(map(valid_price, prices)) else []
        qin = path.get("QIN", {}).get(h)
        qpl = path.get("QPL", {}).get(h)
        first = evidence(incoming, path["WIN"][0], path["WIN"][-1], h, target) if prices else None
        forward = None
        if prices and all(fresh(outgoing.get(k), target) for k in ("DBL", "WIN")):
            grid, next_win = outgoing["DBL"], outgoing["WIN"]
            if synchronized(grid, next_win) and synchronized(grid, path["WIN"][-1]):
                forward = double_support(grid, path["WIN"][-1], next_win, h, 1, target)
        hits = patterns(changes, qin, qpl, first) if changes and qin else []
        rows.append({"horse": h, "name": name, "win_odds": prices[-1] if prices else None, "win_changes_pct": changes,
                     "qin": qin, "qpl": qpl, "dbl_leg1": forward, "dbl_leg2": first, "types": hits,
                     "status": "match" if hits else "negative" if changes and qin else "unavailable",
                     "existing_t2_at_cutoff": None})
    return {"version": VERSION, "stage": stage, "post": post.isoformat(), "cutoff": target.isoformat(),
            "frozen_at": frozen_at.isoformat(), "status": "research" if any(r["types"] for r in rows) else "PASS",
            "issues": issues, "timing": metadata_by_point, "rows": rows,
            "qpl_request": {key: state.get("forward_qpl_poll", {}).get(key) for key in stages},
            "input_boards": {point: {pool: b for pool in POOLS if (b := pools.get(pool)) and fresh(b, target)}
                             for point, pools in inputs.items()},
            "double_timing": {side: {pool: metadata(x.get(pool), target) for pool in ("DBL", "WIN")}
                              for side, x in (("incoming", incoming), ("outgoing", outgoing))}}


def finish(stage, state, at):
    """Lock the last signal actually calculated by the cutoff, or preserve the field as PASS."""
    target = state["post"] - timedelta(minutes=STAGES[stage])
    draft = state.get("forward_drafts", {}).get(stage)
    ready = timestamp(draft.get("signal_ready_at")) if draft else None
    if (draft and ready and timestamp(draft["cutoff"]) == target and ready <= target
            and target <= at <= target + WINDOW and state.get("research_open") is True
            and not any(state.get(k) for k in ("close", "start", "void", "suspended_now"))):
        return {**draft, "frozen_at": at.isoformat()}
    record = build(stage, {**state, "research_open": False}, at)
    return {**record, "signal_ready_at": None, "reason": "no_draft_confirmed_by_cutoff_or_no_live_freeze"}
