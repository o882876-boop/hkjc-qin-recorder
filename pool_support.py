"""Compare pre-off pair-pool support with the same race's Win boards."""

from datetime import datetime, timedelta
from itertools import combinations
from math import isfinite

from windrop import qin_shares


POINTS = {"t5": 5, "t3": 3, "t2": 2}


def settings(raw):
    keys = ("min_rise_pct", "max_pullback_pct", "max_win_drop_pct")
    if not isinstance(raw, dict) or not all(
        type(raw.get(key)) in (int, float) and 0 <= raw[key] <= 100 for key in keys
    ) or not raw["min_rise_pct"]:
        return None
    return {key: raw[key] for key in keys}


def timestamp(value):
    if not value:
        return None
    try:
        stamp = value if isinstance(value, datetime) else datetime.fromisoformat(value)
        return stamp if stamp.tzinfo else None
    except (TypeError, ValueError):
        return None


def boards(points, post, close):
    """Return source-ordered boards from the current published post time only."""
    result = {}
    previous_source = None
    for name, minutes in POINTS.items():
        board = points.get(name) or {}
        target = post - timedelta(minutes=minutes)
        observed = timestamp(board.get("observed_at"))
        source = timestamp(board.get("source_odds_at"))
        if (board.get("basis") != "open_board" or timestamp(board.get("target_at")) != target
                or not observed or not source or not timedelta() <= observed - target <= timedelta(seconds=35)
                or not timedelta() <= observed - source <= timedelta(seconds=60)
                or (previous_source and source <= previous_source) or (close and observed >= close)):
            return None
        result[name] = board
        previous_source = source
    return result


def valid_price(value):
    return type(value) in (float, int) and isfinite(value) and 1 < value < 999


def support_path(points, win, runners):
    if not points:
        return None
    field = sorted(runners, key=int)
    pairs = [(a, b, f"{a}-{b}") for a, b in combinations(field, 2)]
    exact = []
    for name, board in points.items():
        if ({str(h) for h in board.get("runners_on_board", [])} != runners
                or abs(timestamp(board["source_odds_at"]) - timestamp(win[name]["source_odds_at"]))
                > timedelta(seconds=60)):
            return None
    for a, b, key in pairs:
        if all(valid_price(board["odds"].get(key)) for board in points.values()):
            exact.append((a, b, key))
    if any(sum(h in (a, b) for a, b, _ in exact) * 4 < 3 * (len(field) - 1) for h in field):
        return None
    paths = {name: qin_shares({key: board["odds"][key] for _, _, key in exact})
             for name, board in points.items()}
    counts = {}
    for horse in runners:
        keys = [key for a, b, key in exact if horse in (a, b)]
        counts[horse] = (sum(points["t3"]["odds"][key] < points["t5"]["odds"][key] for key in keys),
                         sum(points["t2"]["odds"][key] < points["t3"]["odds"][key] for key in keys),
                         len(keys))
    return paths, counts


def compare(state, config):
    """Return each pool's status and the qualifying movements, with no result input."""
    post = timestamp(state.get("post"))
    if not post or state.get("void"):
        return None
    close = timestamp(state.get("close")) or timestamp(state.get("start"))
    win = boards(state.get("win_points") or {}, post, close)
    if not win:
        return None
    runners = set(win["t2"]["odds"])
    if len(runners) < 4 or any(set(board["odds"]) != runners for board in win.values()):
        return None

    available = {}
    signals = {}
    evidence = {}
    cutoff = post - timedelta(minutes=POINTS["t2"])
    latest_read = timestamp(win["t2"]["observed_at"])
    for pool, key in (("QIN", "points"), ("QPL", "qpl_points")):
        paired = boards(state.get(key) or {}, post, close)
        comparable = support_path(paired, win, runners)
        available[pool] = comparable is not None
        if comparable is None:
            continue
        path, counts = comparable
        latest_read = max(latest_read, timestamp(paired["t2"]["observed_at"]))
        for horse in runners:
            evidence.setdefault(horse, {})[pool] = {
                "shares": tuple(100 * path[point][horse] for point in POINTS),
                "pair_drops": counts[horse],
            }
        for h in runners:
            prices = [win[point]["odds"][h] for point in POINTS]
            if not all(valid_price(value) for value in prices):
                continue
            if max(100 * (1 - price / prices[0]) for price in prices[1:]) > config["max_win_drop_pct"]:
                continue
            early, check, latest = (path[point][h] for point in POINTS)
            rise = 100 * (check / early - 1)
            pullback = 100 * (1 - latest / check)
            if rise >= config["min_rise_pct"] and latest > early and pullback <= config["max_pullback_pct"]:
                signals.setdefault(h, {})[pool] = tuple(100 * value for value in (early, check, latest))
    return {"available": available, "signals": signals, "evidence": evidence,
            "cutoff": cutoff, "latest_read": latest_read}
