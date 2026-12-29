"""Phone-readable colour table (SVG) of one race at T-10, T-5 or T-2: WIN against Double- and Quinella-implied prices.

Pure functions over the recorder's race state, no I/O. SVG renders with colour in the GitHub app and web file view.
Rows follow the system's predicted 落飛 ranking (chance of the WIN price shortening 10%+):
  T-10   windrop_dbl `first` (race 1 has no Double: windrop Quinella, unvalidated at T-10)
  T-5/2  windrop_dbl (Double only), else the combined model, else windrop Quinella (race 1)
Choices measured on the 13 race days after the fit (research/board/evaluate.py, races 2+): the Double-only order put
10%+ shorteners in its top three 66% of the time at T-2 (combined 62%); a rising Quinella share lifted the rate from 27%
to 46%, a rising Double share only to 30% (so it is not highlighted); the Double edge at the current price (36%) is far
weaker than the edge at `first`, which is the edge shown.
Display only: nothing here feeds a prediction or a stored record.
"""
from xml.sax.saxutils import escape

import windrop

POINTS = ("t10", "t5", "t2")
LABEL = {"t10": "T-10", "t5": "T-5", "t2": "T-2"}
RISE_PP, RISE_RELATIVE = 0.003, 1.03          # a share "rose": +0.3 percentage points and +3% of itself
PRICE_BAND, STRONG_BAND = 0.05, 0.20          # implied price this far from WIN is coloured / bold
BG, LINE, TEXT, MUTED = "#10151d", "#252d3a", "#dfe5ee", "#8b97a8"
GREEN, RED, BOTH, RISE, TOP = "#6fcf7c", "#ef7b74", "#2f7d3a", "#e0a100", "#4f9cf9"
COLUMNS = (("號", 34), ("馬名", 122), ("落飛預測", 76), ("獨贏", 52), ("實際落飛", 72), ("孖寶賠", 66),
           ("早段edge", 72), ("孖寶佔%", 74), ("連贏賠", 64), ("連贏佔%", 74), ("獨贏佔%", 64))
COMPACT = {"號": 28, "馬名": 92, "落飛預測": 62, "獨贏": 44, "實際落飛": 62, "早段edge": 62, "連贏佔%": 66}     # phone widths
FAMILY = {"windrop": "windrop_", "windrop_combined": "windrop_combo_", "windrop_dbl": "windrop_dbl_"}


def state_from_record(record, double=None):
    """A stored qin-history record (plus its dbl-history record) in the recorder's race-state layout."""
    state = {"points": record.get("points") or {}, "win_points": record.get("win_points") or {}, "dbl": double or {}}
    for key, prefix in FAMILY.items():
        for point, value in (record.get(key) or {}).items():
            state[prefix + point] = value
    return state


def _odds(state, field, point):
    return (((state or {}).get(field) or {}).get(point) or {}).get("odds") or {}


def _baseline(state, field, point):
    """(name, odds) of the first earlier board to measure the change from: T-10, else T-5."""
    for name in POINTS[:POINTS.index(point)]:
        if _odds(state, field, name):
            return name, _odds(state, field, name)
    return None, {}


def prediction(state, point):
    """(label, {horse: row}) of the model that orders the table, or (None, {})."""
    if point == "t10":
        sources = (("windrop_dbl_first", "孖寶早段"), ("windrop_t10", "連贏模型（T-10 未驗證）"))
    else:
        sources = ((f"windrop_dbl_{point}", "淨孖寶"), (f"windrop_combo_{point}", "合併（孖寶＋連贏）"),
                   (f"windrop_{point}", "連贏模型"))
    for key, label in sources:
        rows = (state.get(key) or {}).get("horses")
        if rows:
            return label, {r["horse"]: r for r in rows}
    return None, {}


def _double(prev, win, point):
    """({horse: implied price on the WIN board's overround}, {horse: share}, baseline name, {horse: earlier share})."""
    frozen = windrop.dbl_frozen(prev)
    leg1 = _odds(prev, "win_points", "after_start")
    if not frozen or not leg1:
        return {}, {}, None, {}

    def implied(board):
        raw = {h: v[1] for h, v in windrop.dbl_edges(win, leg1, board, list(win)).items()}
        if not raw:
            return {}, {}
        inverse = sum(1 / v for v in raw.values())
        scale = inverse / sum(1 / win[h] for h in raw)
        return {h: v * scale for h, v in raw.items()}, {h: (1 / v) / inverse for h, v in raw.items()}

    prices, shares = implied(frozen)
    points = (prev.get("dbl") or {}).get("points") or {}
    name = next((p for p in ("t10", "t5") if (points.get(p) or {}).get("odds")), None)
    return prices, shares, name, implied(points[name]["odds"])[1] if name else {}


