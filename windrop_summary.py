"""A readable per-race-day summary (markdown) of the windrop predictions: one file to open on GitHub (phone or desktop).

Pure functions, no I/O. `build_summary(day, venue, state)` takes the recorder state (race number -> race state with the stored
`windrop_*` predictions, `names`, `post`, `win_points`) and returns the markdown text, or "" when nothing has been predicted yet.
The quick view uses pre-race boards only. Detailed tables retain the original model outputs.
"""
import math

import pool_support
import cross_pool_forward

STATE_TEXT = {"fly": "✅有飛", "tie": "➖打和", "no_fly": "佔比偏弱"}
QIN_KEYS = ("windrop_t1", "windrop_t2", "windrop_t3", "windrop_t5")
DBL_KEYS = ("windrop_dbl_t2", "windrop_dbl_t5", "windrop_dbl_first")
COMBO_KEYS = ("windrop_combo_t2", "windrop_combo_t5")
FORWARD_TITLE = "## 跨彩池前瞻研究"
POOL_WATCH_TITLE = "**組合彩池先動觀察（T-2）**"


def _ok(pred):
    return bool(pred) and "error" not in pred and bool(pred.get("horses"))


def _latest(s, keys):
    for key in keys:
        if _ok(s.get(key)):
            return s[key]
    return None


def _cell(value):
    return str(value).replace("|", "/").replace("\n", " ")


def _name(s, horse):
    return (s.get("names") or {}).get(str(horse)) or ""


def _label(s, horse):
    name = _name(s, horse)
    return f"{horse} {name}".strip()


def _times(s, keys, labels):
    got = [label for key, label in zip(keys, labels) if _ok(s.get(key))]
    return " ".join(reversed(got)) if got else "-"


def _hhmm(post):
    try:
        return post.strftime("%H:%M")
    except AttributeError:
        return str(post or "")[11:16]


def _flagged(pred):
    return list(pred.get("flagged") or []) if pred else []


def _names(s, horses):
    return ", ".join(_label(s, h) for h in horses) or "-"


