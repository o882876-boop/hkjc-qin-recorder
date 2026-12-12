"""A readable per-race-day summary (markdown) of the windrop predictions: one file to open on GitHub (phone or desktop).

Pure functions, no I/O. `build_summary(day, venue, state)` takes the recorder state (race number -> race state with the stored
`windrop_*` predictions, `names`, `post`, `win_points`) and returns the markdown text, or "" when nothing has been predicted yet.
The quick view uses pre-race boards only. Detailed tables retain the original model outputs.
"""
STATE_TEXT = {"fly": "✅有飛", "tie": "➖打和", "no_fly": "佔比偏弱"}
QIN_KEYS = ("windrop_t1", "windrop_t2", "windrop_t3", "windrop_t5")
DBL_KEYS = ("windrop_dbl_t2", "windrop_dbl_t5", "windrop_dbl_first")
COMBO_KEYS = ("windrop_combo_t2", "windrop_combo_t5")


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
    return {k: data[k] for k in keys}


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


def focus(n, s, cfg):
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


def build_summary(day, venue, state, config=None):
    cfg = settings(config)
    sections = []
    cards = []
    for n in sorted(state, reverse=True):
        s = state[n]
        detail = _race_section(n, s)
        card = focus(n, s, cfg)
        if card:
            cards.append((n, card))
        if detail:
            sections.append(detail)
    if not sections and not cards:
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
    lines += ["## 今日標出總表", ""] + _overview(state) + ["", "## 圖例", ""] + LEGEND + ["", "## 逐場", ""]
    for section in sections:
        lines += [section, ""]
    return "\n".join(lines).rstrip() + "\n"