def table(n, point, state, prev):
    """Rows and footnote facts for race n at `point`, or None while its boards are not in."""
    win = {h: o for h, o in _odds(state, "win_points", point).items() if o and o > 0}
    qin = _odds(state, "points", point)
    shares = windrop.qin_shares(qin)
    win = {h: o for h, o in win.items() if h in shares}
    if len(win) < 2:
        return None
    book = sum(1 / o for o in win.values())
    win_from, earlier_win = _baseline(state, "win_points", point)
    qin_from, earlier_qin = _baseline(state, "points", point)
    earlier_shares = windrop.qin_shares(earlier_qin)
    prices, dbl_shares, dbl_from, earlier_dbl = _double(prev, win, point)
    model, predicted = prediction(state, point)
    early = {r["horse"]: r.get("edge_pct") for r in (state.get("windrop_dbl_first") or {}).get("horses") or []}
    rows = []
    for h, w in win.items():
        p = predicted.get(h) or {}
        rows.append({"horse": h, "win": w, "chance": p.get("shorten_prob_10pct"), "flagged": bool(p.get("flagged")),
                     "was": earlier_win.get(h), "drop": (earlier_win[h] - w) / earlier_win[h] if earlier_win.get(h) else None,
                     "early_edge": early.get(h), "dbl": prices.get(h), "dbl_share": dbl_shares.get(h), "dbl_was": earlier_dbl.get(h),
                     "qin": 1 / (shares[h] * book), "qin_share": shares[h], "qin_was": earlier_shares.get(h),
                     "win_share": 1 / w / book})
    rows.sort(key=lambda r: (-(r["chance"] if r["chance"] is not None else -1), r["win"], int(r["horse"])))
    return {"rows": rows, "model": model, "win_from": win_from, "qin_from": qin_from, "dbl_from": dbl_from}


def rose(new, old):
    return new is not None and old is not None and new - old >= RISE_PP and new >= old * RISE_RELATIVE


def _colour(ratio):
    """(fill, bold) for an implied price divided by the WIN price."""
    if ratio is None:
        return TEXT, False
    fill = GREEN if ratio <= 1 - PRICE_BAND else RED if ratio >= 1 + PRICE_BAND else TEXT
    return fill, ratio <= 1 - STRONG_BAND or ratio >= 1 + STRONG_BAND


def render(n, point, state, prev, names, title_suffix="", compact=False):
    """SVG text, or None while the race has no boards for `point`."""
    data = table(n, point, state, prev)
    if data is None:
        return None
    columns = [(label, COMPACT[label]) for label, _ in COLUMNS if label in COMPACT] if compact else COLUMNS
    width = sum(w for _, w in columns) + 16
    head, row_h = 78, 42
    basis = f"實際落飛／連贏佔%比較：{LABEL.get(data['win_from'], '—')}起。"
    notes = ([f"排序：預測落飛（{data['model'] or '按獨贏'}）。★＝系統標出。",
              "黃底▲＝連贏佔比上升。早段edge正數＝孖寶撐。", basis, "只係觀察指標。"] if compact else [
        f"排序：系統預測落飛機會（縮短≥10%），模型：{data['model'] or '未有，按獨贏排'}。★＝系統標出。",
        "早段edge＝上一場啱停售時，孖寶暗示價對獨贏。正數＝孖寶撐。",
        "孖寶賠／連贏賠＝由該池資金反推嘅獨贏價。綠＝低過獨贏5%以上，紅＝高過5%，粗體＝差20%以上。",
        "馬名綠底＝兩池都低過獨贏。黃底▲＝連贏佔比上升（最少+0.3百分點兼升幅3%）。",
        basis + f"孖寶佔%：上一場{LABEL.get(data['dbl_from'], '—')}→停售。",
        "只係觀察指標，唔係贏面或投注建議。"])
    height = head + row_h * len(data["rows"]) + 18 * len(notes) + 16
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
           'font-family="-apple-system, \'Noto Sans TC\', \'PingFang HK\', sans-serif" font-size="14">',
           f'<rect width="{width}" height="{height}" fill="{BG}"/>']

    def text(x, y, value, fill=TEXT, bold=False, size=14, anchor="middle"):
        weight = ' font-weight="700"' if bold else ""
        out.append(f'<text x="{x:g}" y="{y:g}" fill="{fill}" font-size="{size}" text-anchor="{anchor}"{weight}>'
                   f"{escape(str(value))}</text>")

    def box(x, y, w, fill):
        out.append(f'<rect x="{x:g}" y="{y + 1:g}" width="{w - 2:g}" height="{row_h - 2}" fill="{fill}"/>')

    text(10, 26, f"第{n}場　{LABEL[point]}{title_suffix}", bold=True, size=18, anchor="start")
    index = {label: i for i, (label, _) in enumerate(columns)}
    lefts, x = [], 8
    for label, w in columns:
        lefts.append((x, w))
        text(x + w / 2, 62, label, MUTED, size=12)
        x += w
    for i, r in enumerate(data["rows"]):
        y = head + i * row_h
        out.append(f'<line x1="8" y1="{y}" x2="{width - 8}" y2="{y}" stroke="{LINE}"/>')

        def cell(column, value, sub=None, fill=TEXT, bold=False, back=None, sub_fill=MUTED):
            if column not in index:
                return
            left, w = lefts[index[column]]
            if back:
                box(left, y, w, back)
            text(left + w / 2, y + (19 if sub else 26), value, fill, bold)
            if sub:
                text(left + w / 2, y + 34, sub, sub_fill, size=11)

        def share(column, new, old, highlight):
            if new is None:
                return cell(column, "—")
            up = rose(new, old)
            sub = None if old is None else f"{'▲' if up else ''}由{100 * old:.1f}"
            on = up and highlight
            cell(column, f"{100 * new:.1f}%", sub, BG if on else TEXT, on, RISE if on else None, BG if on else MUTED)

        def price(column, implied):
            if implied is None:
                return cell(column, "—")
            fill, bold = _colour(implied / r["win"])
            cell(column, f"{implied:.1f}", fill=fill, bold=bold)

        both = r["qin"] < r["win"] and r["dbl"] is not None and r["dbl"] < r["win"]
        cell("號", r["horse"])
        cell("馬名", names.get(r["horse"], ""), fill="#ffffff" if both else TEXT, bold=both, back=BOTH if both else None)
        if r["chance"] is None:
            cell("落飛預測", "—")
        else:
            cell("落飛預測", f"{'★' if r['flagged'] else ''}{i + 1}", f"{100 * r['chance']:.0f}%",
                 TOP if r["flagged"] else TEXT, r["flagged"])
        cell("獨贏", f"{r['win']:g}", bold=True)
        if r["drop"] is None:
            cell("實際落飛", "—")
        else:
            cell("實際落飛", f"{100 * r['drop']:+.0f}%", f"由{r['was']:g}",
                 GREEN if r["drop"] > 0.005 else RED if r["drop"] < -0.005 else TEXT)
        price("孖寶賠", r["dbl"])
        edge = r["early_edge"]
        if edge is None:
            cell("早段edge", "—")
        else:
            cell("早段edge", f"{edge:+.0f}%", fill=GREEN if edge >= 5 else RED if edge <= -5 else TEXT, bold=abs(edge) >= 20)
        share("孖寶佔%", r["dbl_share"], r["dbl_was"], False)
        price("連贏賠", r["qin"])
        share("連贏佔%", r["qin_share"], r["qin_was"], True)
        cell("獨贏佔%", f"{100 * r['win_share']:.1f}%")
    foot = head + row_h * len(data["rows"])
    out.append(f'<line x1="8" y1="{foot}" x2="{width - 8}" y2="{foot}" stroke="{LINE}"/>')
    for i, note in enumerate(notes):
        text(10, foot + 22 + 18 * i, note, MUTED, size=12, anchor="start")
    out.append("</svg>")
    return "\n".join(out)