def _race_section(n, s):
    qin, dbl, combo = _latest(s, QIN_KEYS), _latest(s, DBL_KEYS), _latest(s, COMBO_KEYS)
    base = qin or dbl or combo
    if not base:
        return None
    rows = {name: {r["horse"]: r for r in pred["horses"]} for name, pred in (("qin", qin), ("dbl", dbl), ("combo", combo)) if pred}
    final = ((s.get("win_points") or {}).get("after_start") or {}).get("odds") or {}
    longshot = s.get("windrop_longshot_t2") or {}
    long_flag = set(longshot.get("flagged") or []) if _ok(longshot) else set()
    no_fly = set((qin or combo or {}).get("qin_no_fly") or [])
    fall5 = set((qin or {}).get("qin_fall5_from_t5") or [])
    horses = list(rows.get("qin") or rows.get("combo") or rows["dbl"])

    def sort_key(h):
        for kind in ("combo", "dbl", "qin"):
            if h in rows.get(kind, {}):
                return -rows[kind][h]["shorten_prob_10pct"]
        return 0

    horses.sort(key=sort_key)
    head = (f"### 第{n}場　開跑 {_hhmm(s.get('post'))}　｜　連贏 {_times(s, QIN_KEYS[::-1], ('t5', 't3', 't2', 't1'))}"
            f"　孖寶 {_times(s, DBL_KEYS[::-1], ('first', 't5', 't2'))}")
    out = [head, "",
           "| 馬號 | 馬名 | 賠率 | 連贏佔% | 獨贏佔% | 差(百分點) | 連贏飛 | 連贏佔%：過關後→t5→t3→t2 | 孖寶edge | 預計收盤 連/孖/合 | 縮短≥10%機會 連/孖/合 | 標出 | 賽後 收盤(縮短) |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for h in horses:
        q, d, c = rows.get("qin", {}).get(h), rows.get("dbl", {}).get(h), rows.get("combo", {}).get(h)
        main = q or c or d
        odds = main["win_odds"]
        share = f"{q['qin_support_pct']:.1f}" if q else ""
        wshare = f"{q['win_implied_pct']:.1f}" if q else ""
        gap = f"{q['qin_gap_pp']:+.1f}" if q and "qin_gap_pp" in q else ""
        fly = STATE_TEXT.get((q or c or {}).get("qin_fly_state"), "")
        if (q or c or {}).get("qin_fly_and_rising"):
            fly += " 🔺"
        path_row = q or c or {}
        path = "→".join(f"{v:.1f}" for v in (path_row.get("qin_pct_path") or {}).values())
        if path_row.get("qin_rise_all_steps"):
            path += " ⬆"
        if h in fall5:
            path += " ⬇"
        edge = f"{d['edge_pct']:+.0f}%" if d else ""
        closes = " / ".join(f"{r['predicted_close_odds']:.1f}" if r else "-" for r in (q, d, c))
        chances = " / ".join(f"{100 * r['shorten_prob_10pct']:.0f}" if r else "-" for r in (q, d, c))
        marks = "".join(tag for tag, r in (("連", q), ("孖", d), ("合", c)) if r and r.get("flagged"))
        marks = (("★" + marks) if marks else "") + (" 冷" if h in long_flag else "") + (" 佔比偏弱" if h in no_fly else "")
        after = ""
        if final.get(h):
            after = f"{final[h]:.1f} ({100 * (odds - final[h]) / odds:+.0f}%)"
        out.append("| " + " | ".join(_cell(x) for x in (h, _name(s, h), f"{odds:.1f}", share, wshare, gap, fly, path, edge, closes, chances, marks.strip(), after)) + " |")
    notes = []
    for label, pred in (("連贏", s.get("windrop_t2") or s.get("windrop_t3") or s.get("windrop_t5")), ("孖寶", s.get("windrop_dbl_t2") or s.get("windrop_dbl_t5") or s.get("windrop_dbl_first"))):
        if pred and "error" in pred:
            notes.append(f"{label}預測：{pred['error']}")
    if notes:
        out += ["", "_" + "；".join(notes) + "_"]
    return "\n".join(out)


def _overview(state):
    lines = ["| 場 | 開跑 | 連贏標出 | 孖寶標出 | 合併標出 | 冷馬旗標(≥20倍) | 連贏佔比偏弱 |", "|---|---|---|---|---|---|---|"]
    for n in sorted(state, reverse=True):
        s = state[n]
        qin, dbl, combo = _latest(s, QIN_KEYS), _latest(s, DBL_KEYS), _latest(s, COMBO_KEYS)
        if not (qin or dbl or combo):
            continue
        longshot = s.get("windrop_longshot_t2")
        lines.append("| " + " | ".join(_cell(x) for x in (
            n, _hhmm(s.get("post")), _names(s, _flagged(qin)), _names(s, _flagged(dbl)), _names(s, _flagged(combo)),
            _names(s, longshot.get("flagged") or []) if _ok(longshot) else "-", _names(s, (qin or combo or {}).get("qin_no_fly") or []))) + " |")
    return lines


def settings(data):
    keys = ("cap", "min_pairs", "min_pct", "lower", "upper")
    if not isinstance(data, dict) or not all(type(data.get(k)) is int and 0 < data[k] <= 999 for k in keys):
        return None
    if data["lower"] >= data["upper"] or data["min_pct"] > 100:
        return None
    cfg = {k: data[k] for k in keys}
    watch = pool_support.settings(data.get("pool_support_watch"))
    if watch:
        cfg["pool_support_watch"] = watch
    if data.get("forward_research_start") == "2026-12-20":
        cfg["forward_research_start"] = data["forward_research_start"]
    alerts = data.get("alerts")
    if not isinstance(alerts, list) or not alerts:
        return cfg
    if not all(type(data.get(k)) is int for k in ("unit", "partners", "rise_limit")):
        return cfg
    if not (1 <= data["partners"] <= 10 and 0 < data["unit"] <= 1000):
        return cfg
    allowed = ("signal", "hot", "mid", "strong", "double", "steady", "qin")
    for rule in alerts:
        if not isinstance(rule, dict) or rule.get("tag") not in tuple("ABCDEFGHIJKLMNOPQRSTUVWXYZ"):
            return cfg
        for key, valid in (("conditions", allowed), ("pools", ("Q", "W", "P"))):
            seq = rule.get(key)
            if not isinstance(seq, list) or not seq or any(x not in valid for x in seq):
                return cfg
    cfg.update({k: data[k] for k in ("unit", "partners", "rise_limit", "alerts")})
    plans = data.get("tracking")
    if isinstance(plans, list) and plans:
        seen = set()
        for plan in plans:
            if not isinstance(plan, dict) or sum(a["tag"] == plan.get("tag") for a in alerts) != 1:
                return cfg
            pool, count, slot = plan.get("pool"), plan.get("legs"), plan.get("slot")
            if pool not in ("DBL", "TCE", "QTT") or type(count) is not int:
                return cfg
            k = {"DBL": 2, "TCE": 3, "QTT": 4}[pool]
            if pool != "DBL" and not (type(slot) is int and 1 <= slot <= k):
                return cfg
            extra_slots = plan.get("extra_slots", {})
            if (not isinstance(extra_slots, dict) or (pool == "DBL" and extra_slots)
                    or any(p not in {str(i) for i in range(1, k + 1) if i != slot}
                           or sum(a["tag"] == tag for a in alerts) != 1
                           for p, tag in extra_slots.items())
                    or len(set(extra_slots.values()) | {plan["tag"]}) != len(extra_slots) + 1):
                return cfg
            open_slots = k - 1 - len(extra_slots)
            layout_key = (pool, slot, tuple(sorted(extra_slots)))
            if layout_key in seen or not 1 <= open_slots <= count <= 14:
                return cfg
            seen.add(layout_key)
            candidate_legs = plan.get("candidate_legs", {})
            if (not isinstance(candidate_legs, dict)
                    or ((pool == "DBL" or extra_slots) and candidate_legs)
                    or any(n not in {str(i) for i in range(2, 15)}
                           or type(legs) is not int or not open_slots <= legs <= 14
                           for n, legs in candidate_legs.items())):
                return cfg
        cfg["tracking"] = plans
    return cfg


def tickets(win, q, d, strong, cfg, bankers=None):
    """Private rules in priority order. Deduplicate unordered pairs within a race."""
    if not cfg or not cfg.get("alerts") or not (_ok(q) and _ok(d)):
        return None
    order = sorted(win, key=lambda h: (win[h], int(h)))
    if len(order) <= cfg["partners"]:
        return None
    rows = {r["horse"]: r for r in q["horses"]}
    if set(rows) != set(win) or {r["horse"] for r in d["horses"]} != set(win):
        return None
    if any(not isinstance(r.get("qin_rise_from_t5_pct"), (float, int)) for r in rows.values()):
        return None
    qf, df = set(_flagged(q)), set(_flagged(d))
    filters = {
        "signal": qf | df | strong, "double": df, "qin": qf, "strong": strong,
        "hot": {h for h in order if win[h] < cfg["lower"]},
        "mid": {h for h in order if cfg["lower"] <= win[h] < cfg["upper"]},
        "steady": {h for h in order if rows[h]["qin_rise_from_t5_pct"] <= cfg["rise_limit"]},
    }
    result = {}
    for rule in cfg["alerts"]:
        eligible = [h for h in order if all(h in filters[k] for k in rule["conditions"])]
        if not eligible:
            continue
        if bankers is not None:
            bankers[rule["tag"]] = eligible
        h = eligible[0]
        others = [i for i in order if i != h][:cfg["partners"]]
        for pool in rule["pools"]:
            for leg in (others if pool == "Q" else [None]):
                key = (pool, *sorted([h, leg], key=int)) if leg else (pool, h)
                result.setdefault(key, []).append(rule["tag"])
    return result


def double_legs(s, nxt, win, banker, count):
    """Rank the outgoing Double row using only the first race's open T-2 snapshot."""
    d = s.get("dbl") or {}
    board = (d.get("points") or {}).get("t2") or {}
    if (not nxt or nxt.get("void") or nxt.get("close") or nxt.get("start")
            or d.get("closed_board") or d.get("done") or d.get("published")
            or any(x.get("point") == "t2" for x in d.get("superseded", []))
            or board.get("sell_status") != "START_SELL"
            or board.get("field_check") != "matches_declared_runners"):
        return []
    left = {str(i) for i in board.get("leg1_runners", [])}
    right = {str(i) for i in board.get("leg2_runners", [])}
    odds = board.get("odds") or {}
    if (left != set(win) or len(right) < count or not all(h.isdigit() for h in right)
            or set(odds) != {f"{a}-{b}" for a in left for b in right}
            or any(type(v) not in (int, float) or not 0 < v < math.inf for v in odds.values())):
        return []
    for other in (d.get("last_open"), d["points"].get("t1")):
        if other and (other.get("field_check") != "matches_declared_runners"
                      or set(other.get("odds") or {}) != set(odds)):
            return []
    return sorted(right, key=lambda h: (odds[f"{banker}-{h}"], int(h)))[:count]


def tracking_lines(n, s, nxt, win, bankers, cfg):
    rows = []
    order = sorted(win, key=lambda h: (win[h], int(h)))
    for plan in cfg.get("tracking", []):
        tag, pool, count = plan["tag"], plan["pool"], plan["legs"]
        eligible = bankers.get(tag)
        if not eligible:
            continue
        h = eligible[0]
        label = _cell(_label(s, h))
        if pool == "DBL":
            if not nxt or (s.get("dbl") or {}).get("none") == "last_race_has_no_double":
                rows.append("- 孖寶　無下一場，跳過。")
                continue
            picks = double_legs(s, nxt, win, h, count)
            if not picks:
                rows.append("- 孖寶　未有可用嘅 T-2 盤或名單有變，跳過。")
                continue
            names = "、".join(_cell(_label(nxt, i)) for i in picks)
            desc = f"**孖寶 ({tag})**　R{n} {label} → R{n+1} {names}"
            bets = count
        else:
            k, title = (3, "三重彩") if pool == "TCE" else (4, "四重彩")
            slot = plan["slot"]
            extra_slots = plan.get("extra_slots", {})
            if extra_slots:
                if any(not bankers.get(extra_tag) for extra_tag in extra_slots.values()):
                    continue
                fixed = {slot: (tag, h)}
                fixed.update({int(p): (t, bankers[t][0]) for p, t in extra_slots.items()})
                excluded = {horse for _, horse in fixed.values()}
                if len(excluded) != len(fixed):
                    continue
                legs = [i for i in order if i not in excluded][:count]
                if len(legs) != count:
                    rows.append(f"- {title}　腳數不足，跳過。")
                    continue
                positions = "　".join(
                    f"固定第 {p} 名 **{_cell(_label(s, horse))}** ({t})"
                    for p, (t, horse) in sorted(fixed.items()))
                remaining = [i for i in range(1, k + 1) if i not in fixed]
                label = f"第 {remaining[0]} 名" if len(remaining) == 1 else "其餘位互換"
                bets = math.perm(count, len(remaining))
                rows.append(f"- **{title}**　{positions}　{label} {'、'.join(legs)}　{bets} 注 / ${bets * cfg['unit']}")
                continue
            layouts = {1: count, **{int(n): legs for n, legs in plan.get("candidate_legs", {}).items()}}
            candidates = max(n for n in layouts if n <= len(eligible))
            count = layouts[candidates]
            if len(order) <= count:
                rows.append(f"- {title}　腳數不足，跳過。")
                continue
            parts = []
            for candidate in eligible[:candidates]:
                legs = [i for i in order if i != candidate][:count]
                name = _cell(_label(s, candidate))
                parts.append(f"**{name}**　其餘位互換 {'、'.join(legs)}")
            desc = f"**{title} ({tag})**　固定第 {slot} 名 " + " ／ ".join(parts)
            bets = candidates * math.perm(count, k-1)
        rows.append(f"- {desc}　{bets} 注 / ${bets * cfg['unit']}")
    if not rows:
        return []
    return ["", "**T-2 前瞻跟蹤｜各項獨立試算，未計入上面總額**", ""] + rows


def trial_lines(s, win, q, d, strong, cfg, counts, closed, n=None, nxt=None):
    if not cfg or not cfg.get("alerts"):
        return []
    if closed:
        return ["", "已停賣，試行提示已關閉。"]
    if not counts or any(x.get("point") in ("t2", "t5") for k in ("superseded", "win_superseded")
                         for x in s.get(k, [])):
        return ["", "賠率資料不齊或開跑時間有變，跳過。"]
    bankers = {}
    recs = tickets(win, q, d, strong, cfg, bankers)
    if recs is None:
        return ["", "預測或佔比資料未齊，暫不出注。"]
    if not recs:
        return ["", "**本場無符合條件組合，跳過。**"]
    out = ["", "**T-2 試行投注提示（歷史樣本有限）**", ""]
    for pool, name in (("Q", "連贏"), ("P", "位置"), ("W", "獨贏")):
        choices = []
        for key, tags in recs.items():
            if key[0] == pool:
                desc = "–".join(key[1:]) if pool == "Q" else _cell(_label(s, key[1]))
                choices.append(desc + " (" + "/".join(tags) + ")")
        if choices:
            out.append(f"- **{name}**　" + "、".join(choices) + f"　共 {len(choices)} 注")
    unit = cfg["unit"]
    out += ["", f"重複組合只計一次。按每注 ${unit} 試算，{len(recs)} 注共 ${unit*len(recs)}。"
            "單T、四連環暫不選。只供參考，落注前核對退馬及停售狀態。"]
    return out + tracking_lines(n, s, nxt, win, bankers, cfg)


def support(win, pairs, cfg):
    """Count only complete same-field snapshots, with strict pair < W1 * W2 / 2."""
    if not cfg or not win or len(pairs) != len(win) * (len(win) - 1) // 2:
        return {}
    counts = {h: [0, 0] for h in win}
    for key, price in pairs.items():
        a, _, b = key.partition("-")
        if a not in win or b not in win or a == b or not price or price <= 0:
            return {}
        if price <= cfg["cap"]:
            for h in (a, b):
                counts[h][1] += 1
                counts[h][0] += int(price < win[a] * win[b] / 2)
    return counts


def pool_support_lines(s, cfg, order, double_flags):
    if not cfg or not cfg.get("pool_support_watch"):
        return []
    title = POOL_WATCH_TITLE
    result = pool_support.compare(s, cfg["pool_support_watch"])
    cut = s.get("pair_cutoff") or {}
    archived = pool_support.timestamp(cut.get("observed_at"))
    if archived:
        pools = "／".join(label for k, label in (("WIN", "獨贏"), ("QIN", "連贏"), ("QPL", "位置Q")) if k in cut)
        cutoff_note = f"截止前實收 {archived:%H:%M:%S} HKT · {pools}，保留作前瞻驗證。"
    else:
        cutoff_note = "未存到截止前同步盤。"
    if not result:
        return ["", title + "　無有效訊號｜獨贏快照不足、過舊或出馬有變", cutoff_note]
    available = result["available"]
    labels = {"QIN": "連贏", "QPL": "位置Q"}
    status = "、".join(labels[pool] + ("可比" if ok else "資料不足") for pool, ok in available.items())
    out = ["", title + "　無已驗證訊號｜" + status, cutoff_note]
    lag = (result["latest_read"] - result["cutoff"]).total_seconds()
    if lag > 0:
        out.append(f"最後一池在預定 T-2 後 {lag:.2f} 秒取得，以下只作名義 T-2 觀察。")
    signals = result["signals"]
    if not signals:
        if any(available.values()):
            out.append("舊觀察門檻亦無匹配馬。")
        return out
    out += ["", "| 馬匹 | 獨贏 T-2／兩窗變幅 | 連贏佔比與縮價配搭 | 位置Q佔比與縮價配搭 | 孖寶支持 | 觸發與持續性 |",
            "|---|---|---|---|---|---|"]
    early_double = s.get("windrop_dbl_first")
    early_flags = set(_flagged(early_double)) if _ok(early_double) else set()

    def describe(detail):
        if not detail:
            return "資料不足"
        a, b, c = detail["shares"]
        first, second, total = detail["pair_drops"]
        return f"{a:.1f}→{b:.1f}→{c:.1f}%（{c-a:+.2f} 百分點；縮價 {first}/{total}→{second}/{total}）"

    for horse in order:
        if horse not in signals:
            continue
        details = result["evidence"][horse]
        prices = [s["win_points"][point]["odds"][horse] for point in pool_support.POINTS]
        early, late = (100 * (1 - a / b) for a, b in ((prices[1], prices[0]), (prices[2], prices[1])))
        odds = f"{prices[2]:g}／{early:+.1f}%、{late:+.1f}%（正為縮價）"
        hits = []
        for pool, (a, b, c) in signals[horse].items():
            duration = "持續" if c >= b else f"回吐 {100 * (1-c/b):.1f}%"
            hits.append(f"{labels[pool]}先升 {100*(b/a-1):+.1f}%、{duration}")
        tags = []
        if horse in early_flags:
            tags.append("早段有標")
        if horse in double_flags:
            tags.append("T-2 有標")
        double = "／".join(tags) or ("未標" if _ok(early_double) or _ok(s.get("windrop_dbl_t2")) else "資料不足")
        out.append(f"| {_cell(_label(s, horse))} | {odds} | {describe(details.get('QIN'))} | "
                   f"{describe(details.get('QPL'))} | {double} | {'；'.join(hits)} |")
    return out


def focus(n, s, cfg, nxt=None):
    if s.get("void"):
        return [f"### R{n}　取消"]
    wp, qp = s.get("win_points") or {}, s.get("points") or {}
    point = next((t for t in ("t2", "t3", "t5", "t10") if (wp.get(t) or {}).get("odds")), None)
    if not point:
        return []
    win = wp[point]["odds"]
    if not all(isinstance(v, (float, int)) and v > 0 for v in win.values()):
        return []
    counts = support(win, (qp.get(point) or {}).get("odds") or {}, cfg)
    q = s.get("windrop_" + point)
    dp = {"t3": "t5"}.get(point, point)
    d = s.get("windrop_dbl_" + dp)
    df = set(_flagged(d)) if _ok(d) else set()
    qf = set(_flagged(q)) if _ok(q) else set()
    soft = set(q.get("qin_no_fly") or []) if _ok(q) else set()
    strong = {h for h, (hits, total) in counts.items()
              if total >= cfg["min_pairs"] and hits * 100 >= total * cfg["min_pct"]}
    order = sorted(win, key=lambda h: (win[h], int(h)))
    fields = [set(wp[t]["odds"]) for t in ("t5", "t3", "t2", "t1")
              if (wp.get(t) or {}).get("odds")]
    changed = any(field != set(win) for field in fields)
    dual = strong & df if point == "t2" and not changed else set()
    def names(group):
        return "、".join(_cell(_label(s, h)) for h in order if h in group) or "—"

    def time(t):
        return "T-" + t[1:]

    closed = s.get("close") or s.get("start") or wp.get("after_start")
    title = "已停賣" if closed else "賽前快照"
    dbl_time = time(dp) if _ok(d) else ("首場不適用" if n == 1 else "未有")
    out = [f"### R{n}　{_hhmm(s.get('post'))}　{title} · {time(point)}", "",
           f"孖寶 {dbl_time}　｜　連贏 {time(point) if counts else '未能計算'}"]
    if changed:
        return out + ["", "**出賽名單有變，暫停本場篩選。請核對最新排位及賠率。**"]
    if not cfg:
        out += ["", "未載入篩選設定，暫只列原有預測。"]
    if point == "t2":
        out += trial_lines(s, win, q, d, strong, cfg, counts, closed, n, nxt)
        out += pool_support_lines(s, cfg, order, df)
    if point == "t10":
        out += ["", "早段試驗，只供觀察。"]
    if point == "t2" and counts and _ok(d):
        out += ["", "**落飛雙訊號**　" + names(dual)]
    out += ["", "**孖寶標出**　" + (names(df) if _ok(d) else dbl_time),
            "", "**連贏強蝕**　" + (names(strong) if counts else "資料不足")]
    if cfg and point != "t10" and counts:
        mid = {h for h in strong if cfg["lower"] <= win[h] < cfg["upper"]}
        hot = {h for h in win if win[h] < cfg["lower"]}
        out += ["", "**頭馬觀察**　" + names(mid),
                "", "**位置觀察**　" + names(hot & (strong | qf)),
                "", "**熱門保留**　" + names(hot - strong - qf)]
    out += ["", "| 馬匹 | 獨贏 | 蝕水／組合 | 訊號 |", "|---|---:|---:|---|"]
    for h in sorted(order, key=lambda h: (h not in dual, h not in df, h not in strong)):
        hits, total = counts.get(h, (0, 0))
        ratio = f"{hits}/{total} · {hits / total:.0%}" if total else "—"
        tags = [tag for tag, group in (("孖", df), ("強", strong), ("連", qf), ("偏弱", soft)) if h in group]
        out.append(f"| {_cell(_label(s, h))} | {win[h]:g} | {ratio} | {' '.join(tags) or '—'} |")
    return out



LEGEND = [
    "孖、連、合分別代表孖寶、連贏、合併模型預計獨贏再跌至少 5%。偏弱代表連贏佔比低過獨贏佔比超過 1 個百分點，仍保留熱門馬。",
    "",
    "明細按最新可用預測列出。T-1 屬試驗，唔會改寫上面嘅 T-2 判斷。冷代表 20 倍或以上兼連贏組合跌幅排前三。🔺 代表有飛兼佔比逐步升，⬆ 代表逐步升，⬇ 代表由 T-5 跌至少 5%。",
    "",
    "孖寶 edge 係首張獨贏相對孖寶推算價嘅差距。賽後欄用停賣時報價，正數代表落飛。預測百分比只講賠率變動，未經獨立驗證。",
]


def forward_section(day, state, cfg):
    enabled = (cfg or {}).get("forward_research_start")
    if not enabled or day < enabled:
        return []
    records = [(n, stage, r) for n, s in sorted(state.items(), reverse=True)
               for stage, r in sorted(s.get("forward_research", {}).items(), reverse=True)]
    header = [FORWARD_TITLE]
    if records:
        n, stage, most_recent = records[0]
        header.append(f"R{n} {stage}｜{most_recent['status']}｜共 {len(records)} 個已封存時點")
    header += ["", "**研究用途，尚未通過正式採用驗證。** A 用 T−3 截止前實收，B 用 T−2 截止前最後合格同步盤。C 是舊名義 T−2 對照。", ""]
    if not records:
        return header + ["未到合格封存時點。", ""]

    def received(meta):
        if not meta or not meta["received_at"]:
            return "缺盤"
        lag = meta['age_s']
        age = f"{lag:.1f}s" if lag is not None else "未知"
        return f"{meta['received_at'][11:23]}（源 {str(meta['source_at'])[11:23] or '未知'}，盤齡 {age}）"

    def move(info):
        if not info:
            return "缺可比盤"
        return "→".join(f"{w['pp']:+.2f}pp {w['fall_count']}/{w['compared']}組" for w in info["windows"])

    def dbl(info, hot=False):
        if not info:
            return "缺資料／不適用"
        value = info["hot_weighted_pct" if hot else "median_pct"]
        side = "未能判斷" if value is None else f"{'支持' if value > 0 else '未支持'} {value:+.1f}%"
        span = f"・兩窗相隔 {info['observed_span_s']:.0f}s" if "observed_span_s" in info else ""
        return f"{side}・蝕 {info['positive_count']}/{info['compared']}組{span}"

    out = header
    for index, (n, stage, record) in enumerate(records):
        s = state[n]
        core = ("t2_prediction", "windrop_t2", "windrop_dbl_t2", "windrop_combo_t2") if n > 1 else ("t2_prediction", "windrop_t2")
        old = [s[key] for key in core if s.get(key + "_published") and _ok(s.get(key))]
        flags = {str(h) for pred in old for h in (_flagged(pred) if "flagged" in pred else pred.get("top", []))}
        horses = [r for r in record["rows"] if r["types"]]
        negative = sum(r["status"] == "negative" for r in record["rows"])
        unavailable = sum(r["status"] == "unavailable" for r in record["rows"])
        tag = "PASS" if record["status"] == "PASS" else f"{len(horses)} 匹研究型態"
        out += [f"<details{' open' if index < 2 else ''}><summary>R{n} {stage} · {tag}</summary>", "",
                f"截止 {record['cutoff'][11:19]}，封存計算 {record['frozen_at'][11:23]} HKT。{negative} 匹未觸發，{unavailable} 匹因資料缺漏未能判斷。", ""]
        if record.get("signal_ready_at"):
            out += [f"截止前完成計算 {record['signal_ready_at'][11:23]} HKT。", ""]
        if record["issues"]:
            out += ["資料品質　" + "；".join(f"{k} {v}" for k, v in record["issues"].items()), ""]
        for point, info in record['timing'].items():
            pools = "｜".join(f"{key} {received(info['pools'][key])}" for key in ('WIN', 'QIN', 'QPL'))
            gap = info['source_skew_s']
            timing = "未知" if gap is None else f"{gap:.1f}s／實收差 {info['receipt_skew_s']:.1f}s"
            out.append(f"- {point}　{pools}｜源時差 {timing}")
        for side, label in (("incoming", "前關至本關"), ("outgoing", "本關至下關")):
            times = record["double_timing"][side]
            out.append(f"- 孖寶{label}　DBL {received(times['DBL'])}｜搭檔WIN {received(times['WIN'])}")
        if old:
            marks = sorted({str(pred.get("made_at") or "")[11:23] for pred in old} - {""})
            if marks:
                out.append(f"- 舊 T2 已存對照，生成 {'／'.join(marks)} HKT")
        if horses:
            out += ["", "| 馬匹 | WIN | 孖寶前腳／後腳 | 連贏 | 位置Q | 型態 | 現有 T2 後出的對照 |",
                    "|---|---:|---|---|---|---|---|"]
            for r in horses:
                h = r['horse']
                old_flag = "有標" if h in flags else "未標" if len(old) == len(core) else "待出／旗標未齊"
                labels = '；'.join(cross_pool_forward.LABELS[x] for x in r['types'])
                out.append(f"| {_cell(h + ' ' + r['name'])} | {r['win_odds']:g} | {dbl(r['dbl_leg1'])} ／ {dbl(r['dbl_leg2'], hot=True)} | "
                           f"{move(r['qin'])} | {move(r['qpl'])} | {labels} | {old_flag} |")
        link = f"{cross_pool_forward.VERSION}/race-{n:02}-{stage}.json"
        out += ["", f"[全部出馬及原始記錄]({link})", "", "</details>", ""]
    return out


def build_summary(day, venue, state, config=None):
    cfg = settings(config)
    sections = []
    cards = []
    for n in sorted(state, reverse=True):
        s = state[n]
        detail = _race_section(n, s)
        card = focus(n, s, cfg, state.get(n + 1))
        if card:
            cards.append((n, card))
        if detail:
            sections.append(detail)
    research = forward_section(day, state, cfg)
    if not sections and not cards and not any(s.get("forward_research") for s in state.values()):
        return ""
    lines = [f"# windrop 預測摘要　{day}　{venue}", ""]
    if cards:
        lines += cards[0][1] + [""]
        if cfg:
            lines += [f"強蝕只計 ≤{cfg['cap']} 倍連贏，至少 {cfg['min_pairs']} 組，蝕水 ≥{cfg['min_pct']}%。"
                      f"頭馬觀察取 {cfg['lower']} 至不足 {cfg['upper']} 倍強蝕馬。位置觀察取低於 {cfg['lower']} 倍兼連贏標出或強蝕嘅馬。", "",
                      "雙訊號只喺 T-2 同時有孖寶標出及連贏強蝕先成立。觀察名單未計馬匹往績，唔代表勝率或入位率。", ""]
        for n, card in cards[1:]:
            lines += [f"<details><summary>R{n} 賽前快照</summary>", ""] + card + ["", "</details>", ""]
    lines += research
    lines += ["## 今日標出總表", ""] + _overview(state) + ["", "## 圖例", ""] + LEGEND + ["", "## 逐場", ""]
    for section in sections:
        lines += [section, ""]
    return "\n".join(lines).rstrip() + "\n"
