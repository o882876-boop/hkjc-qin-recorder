"""Phone-readable colour table (SVG) of one race at T-10, T-5 or T-2: WIN against Double- and Quinella-implied prices.

Pure functions over the recorder's race state, no I/O. SVG renders with colour in the GitHub app and web file view.
Rows follow the system's predicted 落飛 ranking (chance of the WIN price shortening 10%+):
  T-10   windrop_dbl `first` (Double only; race 1 has no Double: windrop Quinella, unvalidated at T-10)
  T-5/2  windrop_dbl combined (Double edge + Quinella lead), else windrop Quinella (race 1)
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
           ("孖寶edge", 72), ("孖寶佔%", 74), ("連贏賠", 64), ("連贏佔%", 74), ("獨贏佔%", 64))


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
        sources = ((f"windrop_combo_{point}", "合併（孖寶＋連贏）"), (f"windrop_{point}", "連贏模型"))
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
    rows = []
    for h, w in win.items():
        p = predicted.get(h) or {}
        rows.append({"horse": h, "win": w, "chance": p.get("shorten_prob_10pct"), "flagged": bool(p.get("flagged")),
                     "was": earlier_win.get(h), "drop": (earlier_win[h] - w) / earlier_win[h] if earlier_win.get(h) else None,
                     "dbl": prices.get(h), "dbl_share": dbl_shares.get(h), "dbl_was": earlier_dbl.get(h),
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


def render(n, point, state, prev, names, title_suffix=""):
    """SVG text, or None while the race has no boards for `point`."""
    data = table(n, point, state, prev)
    if data is None:
        return None
    width = sum(w for _, w in COLUMNS) + 16
    head, row_h = 78, 42
    notes = [
        f"排序：系統預測落飛機會（縮短≥10%），模型：{data['model'] or '未有，按獨贏排'}。★＝系統標出。",
        "孖寶賠／連贏賠＝由該池資金反推嘅獨贏價。綠＝低過獨贏5%以上，紅＝高過5%，粗體＝差20%以上。",
        "馬名綠底＝兩池都低過獨贏。黃底▲＝佔比上升（最少+0.3百分點兼升幅3%）。",
        f"實際落飛／連贏佔%比較：{LABEL.get(data['win_from'], '—')}起。孖寶佔%：上一場{LABEL.get(data['dbl_from'], '—')}→停售。",
        "只係觀察指標，唔係贏面或投注建議。",
    ]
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
    lefts, x = [], 8
    for label, w in COLUMNS:
        lefts.append((x, w))
        text(x + w / 2, 62, label, MUTED, size=12)
        x += w
    for i, r in enumerate(data["rows"]):
        y = head + i * row_h
        out.append(f'<line x1="8" y1="{y}" x2="{width - 8}" y2="{y}" stroke="{LINE}"/>')

        def cell(column, value, sub=None, fill=TEXT, bold=False, back=None, sub_fill=MUTED):
            left, w = lefts[column]
            if back:
                box(left, y, w, back)
            text(left + w / 2, y + (19 if sub else 26), value, fill, bold)
            if sub:
                text(left + w / 2, y + 34, sub, sub_fill, size=11)

        def share(column, new, old):
            if new is None:
                return cell(column, "—")
            up = rose(new, old)
            sub = None if old is None else f"{'▲' if up else ''}由{100 * old:.1f}"
            cell(column, f"{100 * new:.1f}%", sub, BG if up else TEXT, up, RISE if up else None, BG if up else MUTED)

        def price(column, implied):
            if implied is None:
                return cell(column, "—")
            fill, bold = _colour(implied / r["win"])
            cell(column, f"{implied:.1f}", fill=fill, bold=bold)

        both = r["qin"] < r["win"] and r["dbl"] is not None and r["dbl"] < r["win"]
        cell(0, r["horse"])
        cell(1, names.get(r["horse"], ""), fill="#ffffff" if both else TEXT, bold=both, back=BOTH if both else None)
        if r["chance"] is None:
            cell(2, "—")
        else:
            cell(2, f"{'★' if r['flagged'] else ''}{i + 1}", f"{100 * r['chance']:.0f}%",
                 TOP if r["flagged"] else TEXT, r["flagged"])
        cell(3, f"{r['win']:g}", bold=True)
        if r["drop"] is None:
            cell(4, "—")
        else:
            cell(4, f"{100 * r['drop']:+.0f}%", f"由{r['was']:g}",
                 GREEN if r["drop"] > 0.005 else RED if r["drop"] < -0.005 else TEXT)
        price(5, r["dbl"])
        if r["dbl"] is None:
            cell(6, "—")
        else:
            fill, bold = _colour(r["dbl"] / r["win"])
            cell(6, f"{100 * (r['win'] / r['dbl'] - 1):+.0f}%", fill=fill, bold=bold)
        share(7, r["dbl_share"], r["dbl_was"])
        price(8, r["qin"])
        share(9, r["qin_share"], r["qin_was"])
        cell(10, f"{100 * r['win_share']:.1f}%")
    foot = head + row_h * len(data["rows"])
    out.append(f'<line x1="8" y1="{foot}" x2="{width - 8}" y2="{foot}" stroke="{LINE}"/>')
    for i, note in enumerate(notes):
        text(10, foot + 22 + 18 * i, note, MUTED, size=12, anchor="start")
    out.append("</svg>")
    return "\n".join(out)