def scorecard(title, states, placings):
    """Markdown: how the board's top three did at each point. `states` {race: state}, `placings` {race: {horse: place}}."""
    total = {p: [0, 0, 0, 0, 0, 0] for p in POINTS}   # picks, shortened, picks with a result, placed, ▲ horses, ▲ shortened
    lines = []
    for n, state in sorted(states.items()):
        close = _odds(state, "win_points", "after_start")
        for point in POINTS:
            data = table(n, point, state, states.get(n - 1))
            if not data or not data["model"]:
                continue
            fell = {r["horse"]: (r["win"] - close[r["horse"]]) / r["win"] >= 0.10
                    for r in data["rows"] if close.get(r["horse"])}
            top = [r["horse"] for r in data["rows"] if r["horse"] in fell][:3]
            if len(top) < 3:
                continue
            placing, t = placings.get(n) or {}, total[point]
            placed = sum(placing.get(h, 99) <= 3 for h in top)
            rising = [r["horse"] for r in data["rows"] if r["horse"] in fell and rose(r["qin_share"], r["qin_was"])]
            t[0] += 3
            t[1] += sum(fell[h] for h in top)
            t[2] += 3 if placing else 0
            t[3] += placed
            t[4] += len(rising)
            t[5] += sum(fell[h] for h in rising)
            lines.append(f"| {n} | {LABEL[point]} | {'、'.join(top)} | {sum(fell[h] for h in top)}/3 | "
                         f"{f'{placed}/3' if placing else '未有賽果'} |")
    if not lines:
        return None
    ratio = lambda hit, n: f"{hit}/{n}（{100 * hit / n:.0f}%）" if n else "—"
    out = [f"# 落飛表成績　{title}", "", "落飛＝由該時間到收盤，獨贏縮短 10% 或以上。上名＝跑入前三。", "",
           "| 時間 | 頭三有落飛 | 頭三上名 | 連贏▲有落飛 |", "|---|---|---|---|"]
    out += [f"| {LABEL[p]} | {ratio(t[1], t[0])} | {ratio(t[3], t[2])} | {ratio(t[5], t[4])} |" for p, t in total.items()]
    out += ["", "| 場 | 時間 | 表上頭三 | 有落飛 | 上名 |", "|---|---|---|---|---|"] + lines
    return "\n".join(out) + "\n"
