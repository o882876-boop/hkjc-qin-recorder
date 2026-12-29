"""Capture timestamped HKJC Quinella boards and publish per-race records privately.

Eight snapshots per race N (N >= 2):
  before_rollover  first poll after race N-1 stops selling (the off)
  after_rollover   2 min after race N-1 WIN payout (fallback: 10 min after result)
  t5, t3, t2, t1   5, 3, 2 and 1 min before race N's published post time
  t10              10 min before the post time (record-only, added 2026-11-28; no prediction uses it)
  after_start      first closed board after race N's off
Race 1 only has t10, t5, t3, t2, t1 and after_start.
"""
import base64
import gzip
import itertools
import json
import math
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import windrop  # noqa: E402  (pure functions, no I/O)
import windrop_summary  # noqa: E402
import momentum_summary  # noqa: E402
import cross_pool_forward  # noqa: E402
import odds_board  # noqa: E402
from pool_support import POINTS as PAIR_SUPPORT_POINTS  # noqa: E402

HK = ZoneInfo("Asia/Hong_Kong")
ENDPOINT = "https://info.cld.hkjc.com/graphql/base-get/"
# Both query strings are used verbatim: the HKJC endpoint only accepts whitelisted query shapes.
QUERY = "\n      query sp4e_racing_pmPool($date: String, $venueCode: String, $oddsTypes: [OddsType], $raceNo: Int) {\n          raceMeetings(date: $date, venueCode: $venueCode)\n          {\n            pmPools(oddsTypes: $oddsTypes, raceNo: $raceNo) {\n              id\n              status\n              sellStatus\n              oddsType\n              lastUpdateTime\n              oddsLastUpdateTime\n              guarantee\n              minTicketCost\n              name_en\n              name_ch\n              leg {\n                number\n                races\n              }\n              cWinSelections {\n                composite\n                name_ch\n                name_en\n                starters\n              }\n              oddsNodes {\n                combString\n                oddsValue\n                hotFavourite\n                oddsDropValue\n                bankerOdds {\n                  combString\n                  oddsValue\n                }\n              }\n            }\n          }\n      }\n\n"
GATE = "\n        \n        \n        query raceMeetings($date: String, $venueCode: String) {\n            timeOffset {\n              rc\n            }\n            activeMeetings : raceMeetings\n            {\n              id\n              venueCode\n              date\n              status\n              races {\n                no\n                postTime\n                status\n                wageringFieldSize\n              }\n              poolInvs: pmPools(oddsTypes: [WIN,PLA,QIN,QPL,CWA,CWB,CWC,IWN,FCT,TCE,TRI,FF,QTT,DBL,TBL,DT,TT,SixUP]) {\n                status\n              }\n            }\n            raceMeetings(date: $date, venueCode: $venueCode)\n            {\n              id\n              status\n              venueCode\n              date\n              totalNumberOfRace\n              currentNumberOfRace\n              dateOfWeek\n              meetingType\n              totalInvestment\n              country {\n                code\n                namech\n                nameen\n                seq\n              }\n              races {\n                ...raceFragment\n                runners {\n                    id\n                    no\n                    standbyNo\n                    status\n                    name_ch\n                    name_en\n                    horse {\n                      id\n                      code\n                    }\n                    color\n                    barrierDrawNumber\n                    handicapWeight\n                    currentWeight\n                    currentRating\n                    internationalRating\n                    gearInfo\n                    racingColorFileName\n                    allowance\n                    trainerPreference\n                    last6run\n                    saddleClothNo\n                    trumpCard\n                    priority\n                    finalPosition\n                    deadHeat\n                    winOdds\n                    jockey {\n                      code\n                      name_en\n                      name_ch\n                    }\n                    trainer {\n                      code\n                      name_en\n                      name_ch\n                    }\n                }\n              }\n              obSt: pmPools(oddsTypes: [WIN, PLA]) {\n                leg {\n                  races\n                }\n                oddsType\n                comingleStatus\n              }\n              poolInvs: pmPools(oddsTypes: [WIN,PLA,QIN,QPL,CWA,CWB,CWC,IWN,FCT,TCE,TRI,FF,QTT,DBL,TBL,DT,TT,SixUP]) {\n                id\n                leg {\n                  number\n                  races\n                }\n                status\n                sellStatus\n                oddsType\n                investment\n                mergedPoolId\n                lastUpdateTime\n              }\n              ...racingBlockFragment\n              pmPools(oddsTypes: []) {\n                id\n              }\n              jkcInstNo : foPools(oddsTypes: [JKC], filters: [\"top\"]) {\n                instNo\n              }\n              tncInstNo : foPools(oddsTypes: [TNC], filters: [\"top\"]) {\n                instNo\n              }\n            }\n        }\n    \nfragment raceFragment on Race {\n    id\n    no\n    status\n    raceName_en\n    raceName_ch\n    postTime\n    country_en\n    country_ch\n    distance\n    wageringFieldSize\n    go_en\n    go_ch\n    ratingType\n    raceTrack {\n      description_en\n      description_ch\n    }\n    raceCourse {\n      description_en\n      description_ch\n      displayCode\n    }\n    claCode\n    raceClass_en\n    raceClass_ch\n    judgeSigns {\n      value_en\n    }\n  }\nfragment racingBlockFragment on RaceMeeting {\n    jpEsts: pmPools(oddsTypes: [WIN,PLA,TCE,TRI,FF,QTT,DT,TT,SixUP], filters: [\"jackpot\", \"estimatedDividend\"]) {\n      leg {\n        number\n        races\n      }\n      oddsType\n      jackpot\n      estimatedDividend\n      mergedPoolId\n    }\n    poolInvs: pmPools(oddsTypes: [WIN,PLA,QIN,QPL,CWA,CWB,CWC,IWN,FCT,TCE,TRI,FF,QTT,DBL,TBL,DT,TT,SixUP]) {\n      id\n      leg {\n        races\n      }\n    }\n    penetrometerReadings(filters:[\"first\"]) {\n      reading\n      readingTime\n    }\n    hammerReadings(filters:[\"first\"]) {\n      reading\n      readingTime\n    }\n    changeHistories(filters:[\"top3\"]) {\n      type\n      time\n      raceNo\n      runnerNo\n      horseName_ch\n      horseName_en\n      jockeyName_ch\n      jockeyName_en\n      scratchHorseName_ch\n      scratchHorseName_en\n      handicapWeight\n      scrResvIndicator\n    }\n  }\n\n"
BASE_PRE_POST_MINUTES = {"t5": 5, "t3": 3, "t2": 2, "t1": 1}
# t10 (10 min before the post time) was added 2026-11-28 as a record-only point: no predictions use it, no history exists.
EXTRA_PRE_POST_MINUTES = {"t10": 10}
PRE_POST_MINUTES = {**BASE_PRE_POST_MINUTES, **EXTRA_PRE_POST_MINUTES}
BASE_OPEN_POINTS = ("before_rollover", "after_rollover", *BASE_PRE_POST_MINUTES)
OPEN_POINTS = (*BASE_OPEN_POINTS, *EXTRA_PRE_POST_MINUTES)
POINTS = (*OPEN_POINTS, "after_start")
# t2 -> after_start is kept explicitly: t1 sits between t2 and after_start, and the predictions/outcomes score against t2 -> after_start.
# t10 is not part of the adjacent chain, so every pre-existing interval (after_rollover -> t5, t1 -> after_start ...) is unchanged.
_BASE_ORDER = (*BASE_OPEN_POINTS, "after_start")
CHANGE_INTERVALS = (*zip(_BASE_ORDER, _BASE_ORDER[1:]), ("t3", "after_start"), ("t2", "after_start"),
                    ("t10", "t5"), ("t10", "after_start"))
# Double (DBL, 孖寶) pairs race N (leg 1) with race N+1 (leg 2) and closes at race N's off, so every
# point is anchored to race N. No rollover points: they only make sense for a pool that opens after a race.
DBL_POINTS = (*PRE_POST_MINUTES, "after_start")
_DBL_BASE_ORDER = (*BASE_PRE_POST_MINUTES, "after_start")
DBL_CHANGES = (*zip(_DBL_BASE_ORDER, _DBL_BASE_ORDER[1:]), ("t3", "after_start"), ("t2", "after_start"),
               ("t10", "t5"), ("t10", "after_start"))
DBL_LEAD = timedelta(minutes=11)            # only query the Double pool this long before a leg-1 post time
# Points measured back from the *observed* close, so they stay right however late HKJC runs the race:
# open boards are sampled continuously and the nearest ones to close-5/-3/-2 min are picked once the pool closes.
CLOSE_POINTS = {"c5": 5, "c3": 3, "c2": 2}
SAMPLE_EVERY = timedelta(seconds=20)        # keep an open board at most this often
SAMPLE_KEEP = timedelta(minutes=8)          # the rolling window only has to reach back past close-5 min
SAMPLE_TOLERANCE = timedelta(seconds=30)    # a sample further than this from its target is not used
DBL_MAX_DELAY = timedelta(minutes=45)       # keep watching a delayed leg-1 race this long after its post time
# Status vocabulary taken from HKJC's own betting site code (bet.hkjc.com main bundle).
RACE_OFF = {"CLOSED", "RESULT"}             # race no longer selling: off / finished
RACE_RESULT = {"RESULT"}
RACE_VOID = {"VOIDED", "ABANDONED", "ABANDON", "ABANDON_PARTIAL", "CANCELLED", "VOID"}
RUNNER_OUT = {"SCRATCHED", "SCRATCHEDRESERVED", "STANDBY", "RESERVED"}
PAIR_CUTOFF_LOOKBACK = timedelta(seconds=25)  # retain an open, synchronized poll before scheduled T-2
WINDOW = timedelta(seconds=35)              # a snapshot may be taken up to 35 s after its target
FALLBACK_AGE = timedelta(seconds=60)        # max age of "last open board" used for after_start
EARLY_STOP = timedelta(minutes=2)           # stop-sell earlier than post-2min is a suspension
START_CONFIRM = timedelta(seconds=90)       # use stop-sell as the off if race status never says CLOSED
NO_RESULT_ANCHOR = timedelta(minutes=14)    # last-resort rollover anchor: previous off + 14 min
POLL = 8
SOFT_HANDOFF = timedelta(minutes=325)       # hand over to the queued run at a quiet moment
HARD_HANDOFF = timedelta(minutes=342)       # job timeout is 358 min
TIME_KEYS = ("post", "close", "start", "paid", "finish", "first_seen", "last_open_at")
START_LEAD = timedelta(minutes=50)          # recording starts this long before the first post time
WAIT_LIMIT = timedelta(minutes=300)         # a job that is only waiting for the meeting passes the wait on after this
FRESH_RUN_AFTER = timedelta(minutes=30)     # after waiting longer than this, record in a fresh job (full time budget)


CLOCK_OFFSET = timedelta(0)                 # only non-zero in rehearsal mode


def now():
    return datetime.now(HK) + CLOCK_OFFSET


def log(message):
    print(f"{now():%H:%M:%S} {message}", flush=True)


def stamp(value):
    try:
        result = datetime.fromisoformat(value)
        return result if result.tzinfo else None
    except (ValueError, TypeError):
        return None


def upper(value):
    return str(value or "").upper()


def request(url, headers, data=None, method=None, timeout=10):
    with urlopen(Request(url, headers=headers, data=data, method=method), timeout=timeout) as response:
        raw = response.read()
    if not raw:
        return None
    return json.loads(gzip.decompress(raw) if raw.startswith(b"\x1f\x8b") else raw)


def compact(query):
    tokens = re.findall(r'"(?:\\.|[^"\\])*"|[_A-Za-z][_0-9A-Za-z]*|\\.\\.\\.|[^\\s,]', query)
    return "".join((" " if i and tokens[i-1][-1].isalnum() and token[0].isalnum() else "") + token
                   for i, token in enumerate(tokens))


def hkjc(query, args):
    url = ENDPOINT + "?" + urlencode({"query": compact(query),
                                      "variables": json.dumps(args, sort_keys=True, separators=(",", ":"))})
    payload = request(url, {"User-Agent": "Mozilla/5.0", "Origin": "https://bet.hkjc.com",
                            "Referer": "https://bet.hkjc.com/", "Content-Type": "application/json"}, timeout=8)
    if not isinstance(payload, dict) or payload.get("errors"):
        raise ValueError("HKJC query rejected")
    return payload["data"]


def calendar(day):
    """Today's local meetings. HKJC ignores the date argument and serves the active meeting."""
    return [m for m in (hkjc(GATE, {"date": None, "venueCode": None})["raceMeetings"] or [])
            if m.get("date") == day and m.get("venueCode") in ("ST", "HV")
            and str(m.get("id", "")).startswith("MTG_" + day.replace("-", "") + "_")]


def odds_pools(day, venue, kinds=("QIN", "WIN")):
    return hkjc(QUERY, {"date": day, "venueCode": venue, "raceNo": None,
                        "oddsTypes": list(kinds)})["raceMeetings"] or []


def expected_runners(race):
    numbers = set()
    for runner in race.get("runners") or []:
        if upper(runner.get("status")) in RUNNER_OUT or runner.get("standbyNo"):
            continue
        try:
            numbers.add(int(runner["no"]))
        except (KeyError, TypeError, ValueError):
            continue
    return numbers


def board(pool, race, captured):
    """A complete Quinella board, or None. Scratched horses ("SCR" odds) are left out."""
    nodes = {}
    for node in pool.get("oddsNodes") or []:
        pair = re.fullmatch(r"(\d{1,2})\s*[-,+/]\s*(\d{1,2})", str(node.get("combString")))
        if not pair:
            continue
        horses = sorted(map(int, pair.groups()))
        try:
            price = float(node.get("oddsValue"))
        except (ValueError, TypeError):
            continue
        if horses[0] <= 0 or horses[0] == horses[1] or not math.isfinite(price) or price <= 0:
            continue
        key = tuple(horses)
        if key in nodes:
            return None
        nodes[key] = price
    runners = sorted(set(itertools.chain.from_iterable(nodes)))
    if len(runners) < 2 or len(nodes) != math.comb(len(runners), 2):
        return None
    expected = expected_runners(race)
    return {"observed_at": pool.get("_received_at") or captured.isoformat(), "source_odds_at": pool.get("oddsLastUpdateTime"),
            "sell_status": pool.get("sellStatus"), "pool_status": pool.get("status"),
            "runners_on_board": runners,
            "field_check": "matches_declared_runners" if not expected or set(runners) == expected
            else f"declared_runners={sorted(expected)}",
            "odds": {f"{a}-{b}": price for (a, b), price in sorted(nodes.items())}}


def win_board(pool, race, captured):
    """Return single-runner WIN prices when the full active field is available."""
    if settled(pool):
        return None
    odds = {}
    for node in pool.get("oddsNodes") or []:
        runner = re.fullmatch(r"\d{1,2}", str(node.get("combString")).strip())
        if not runner:
            continue
        try:
            price = float(node.get("oddsValue"))
        except (ValueError, TypeError):
            continue
        number = int(runner.group())
        if number <= 0 or not math.isfinite(price) or price <= 0:
            continue
        key = str(number)
        if key in odds:
            return None
        odds[key] = price
    runners = set(map(int, odds))
    expected = expected_runners(race)
    if len(runners) < 2 or (expected and runners != expected):
        return None
    if not expected and str(race.get("wageringFieldSize", "")).isdigit() \
            and len(runners) != int(race["wageringFieldSize"]):
        return None
    return {"observed_at": captured.isoformat(), "source_odds_at": pool.get("oddsLastUpdateTime"),
            "sell_status": pool.get("sellStatus"), "pool_status": pool.get("status"),
            "runners_on_board": sorted(runners), "odds": odds}


def dbl_board(pool, race1, race2, captured):
    """A complete Double board (leg-1 horse, leg-2 horse), or None. Order is never inferred or sorted."""
    def numbers(text):
        text = str(text)
        return [int(x) for x in re.findall(r"\d+", text)] if re.fullmatch(r"\d{1,2}(?:\s*[-,+/]\s*\d{1,2})?", text.strip()) else []

    nodes = {}

    def add(pair, value):
        """False when the notation is ambiguous or duplicated; scratched/capped quotes are skipped."""
        if len(pair) != 2 or pair[0] <= 0 or pair[1] <= 0 or tuple(pair) in nodes:
            return False
        try:
            price = float(value)
        except (ValueError, TypeError):
            return True
        if math.isfinite(price) and price > 0:
            nodes[tuple(pair)] = price
        return True

    for node in pool.get("oddsNodes") or []:
        first = numbers(node.get("combString", ""))
        if node.get("bankerOdds"):           # banker (leg 1) / partner (leg 2) grid
            if len(first) != 1:
                return None
            for child in node["bankerOdds"]:
                second = numbers(child.get("combString", ""))
                pair = first + second if len(second) == 1 else second
                if len(pair) != 2 or pair[0] != first[0] or not add(pair, child.get("oddsValue")):
                    return None
        elif not add(first, node.get("oddsValue")):
            return None
    leg1 = sorted({a for a, _ in nodes})
    leg2 = sorted({b for _, b in nodes})
    if not leg1 or not leg2 or len(nodes) != len(leg1) * len(leg2):
        return None
    expected1, expected2 = expected_runners(race1), expected_runners(race2)
    matches = (not expected1 or set(leg1) == expected1) and (not expected2 or set(leg2) == expected2)
    return {"observed_at": captured.isoformat(), "source_odds_at": pool.get("oddsLastUpdateTime"),
            "sell_status": pool.get("sellStatus"), "pool_status": pool.get("status"),
            "leg1_runners": leg1, "leg2_runners": leg2,
            "field_check": "matches_declared_runners" if matches
            else f"declared_leg1={sorted(expected1)} declared_leg2={sorted(expected2)}",
            "odds": {f"{a}-{b}": price for (a, b), price in sorted(nodes.items())}}


def dbl_pools_by_race(meeting_id, pmpools):
    """{leg-1 race number: Double pool} for pools whose identity and legs both match."""
    result = {}
    for pool in pmpools or []:
        legs = (pool.get("leg") or {}).get("races") or []
        try:
            legs = [int(x) for x in legs]
        except (TypeError, ValueError):
            continue
        if pool.get("oddsType") == "DBL" and len(legs) == 2 and legs[1] == legs[0] + 1 \
                and pool.get("id") == f"{meeting_id}DBL{legs[0]}":
            result[legs[0]] = pool
    return result


def final_open(board, at, cutoff):
    """The last board seen while the pool was still selling, and how long before the close it was taken.

    The T-5/T-3/T-2 points follow the published post time, but HKJC often runs a race minutes late, so
    this is the point that is always closest to the real off whatever the delay.
    """
    at = stamp(at) if isinstance(at, str) else at
    if not board or not at:
        return None
    gap = round((cutoff - at).total_seconds()) if cutoff else None
    return {**board, "seconds_before_close": gap}


def add_final_open(rows, key, final, price_of):
    """Attach the final open price and the drop from T-3 to every row (rows keep their old fields)."""
    for row in rows:
        price = price_of(final, row[key]) if final else None
        t3 = row["odds"].get("t3")
        row["final_open_odds"] = price
        row["final_drop_pct_from_t3"] = round(100 * (t3 - price) / t3, 2) if t3 and price else None


def sample(holder, kind, board, captured):
    """Keep a rolling window of open boards: at most one per SAMPLE_EVERY, nothing older than SAMPLE_KEEP."""
    ring = holder.setdefault("ring", {}).setdefault(kind, [])
    if ring and captured - stamp(ring[-1]["observed_at"]) < SAMPLE_EVERY:
        return
    ring.append(board)
    while ring and captured - stamp(ring[0]["observed_at"]) > SAMPLE_KEEP:
        ring.pop(0)


def close_points(ring, close):
    """({c5, c3, c2: board or None}, {name: reason}) measured back from the observed close."""
    points, missing = {}, {}
    for name, minutes in CLOSE_POINTS.items():
        target = close - timedelta(minutes=minutes) if close else None
        best = min(ring or [], key=lambda b: abs(stamp(b["observed_at"]) - target), default=None) if target else None
        if best is not None and abs(stamp(best["observed_at"]) - target) <= SAMPLE_TOLERANCE:
            points[name] = {**best, "target_at": target.isoformat(), "basis": "sample_relative_to_observed_close",
                            "offset_seconds": round((stamp(best["observed_at"]) - target).total_seconds())}
        else:
            points[name] = None
            missing[name] = ("close_not_observed" if not close else
                             "no_open_board_sample_near_target" if ring else "no_open_board_samples")
    return points, missing


def add_close_points(rows, key, points):
    """Attach close-relative prices and their drops to rows (existing row fields are unchanged)."""
    for row in rows:
        prices = {name: (p["odds"].get(row[key]) if p else None) for name, p in points.items()}
        row["close_odds"] = prices
        row["close_drop_pct"] = {f"{a}_to_{b}": round(100 * (prices[a] - prices[b]) / prices[a], 2)
                                 if prices[a] and prices[b] else None
                                 for a, b in (("c5", "c3"), ("c3", "c2"))}


def extras(rows, key, final_args, ring, close):
    """final_open and the close-relative points for one pool, isolated: a bug here must never stop the
    record (and the existing fields) from being written, so it only blanks the new fields with a reason."""
    final, points, missing = None, {name: None for name in CLOSE_POINTS}, {}
    try:
        final = final_open(*final_args)
        add_final_open(rows, key, final, lambda f, k: f["odds"].get(k))
    except Exception as error:  # noqa: BLE001
        final = None
        log(f"final_open skipped ({type(error).__name__})")
    try:
        points, missing = close_points(ring, close)
        add_close_points(rows, key, points)
    except Exception as error:  # noqa: BLE001
        points, missing = {name: None for name in CLOSE_POINTS}, {name: f"error_{type(error).__name__}" for name in CLOSE_POINTS}
        log(f"close points skipped ({type(error).__name__})")
    return final, points, missing


# ---- t2 prediction: which horses keep shortening between t2 and the close ----
PREDICT_MODEL = "momentum_v1"
PREDICT_TOP = 3
PREDICT_WIN_WAIT = timedelta(seconds=60)    # use Quinella alone if the WIN t2 board has not arrived this long after


def qin_horse_drops(early, late):
    """{horse: mean % drop of its Quinella combinations between two boards}; needs 5+ comparable combinations."""
    per = {}
    for pair, a in (early or {}).get("odds", {}).items():
        b = ((late or {}).get("odds") or {}).get(pair)
        if a and b:
            for horse in pair.split("-"):
                per.setdefault(horse, []).append(100 * (a - b) / a)
    return {h: sum(v) / len(v) for h, v in per.items() if len(v) >= 5}


def win_horse_drops(early, late):
    out = {}
    for horse, a in (early or {}).get("odds", {}).items():
        b = ((late or {}).get("odds") or {}).get(horse)
        if a and b:
            out[horse] = 100 * (a - b) / a
    return out


def zscores(values, keys):
    xs = [values[k] for k in keys]
    mean = sum(xs) / len(xs)
    sd = (sum((x - mean) ** 2 for x in xs) / len(xs)) ** 0.5 or 1.0
    return {k: (values[k] - mean) / sd for k in keys}


DBL_FIRST_WAIT = timedelta(minutes=10)         # windrop_dbl `first`: wait this long for race N-1's closed WIN board and Double
PREDICT_POINTS = {"t3": ("t5",), "t2": ("t5", "t3")}      # prediction point -> earlier boards usable as the reference


def predict_at(s, point, use_win=True):
    """Rank horses by how strongly their price was already shortening up to `point` (t3 or t2).

    Momentum: mean Quinella-combination drop and WIN drop from an earlier board to `point`, z-scored and added.
    Back-tests (Sha Tin 2026-11-14 and Happy Valley 2026-11-11): the horses that had shortened most tended to keep
    shortening until the close. t5->t3 over 15 races: rank correlation +0.30, 14 of 15 races positive, 17 of 45 top-3
    picks against about 10.7 by chance; t2 over 7 races: +0.4, 11 of 21 against about 4.6. Exploratory, two meetings.
    """
    pts, wpts = s.get("points") or {}, s.get("win_points") or {}
    ref = next((r for r in PREDICT_POINTS[point] if pts.get(r)), None)
    if not ref or not pts.get(point):
        return {"model": PREDICT_MODEL, "at_point": point, "error": f"need_{point}_and_an_earlier_board"}
    q = qin_horse_drops(pts[ref], pts[point])
    w = win_horse_drops(wpts.get(ref), wpts.get(point)) if use_win else {}
    horses = sorted((h for h in q if (h in w or not w)), key=int)
    if len(horses) < 4:
        return {"model": PREDICT_MODEL, "at_point": point, "error": "too_few_comparable_horses"}
    zq = zscores(q, horses)
    zw = zscores(w, horses) if w else {h: 0.0 for h in horses}
    score = {h: zq[h] + zw[h] for h in horses}
    order = sorted(horses, key=lambda h: -score[h])
    win_odds = (wpts.get(point) or {}).get("odds", {})
    return {"model": PREDICT_MODEL, "at_point": point, "reference_point": ref,
            "inputs": ["QIN", "WIN"] if w else ["QIN"],
            "made_at": pts[point]["observed_at"], "target_at": pts[point].get("target_at"),
            "note": f"{point} follows the published post time; if the race runs late this predicts the move over a longer period",
            "top": order[:PREDICT_TOP],
            "horses": [{"horse": h, "score": round(score[h], 3), f"qin_drop_pct_ref_to_{point}": round(q[h], 2),
                        f"win_drop_pct_ref_to_{point}": round(w[h], 2) if h in w else None,
                        f"win_odds_{point}": win_odds.get(h)} for h in order]}


def predict_t2(s, use_win=True):
    return predict_at(s, "t2", use_win)


def predict_outcome(pred, pts, wpts):
    """Compare a stored prediction with what the horses really did from its point to after_start."""
    if not pred or not pred.get("horses"):
        return None
    point = pred.get("at_point", "t2")
    if not (pts or {}).get("after_start"):
        return {"missing": "no_after_start"}
    horses = [h["horse"] for h in pred["horses"]]
    q = qin_horse_drops(pts[point], pts["after_start"])
    w = win_horse_drops((wpts or {}).get(point), (wpts or {}).get("after_start"))
    out = {f"qin_drop_pct_{point}_to_after_start": {h: round(q[h], 2) for h in horses if h in q},
           f"win_drop_pct_{point}_to_after_start": {h: round(w[h], 2) for h in horses if h in w}}
    for name, actual in (("qin", q), ("win", w)):
        common = [h for h in horses if h in actual]
        if len(common) >= PREDICT_TOP:
            real = sorted(common, key=lambda h: -actual[h])[:PREDICT_TOP]
            out[f"{name}_actual_top"] = real
            out[f"{name}_top_hits"] = len(set(pred["top"]) & set(real))
            out[f"{name}_chance_hits"] = round(PREDICT_TOP * PREDICT_TOP / len(common), 2)
    return out


def pool_open(pool):
    return upper(pool.get("sellStatus")) == "START_SELL" and not settled(pool)


def settled(pool):
    status = upper(pool.get("status"))
    return status == "PAYOUT" or "REFUND" in status


def pools_by_race(meeting_id, pmpools):
    result = {}
    for pool in pmpools or []:
        legs = (pool.get("leg") or {}).get("races") or []
        kind = pool.get("oddsType")
        if len(legs) != 1 or kind not in ("QIN", "WIN", "QPL"):
            continue
        number = int(legs[0])
        if pool.get("id") == f"{meeting_id}{kind}{number}":
            result[number, kind] = pool
    return result


POOL_TYPES = ("WIN", "PLA", "QIN", "QPL", "DBL")
QIN_POOL_TYPES = ("WIN", "PLA", "QIN", "QPL")     # single-race pools attached to every race board point


def pool_investments(meeting):
    """{race: {oddsType: {"investment": int, "updated_at": str}}} from the meeting's pool list (HKJC pool totals in HK$).

    A Double is stored under its leg-1 race, the race its record is anchored to. Pools without a usable total are left out."""
    out = {}
    for pool in (meeting or {}).get("poolInvs") or []:
        kind = pool.get("oddsType")
        races = (pool.get("leg") or {}).get("races") or []
        if kind not in POOL_TYPES or not races:
            continue
        try:
            money = int(str(pool.get("investment")).strip())
        except (ValueError, TypeError):
            continue
        if money < 0:
            continue
        out.setdefault(int(races[0]), {}).setdefault(kind, {"investment": money, "updated_at": pool.get("lastUpdateTime") or None})
    return out


class Recorder:
    def __init__(self, state=None):
        self.state = state or {}
        self.research_jobs = {}
        self.research_executor = None
        self.board_jobs = {}                # colour tables being uploaded, {(race, point): (future, horse count)}
        self.board_executor = None
        self.board_latest = None            # (post time, point order) of the table now in boards/latest.svg
        self.dbl_archived = set()           # leg-1 races whose Double record is already stored
        self.pool_inv = {}                  # latest pool totals from the meeting list, {race: {type: {...}}}

    def pool_tag(self, n, kinds):
        """{"pools": {...}} for race n (only the requested pool types that HKJC reported), or {} when none."""
        got = {k: v for k, v in (self.pool_inv.get(n) or {}).items() if k in kinds}
        return {"pools": got} if got else {}

    # ---- persistence for hand-over between runs ----
    def dump(self):
        out = {}
        for n, s in self.state.items():
            s = dict(s)
            for key in TIME_KEYS:
                if isinstance(s.get(key), datetime):
                    s[key] = s[key].isoformat()
            s.pop("board", None)
            s.pop("targets", None)
            s.pop("ring", None)             # rolling samples are not worth carrying over a hand-over
            if "dbl" in s:
                s["dbl"] = {k: v for k, v in s["dbl"].items() if k != "ring"}
            out[str(n)] = s
        return out

    @classmethod
    def load(cls, data):
        state = {}
        for n, s in data.items():
            for key in TIME_KEYS:
                if isinstance(s.get(key), str):
                    s[key] = stamp(s[key])
            s["board"] = None
            state[int(n)] = s
        return cls(state)

    def observe(self, meeting, pmpools, captured, pair_cutoff=False, forward=False):
        """Update race state from one poll. Returns human-readable transition messages."""
        events = []
        self.pool_inv = pool_investments(meeting)
        pools = pools_by_race(meeting["id"], pmpools)
        races = sorted(meeting["races"], key=lambda race: int(race["no"]))
        for race in races:
            n = int(race["no"])
            s = self.state.setdefault(n, {"points": {}, "missing": {}, "superseded": [],
                                          "suspensions": [], "first_seen": captured})
            qin = pools.get((n, "QIN"), {})
            win = pools.get((n, "WIN"), {})
            post = stamp(race.get("postTime"))
            status = upper(race.get("status"))
            names = {str(r["no"]): r["name_ch"] for r in race.get("runners") or [] if r.get("no") is not None and r.get("name_ch")}
            if names:
                s["names"] = names
            if forward:
                s["research_field"] = [str(h) for h in sorted(expected_runners(race))]
                s["research_open"] = (status not in RACE_OFF | RACE_VOID and pool_open(win) and pool_open(qin))
            if post:
                if s.get("post") and post != s["post"]:
                    events.append(f"R{n} post time changed {s['post']:%H:%M} -> {post:%H:%M}")
                    s.pop("pair_cutoff", None)
                    s.pop("forward_candidates", None)
                    s.pop("forward_qpl_poll", None)
                    s.pop("forward_drafts", None)
                s["post"] = post
            seen = (status, upper(qin.get("sellStatus")), upper(qin.get("status")), upper(win.get("status")))
            if seen != tuple(s.get("seen") or ()):
                events.append(f"R{n} race={seen[0]} qin_sell={seen[1]} qin_pool={seen[2]} win_pool={seen[3]}")
                s["seen"] = list(seen)

            if "late" not in s and "published" not in s:
                # A race already off when first seen cannot be captured honestly by this run.
                s["late"] = status in RACE_OFF or status in RACE_VOID or (
                    bool(qin) and not pool_open(qin) and bool(post) and captured >= post - EARLY_STOP)
                if s["late"]:
                    events.append(f"R{n} already off or closed when first observed")
            if status in RACE_VOID:
                if not s.get("void"):               # rollover points must not stay anchored to a race that never ran
                    self.unanchor(n, s, "previous race abandoned", "close", "paid", "finish", "start")
                s["void"] = status

            is_open = pool_open(qin)
            if is_open:
                s["seen_open"] = True
                if s.get("close") and not s.get("start"):
                    events.append(f"R{n} QIN selling again; previous stop-sell treated as a suspension")
                    s["suspensions"].append({"from": s["close"].isoformat(), "to": captured.isoformat()})
                    self.unanchor(n, s, "previous race reopened", "close")
                    s.pop("close")
                    s.pop("closed_board", None)
                    s.pop("win_closed", None)
            if status not in RACE_OFF and status not in RACE_VOID:
                s["seen_prestart"] = True
            if status not in RACE_RESULT:
                s["seen_unfinished"] = True
            if win and not settled(win):
                s["seen_unpaid"] = True

            refunded = "REFUND" in upper(qin.get("status")) or "REFUND" in upper(win.get("status"))
            if qin and not is_open and s.get("seen_open") and "close" not in s and not s.get("void") and not refunded:
                if post and captured < post - EARLY_STOP and status not in RACE_OFF:
                    if not s.get("suspended_now"):
                        events.append(f"R{n} QIN stopped selling before post-2min; waiting (suspension?)")
                    s["suspended_now"] = True
                else:
                    s["close"] = captured
                    events.append(f"R{n} stop-sell observed")
            if is_open:
                s["suspended_now"] = False
            if "start" not in s and s.get("seen_prestart") and status in RACE_OFF:
                s["start"], s["start_anchor"] = captured, f"race_status_{status.lower()}"
                events.append(f"R{n} off (race status {status})")
            if "start" not in s and s.get("close") and captured >= s["close"] + START_CONFIRM and s.get("seen_open"):
                s["start"], s["start_anchor"] = s["close"], "qin_stop_sell"
                events.append(f"R{n} off assumed at stop-sell (race status unchanged)")
            if "paid" not in s and s.get("seen_unpaid") and win and settled(win) and not refunded and not s.get("void"):
                s["paid"] = captured
                events.append(f"R{n} WIN payout observed")
            if "finish" not in s and s.get("seen_unfinished") and status in RACE_RESULT:
                s["finish"] = captured
                events.append(f"R{n} result observed")

            current = board(qin, race, captured) if qin else None
            s["board"] = current
            if current and is_open:
                s["last_open"], s["last_open_at"] = current, captured
                sample(s, "qin", current, captured)
            if current and not is_open and s.get("close") and "closed_board" not in s \
                    and captured <= s["close"] + WINDOW:
                s["closed_board"] = current

        for index, race in enumerate(races):
            n = int(race["no"])
            s = self.state[n]
            if "published" in s or s.get("late") or s.get("void") or not s.get("post"):
                continue
            prev = self.previous(n)[1]
            targets, anchors = self.targets(s, prev)
            s["targets"], s["anchors"] = targets, anchors
            qin = pools.get((n, "QIN"), {})
            current = s["board"]
            for name in OPEN_POINTS:
                target = targets[name]
                point = s["points"].get(name)
                if point and name in PRE_POST_MINUTES and target and point["target_at"] != target.isoformat() \
                        and captured < target and "start" not in s:
                    s["superseded"].append({"point": name, "reason": "post time changed", "snapshot": point})
                    s["points"].pop(name)
                    events.append(f"R{n} {name} will be re-taken for new post time")
                if name in s["points"] or target is None or not target <= captured <= target + WINDOW:
                    continue
                if name == "after_rollover" and captured >= targets["t5"]:
                    continue
                if current and pool_open(qin):
                    s["points"][name] = {**current, "target_at": target.isoformat(), "basis": "open_board",
                                         **self.pool_tag(n, QIN_POOL_TYPES),
                                         **({"anchor": anchors[name]} if name in anchors else {})}
                    events.append(f"R{n} {name} captured (target {target:%H:%M:%S}, source odds {current['source_odds_at']})")
            start = s.get("start")
            if start and "after_start" not in s["points"]:
                closed = s.get("closed_board")
                if closed and s.get("close") and s["close"] <= stamp(closed["observed_at"]) <= start + WINDOW:
                    s["points"]["after_start"] = {**closed, "target_at": start.isoformat(),
                                                  "basis": "closed_board_after_stop_sell", "anchor": s["start_anchor"],
                                                  **self.pool_tag(n, QIN_POOL_TYPES)}
                    events.append(f"R{n} after_start captured (source odds {closed['source_odds_at']})")
                elif start <= captured <= start + WINDOW and current and not pool_open(qin):
                    s["points"]["after_start"] = {**current, "target_at": start.isoformat(),
                                                  "basis": "closed_board_after_off", "anchor": s["start_anchor"],
                                                  **self.pool_tag(n, QIN_POOL_TYPES)}
                    events.append(f"R{n} after_start captured (source odds {current['source_odds_at']})")
                elif captured > start + WINDOW:
                    cutoff = s.get("close") or start
                    last, at = s.get("last_open"), s.get("last_open_at")
                    if last and at and timedelta(0) <= cutoff - at <= FALLBACK_AGE:
                        s["points"]["after_start"] = {**last, "target_at": start.isoformat(),
                                                      "basis": "FALLBACK_last_open_board_before_stop_sell",
                                                      "fallback_age_seconds": round((cutoff - at).total_seconds()),
                                                      "anchor": s["start_anchor"]}
                        events.append(f"R{n} after_start used FALLBACK last open board")
                    s["after_start_done"] = True
            if "after_start" in s["points"]:
                s["after_start_done"] = True
            self.observe_win(s, race, pools.get((n, "WIN"), {}), captured)
            qpl = pools.get((n, "QPL"), {})
            self.observe_qpl(s, race, qpl, captured)
            if pair_cutoff and not s.get("start") and not s.get("close"):
                self.observe_pair_cutoff(s, race, qin, pools.get((n, "WIN"), {}), qpl, captured)
            if forward and s["research_open"] and not s.get("start") and not s.get("close"):
                following = races[index + 1] if index + 1 < len(races) else None
                self.observe_forward(n, s, race, following, pools, qpl, captured)
        return events

    def observe_forward(self, n, s, race, following, pools, qpl, captured):
        for stage, minutes in cross_pool_forward.STAGES.items():
            target = s["post"] - timedelta(minutes=minutes)
            if not target - cross_pool_forward.WINDOW <= captured <= target:
                continue
            position = board(qpl, race, captured) if pool_open(qpl) else None
            s.setdefault("forward_qpl_poll", {})[stage] = {
                "pool_returned": bool(qpl), "open": pool_open(qpl), "nodes": len(qpl.get("oddsNodes") or ()),
                "complete_matrix": bool(position), "source_at": qpl.get("oddsLastUpdateTime"),
                "received_at": qpl.get("_received_at") or captured.isoformat() if qpl else None,
            }
            candidate = cross_pool_forward.candidate(
                win_board(pools.get((n, "WIN"), {}), race, captured), s["board"], position, captured, target)
            if candidate is None:
                continue
            _, previous = self.previous(n)
            prior_double = previous.get("dbl") or {}
            prior_win = (previous.get("win_points") or {}).get("after_start")
            incoming = (prior_double.get("points") or {}).get("after_start") or prior_double.get("last_open")
            previous_close = previous.get("close") or previous.get("start")
            if (previous_close and previous_close <= captured and incoming and prior_win
                    and cross_pool_forward.fresh(incoming, captured) and cross_pool_forward.fresh(prior_win, captured)
                    and cross_pool_forward.synchronized(incoming, prior_win)):
                candidate["incoming"] = {"DBL": incoming, "WIN": prior_win}
            if following and int(following["no"]) == n + 1:
                pool = pools.get((n + 1, "WIN"), {})
                pending = (s.get("dbl") or {}).get("last_open")
                if pending and pool_open(pool):
                    candidate["outgoing"] = {"DBL": pending, "WIN": win_board(pool, following, captured)}
            candidates = s.setdefault("forward_candidates", {})
            earlier = candidates.get(stage)
            if earlier and stamp(earlier["observed_at"]) >= captured:
                continue
            clock = max(captured, now())
            if clock > target:
                continue
            candidates[stage] = candidate
            draft = cross_pool_forward.build(stage, s, clock, precompute=True)
            ready = max(clock, now())
            if ready <= target:
                draft["signal_ready_at"] = ready.isoformat()
                s.setdefault("forward_drafts", {})[stage] = draft
            elif earlier:
                candidates[stage] = earlier
            else:
                candidates.pop(stage, None)

    @staticmethod
    def observe_pair_cutoff(s, race, qin, win, qpl, captured):
        cutoff = s["targets"]["t2"]
        if not cutoff - PAIR_CUTOFF_LOOKBACK <= captured <= cutoff:
            return
        if not (pool_open(qin) and pool_open(win)):
            return
        qboard, wboard = s["board"], win_board(win, race, captured)
        if not qboard or not wboard or qboard["runners_on_board"] != wboard["runners_on_board"]:
            return

        def current(data):
            source = stamp(data.get("source_odds_at")) if data else None
            return source and timedelta(0) <= captured - source <= timedelta(seconds=60)

        if not current(qboard) or not current(wboard):
            return
        points = {"cutoff_at": cutoff.isoformat(), "observed_at": captured.isoformat(),
                  "QIN": qboard, "WIN": wboard}
        pboard = board(qpl, race, captured) if pool_open(qpl) else None
        if current(pboard) and pboard["runners_on_board"] == wboard["runners_on_board"]:
            points["QPL"] = pboard
        earlier = s.get("pair_cutoff") or {}
        if not earlier or stamp(earlier["observed_at"]) < captured:
            s["pair_cutoff"] = points

    @staticmethod
    def observe_qpl(s, race, pool, captured):
        if not pool and "qpl_points" not in s:
            return
        points = s.setdefault("qpl_points", {})
        current = board(pool, race, captured) if pool_open(pool) else None
        for name in PAIR_SUPPORT_POINTS:
            target = s["targets"][name]
            previous = points.get(name)
            if (previous and previous["target_at"] != target.isoformat()
                    and captured < target and "start" not in s):
                s.setdefault("qpl_superseded", []).append({"point": name, "snapshot": points.pop(name)})
            if (current and current["field_check"] == "matches_declared_runners" and name not in points
                    and not s.get("start") and not s.get("close") and target <= captured <= target + WINDOW):
                points[name] = {**current, "target_at": target.isoformat(), "basis": "open_board"}

    @staticmethod
    def observe_win(s, race, pool, captured):
        points = s.setdefault("win_points", {})
        current = win_board(pool, race, captured)
        if current and pool_open(pool):
            s["win_last_open"] = current
            sample(s, "win", current, captured)
        elif current and upper(pool.get("sellStatus")) == "STOP_SELL" and s.get("close"):
            s.setdefault("win_closed", current)
        for name in OPEN_POINTS:
            target = s["targets"][name]
            previous = points.get(name)
            if (previous and name in PRE_POST_MINUTES and target
                    and previous["target_at"] != target.isoformat() and captured < target and not s.get("start")):
                s.setdefault("win_superseded", []).append({"point": name, "snapshot": points.pop(name)})
            if not (target and target <= captured <= target + WINDOW and name not in points):
                continue
            if name == "after_rollover" and captured >= s["targets"]["t5"]:
                continue
            if current and pool_open(pool):
                points[name] = {**current, "target_at": target.isoformat(), "basis": "open_board"}
                if name in s["anchors"]:
                    points[name]["anchor"] = s["anchors"][name]

        start = s.get("start")
        if not start or "after_start" in points:
            return
        cutoff = s.get("close") or start
        closed = s.get("win_closed")
        if not closed and current and upper(pool.get("sellStatus")) == "STOP_SELL" and start <= captured <= start + WINDOW:
            closed = current
        if closed and cutoff <= stamp(closed["observed_at"]) <= start + WINDOW:
            points["after_start"] = {**closed, "target_at": start.isoformat(),
                                     "basis": "closed_board_after_stop_sell", "anchor": s["start_anchor"]}
        elif captured > start + WINDOW:
            last = s.get("win_last_open")
            age = cutoff - stamp(last["observed_at"]) if last else None
            if age is not None and timedelta(0) <= age <= FALLBACK_AGE:
                points["after_start"] = {**last, "target_at": start.isoformat(),
                                         "basis": "FALLBACK_last_open_board_before_stop_sell",
                                         "fallback_age_seconds": round(age.total_seconds()),
                                         "anchor": s["start_anchor"]}
            s["win_after_start_done"] = True

    def unanchor(self, n, s, reason, *events):
        """Drop rollover points of later races that were timed from race n's given events."""
        stale = set()
        for key, name, delay in (("close", "before_rollover", timedelta(0)), ("paid", "after_rollover", timedelta(minutes=2)),
                                 ("finish", "after_rollover", timedelta(minutes=10)), ("start", "after_rollover", NO_RESULT_ANCHOR)):
            if key in events and isinstance(s.get(key), datetime):
                stale.add((name, (s[key] + delay).isoformat()))
        for m, later in self.state.items():
            if m <= n or "published" in later:
                continue
            for points in (later["points"], later.get("win_points", {})):
                for name in ("before_rollover", "after_rollover"):
                    if (name, (points.get(name) or {}).get("target_at")) in stale:
                        points.pop(name)
                        if points is later["points"]:
                            later["superseded"].append({"point": name, "reason": reason})

    def previous(self, n):
        """(number, state) of the last race before n that was not abandoned/voided, else (None, {}).

        Money rolls over from the last race that was really run. An abandoned race has no off and no payout,
        so anchoring to it would put `before_rollover` at its unused post time and `after_rollover` at its refund.
        """
        for m in sorted((m for m in self.state if m < n), reverse=True):
            if not self.state[m].get("void"):
                return m, self.state[m]
        return None, {}

    @staticmethod
    def targets(s, prev):
        post = s["post"]
        targets = {"before_rollover": prev.get("close"),
                   "after_rollover": None,
                   **{name: post - timedelta(minutes=minutes) for name, minutes in PRE_POST_MINUTES.items()}}
        anchors = {}
        if prev.get("paid"):
            targets["after_rollover"], anchors["after_rollover"] = prev["paid"] + timedelta(minutes=2), "prev_win_payout_plus_2min"
        elif prev.get("finish"):
            targets["after_rollover"], anchors["after_rollover"] = prev["finish"] + timedelta(minutes=10), "FALLBACK_prev_result_plus_10min"
        elif prev.get("start"):
            targets["after_rollover"], anchors["after_rollover"] = prev["start"] + NO_RESULT_ANCHOR, "FALLBACK_prev_off_plus_14min_no_result_seen"
        return targets, anchors

    def ready(self, n, captured):
        s = self.state[n]
        if "published" in s:
            return False
        if s.get("late") or s.get("void"):
            return True
        return bool(s.get("after_start_done") and (s.get("win_after_start_done")
                    or s.get("win_points", {}).get("after_start")))

    def missing_reason(self, n, name, s, prev):
        if s.get("void"):
            return f"race {s['void'].lower()}"
        if s.get("late"):
            return "recorder_not_running_before_race_off"
        if name in ("before_rollover", "after_rollover") and not prev:
            return "first_race" if n == min(self.state) else "no_earlier_race_was_run"
        target = (s.get("targets") or {}).get(name)
        if name == "after_start":
            return "no_closed_board_after_off_and_no_recent_open_board" if s.get("start") else "off_not_observed"
        if target is None:
            return "previous_race_event_not_observed"
        if s["first_seen"] > target + WINDOW:
            return "recorder_not_running_at_target"
        if name == "after_rollover" and target >= s["targets"]["t5"]:
            return "collides_with_t5"
        if name in ("before_rollover", "after_rollover") and any(
                self.state[m].get("void") for m in self.state if (self.previous(n)[0] or 0) < m < n):
            return "race_in_between_abandoned_after_this_target_had_passed"
        return "no_valid_open_board_within_35s_of_target"

    # ---- Double (孖寶): additive, never touches the Quinella/WIN state machine ----
    def observe_dbl(self, meeting, pmpools, captured):
        """Capture Double boards for leg-1 race N at T-5/T-3/T-2 and at its off. Returns log messages."""
        events = []
        self.pool_inv = pool_investments(meeting)
        pools = dbl_pools_by_race(meeting["id"], pmpools)
        races = {int(r["no"]): r for r in meeting["races"]}
        for n, race in sorted(races.items()):
            s = self.state.get(n)
            if s is None or not s.get("post"):
                continue
            d = s.setdefault("dbl", {"points": {}, "superseded": []})
            if n in self.dbl_archived or d.get("done") or d.get("published"):
                continue
            nxt = races.get(n + 1)
            status = upper(race.get("status"))
            if nxt is None:
                d.update(done=True, published="n/a", none="last_race_has_no_double")
                continue
            if status in RACE_VOID or s.get("void"):
                d.update(done=True, none=f"race {(s.get('void') or status).lower()}")
                continue
            pool = pools.get(n)
            if pool is None:
                if s.get("start") and captured > s["start"] + WINDOW:
                    d.update(done=True, none="no_double_pool_published")
                continue
            is_open = pool_open(pool)
            current = dbl_board(pool, race, nxt, captured)
            post = s["post"]
            if is_open:
                d["seen_open"] = True
                d.pop("closed_board", None)
                if current:
                    d["last_open"], d["last_open_at"] = current, captured.isoformat()
                    sample(d, "dbl", current, captured)
            elif current and d.get("seen_open") and "closed_board" not in d and captured >= post - EARLY_STOP:
                d["closed_board"] = current
            if "late" not in d:
                d["late"] = not is_open and captured >= post - EARLY_STOP and not d.get("seen_open")
                if d["late"]:
                    events.append(f"R{n} DBL already closed when first observed")
            for name, minutes in PRE_POST_MINUTES.items():
                target = post - timedelta(minutes=minutes)
                point = d["points"].get(name)
                if point and point["target_at"] != target.isoformat() and captured < target and not s.get("start"):
                    d["superseded"].append({"point": name, "reason": "post time changed", "snapshot": point})
                    d["points"].pop(name)
                if name in d["points"] or not target <= captured <= target + WINDOW:
                    continue
                if current and is_open:
                    d["points"][name] = {**current, "target_at": target.isoformat(), "basis": "open_board",
                                         **self.pool_tag(n, ("DBL",))}
                    events.append(f"R{n} DBL {name} captured (source odds {current['source_odds_at']})")
            start = s.get("start")
            if start and "after_start" not in d["points"]:
                closed = d.get("closed_board")
                if closed and stamp(closed["observed_at"]) <= start + WINDOW:
                    d["points"]["after_start"] = {**closed, "target_at": start.isoformat(),
                                                  "basis": "closed_board_after_stop_sell", "anchor": s.get("start_anchor"),
                                                  **self.pool_tag(n, ("DBL",))}
                    events.append(f"R{n} DBL after_start captured")
                elif start <= captured <= start + WINDOW and current and not is_open:
                    d["points"]["after_start"] = {**current, "target_at": start.isoformat(),
                                                  "basis": "closed_board_after_off", "anchor": s.get("start_anchor"),
                                                  **self.pool_tag(n, ("DBL",))}
                    events.append(f"R{n} DBL after_start captured")
                elif captured > start + WINDOW:
                    cutoff = s.get("close") or start
                    last, at = d.get("last_open"), stamp(d.get("last_open_at"))
                    if last and at and timedelta(0) <= cutoff - at <= FALLBACK_AGE:
                        d["points"]["after_start"] = {**last, "target_at": start.isoformat(),
                                                      "basis": "FALLBACK_last_open_board_before_stop_sell",
                                                      "fallback_age_seconds": round((cutoff - at).total_seconds()),
                                                      "anchor": s.get("start_anchor")}
                        events.append(f"R{n} DBL after_start used FALLBACK last open board")
                    d["done"] = True
            if "after_start" in d["points"]:
                d["done"] = True
            if captured > post + DBL_MAX_DELAY + timedelta(minutes=5):
                d["done"] = True
        return events

    def dbl_source_failed(self, at):
        """Count a failed Double poll on every Double being watched, so an empty point can be explained."""
        for n, s in self.state.items():
            d = s.get("dbl") or {}
            post = s.get("post")
            if post and post - DBL_LEAD <= at and n + 1 in self.state and n not in self.dbl_archived \
                    and not d.get("done") and not d.get("published") and not (s.get("late") and not s.get("start")):
                d = s.setdefault("dbl", {"points": {}, "superseded": []})
                d["source_failures"] = d.get("source_failures", 0) + 1

    def finish_dbl(self):
        """Settle every unfinished Double so nothing is lost when the run ends (missing points get a reason)."""
        for n, s in self.state.items():
            if n + 1 not in self.state or not s.get("post") or n in self.dbl_archived:
                continue                    # the last race has no Double
            d = s.setdefault("dbl", {"points": {}, "superseded": []})
            if not d.get("published"):
                d["done"] = True

    def make_predictions(self, at):
        """Build the t3 and t2 predictions for every race whose boards are in. Returns (race, point) not yet published."""
        due = []
        for n, s in self.state.items():
            for point in PREDICT_POINTS:
                if s.get(f"{point}_prediction_published"):
                    continue
                board = (s.get("points") or {}).get(point)
                if not board:
                    continue
                if f"{point}_prediction" not in s:
                    waited = at - stamp(board["observed_at"])
                    have_win = bool((s.get("win_points") or {}).get(point))
                    if not have_win and waited < PREDICT_WIN_WAIT:
                        continue
                    try:
                        s[f"{point}_prediction"] = predict_at(s, point, use_win=have_win)
                    except Exception as error:  # noqa: BLE001 - a prediction bug must never stop the recorder
                        s[f"{point}_prediction"] = {"model": PREDICT_MODEL, "at_point": point, "error": type(error).__name__}
                        log(f"R{n} {point} prediction skipped ({type(error).__name__})")
                due.append((n, point))
        return due

    def make_windrops(self, at):
        """Build the windrop_v1 prediction at t5, t3 and t2 for every race whose boards are in. Returns (race, point) not yet published."""
        due = []
        for n, s in self.state.items():
            for point in windrop.POINTS:
                key = f"windrop_{point}"
                if s.get(f"{key}_published"):
                    continue
                board = (s.get("points") or {}).get(point)
                if not board:
                    continue
                if key not in s:
                    waited = at - stamp(board["observed_at"])
                    if not (s.get("win_points") or {}).get(point) and waited < PREDICT_WIN_WAIT:
                        continue
                    try:
                        s[key] = windrop.predict_windrop(s, point)
                    except Exception as error:  # noqa: BLE001 - a prediction bug must never stop the recorder
                        s[key] = {"model": windrop.MODEL, "at_point": point, "error": type(error).__name__}
                        log(f"R{n} {point} windrop skipped ({type(error).__name__})")
                    if point == "t2" and "windrop_longshot_t2" not in s:
                        try:
                            s["windrop_longshot_t2"] = windrop.predict_longshot(s)
                        except Exception as error:  # noqa: BLE001
                            s["windrop_longshot_t2"] = {"model": windrop.LONGSHOT_MODEL, "at_point": "t2", "error": type(error).__name__}
                due.append((n, point))
        return due

    def make_windrops_dbl(self, at):
        """windrop_dbl_v1 for races 2+: `first` (first WIN board after the previous race stopped selling), t5 and t2.

        Needs race N-1's closed WIN board and its frozen Double; waits for them, then writes a labelled error rather than guess.
        Returns (race, point) not yet published."""
        due = []
        for n, s in self.state.items():
            prev = self.state.get(n - 1)
            if prev is None or prev.get("void") or s.get("void"):
                continue
            for point in windrop.DBL_POINTS:
                key = f"windrop_dbl_{point}"
                if s.get(f"{key}_published"):
                    continue
                board_name = windrop.DBL_BOARD[point]
                board = (s.get("points") or {}).get(board_name) or (s.get("win_points") or {}).get(board_name)
                if not board:
                    continue
                if key not in s:
                    ready = bool((s.get("win_points") or {}).get(board_name)) and bool(windrop.dbl_frozen(prev)) and bool(
                        ((prev.get("win_points") or {}).get("after_start")))
                    if point != "first":
                        ready = ready and bool((s.get("points") or {}).get(board_name))
                    if not ready and at - stamp(board["observed_at"]) < (DBL_FIRST_WAIT if point == "first" else PREDICT_WIN_WAIT):
                        continue
                    for name, combined in ((key, False), (f"windrop_combo_{point}", True)):
                        if combined and point not in windrop.DBL_COMBINED_POINTS:
                            continue
                        try:
                            s[name] = windrop.predict_dbl(s, prev, point, combined=combined)
                        except Exception as error:  # noqa: BLE001 - a prediction bug must never stop the recorder
                            s[name] = {"model": windrop.DBL_MODEL + ("_combined" if combined else ""), "at_point": point,
                                       "error": type(error).__name__}
                            log(f"R{n} {point} windrop_dbl{' combined' if combined else ''} skipped ({type(error).__name__})")
                due.append((n, point))
        return due

    def dbl_wanted(self, at):
        """True when a Double query is worthwhile: a leg-1 race is near its off and its Double is unfinished.

        HKJC often delays the off well past the published post time, so once the race is running the window
        follows the observed off, not the post time.
        """
        for n, s in self.state.items():
            d = s.get("dbl") or {}
            post, start = s.get("post"), s.get("start")
            if not post or n in self.dbl_archived or d.get("done") or d.get("published"):
                continue
            if s.get("late") and not start:     # already off when first seen: nothing live left to capture
                continue
            end = start + WINDOW * 2 if start else post + DBL_MAX_DELAY
            if post - DBL_LEAD <= at <= end:
                return True
        return False

    def dbl_record(self, n, day, venue, meeting_id):
        s = self.state[n]
        d = s["dbl"]
        points = {name: d["points"].get(name) for name in DBL_POINTS}
        missing = {}
        for name in DBL_POINTS:
            if points[name]:
                continue
            if d.get("none"):
                missing[name] = d["none"]
            elif d.get("late"):
                missing[name] = "recorder_not_running_before_race_off"
            elif d.get("source_failures") and not d.get("seen_open"):
                missing[name] = "double_source_failed_or_rejected"
            elif name == "after_start":
                missing[name] = "no_closed_board_after_off_and_no_recent_open_board" if s.get("start") else "off_not_observed"
            elif s["first_seen"] > s["post"] - timedelta(minutes=PRE_POST_MINUTES[name]) + WINDOW:
                missing[name] = "recorder_not_running_at_target"
            else:
                missing[name] = "no_valid_open_board_within_35s_of_target"
        rows = []
        for pair in sorted(set().union(*(p["odds"] for p in points.values() if p)),
                           key=lambda c: tuple(map(int, c.split("-")))):
            prices = {name: p["odds"].get(pair) if p else None for name, p in points.items()}
            changes = {}
            for left, right in DBL_CHANGES:
                a, b = prices[left], prices[right]
                changes[f"{left}_to_{right}"] = round(100 * (a - b) / a, 2) if a and b else None
            rows.append({"combination": pair, "odds": prices, "drop_pct": changes})
        cutoff = s.get("close") or s.get("start")
        final, cpoints, cmissing = extras(rows, "combination", (d.get("last_open"), d.get("last_open_at"), cutoff),
                                          d.get("ring", {}).get("dbl"), cutoff)
        iso = lambda t: t.isoformat() if isinstance(t, datetime) else None
        return {"schema": 1, "pool": "DBL", "date": day, "venue": venue, "meeting_id": meeting_id,
                "leg1": n, "leg2": n + 1, "post_time": iso(s.get("post")),
                "leg2_void": (self.state.get(n + 1) or {}).get("void"),
                "source_failures": d.get("source_failures", 0),
                "events": {"stop_sell": iso(s.get("close")), "off": iso(s.get("start")),
                           "off_anchor": s.get("start_anchor"), "first_observed": iso(s.get("first_seen"))},
                "points": points, "missing": missing, "final_open": final,
                "close_points": cpoints, "close_missing": cmissing,
                "superseded": d["superseded"], "combinations": rows}

    def record(self, n, day, venue, meeting_id):
        s = self.state[n]
        rollover_from, prev = self.previous(n)
        points = {name: s["points"].get(name) for name in POINTS}
        missing = {name: self.missing_reason(n, name, s, prev) for name in POINTS if not points[name]}
        rows = []
        for pair in sorted(set().union(*(p["odds"] for p in points.values() if p)),
                           key=lambda c: tuple(map(int, c.split("-")))):
            prices = {name: p["odds"].get(pair) if p else None for name, p in points.items()}
            changes = {}
            for left, right in CHANGE_INTERVALS:
                a, b = prices[left], prices[right]
                changes[f"{left}_to_{right}"] = round(100 * (a - b) / a, 2) if a and b else None
            rows.append({"combination": pair, "odds": prices, "drop_pct": changes})
        cutoff = close = s.get("close") or s.get("start")
        final, cpoints, cmissing = extras(rows, "combination", (s.get("last_open"), s.get("last_open_at"), cutoff),
                                          (s.get("ring") or {}).get("qin"), close)
        win_points = {name: s.get("win_points", {}).get(name) for name in POINTS}
        win_missing = {name: self.missing_reason(n, name, s, prev) for name in POINTS if not win_points[name]}
        win_rows = []
        for runner in sorted(set().union(*(p["odds"] for p in win_points.values() if p)), key=int):
            prices = {name: p["odds"].get(runner) if p else None for name, p in win_points.items()}
            changes = {}
            for left, right in CHANGE_INTERVALS:
                a, b = prices[left], prices[right]
                changes[f"{left}_to_{right}"] = round(100 * (a - b) / a, 2) if a and b else None
            win_rows.append({"runner": runner, "odds": prices, "drop_pct": changes})
        wlast = s.get("win_last_open")
        win_final, wcpoints, wcmissing = extras(win_rows, "runner",
                                                (wlast, wlast and wlast.get("observed_at"), cutoff),
                                                (s.get("ring") or {}).get("win"), close)
        outcomes = {}
        for point in PREDICT_POINTS:
            try:
                outcomes[point] = predict_outcome(s.get(f"{point}_prediction"), points, win_points)
            except Exception as error:  # noqa: BLE001
                outcomes[point] = {"error": type(error).__name__}
        windrop_outcomes = {}
        for point in windrop.POINTS:
            try:
                windrop_outcomes[point] = windrop.windrop_outcome(s.get(f"windrop_{point}"), win_points)
            except Exception as error:  # noqa: BLE001
                windrop_outcomes[point] = {"error": type(error).__name__}
        try:
            windrop_longshot_outcome = windrop.longshot_outcome(s.get("windrop_longshot_t2"), win_points)
        except Exception as error:  # noqa: BLE001
            windrop_longshot_outcome = {"error": type(error).__name__}
        windrop_dbl_outcomes = {}
        for point in windrop.DBL_POINTS:
            try:
                windrop_dbl_outcomes[point] = windrop.windrop_outcome(s.get(f"windrop_dbl_{point}"), win_points)
            except Exception as error:  # noqa: BLE001
                windrop_dbl_outcomes[point] = {"error": type(error).__name__}
        windrop_combo_outcomes = {}
        for point in windrop.DBL_COMBINED_POINTS:
            try:
                windrop_combo_outcomes[point] = windrop.windrop_outcome(s.get(f"windrop_combo_{point}"), win_points)
            except Exception as error:  # noqa: BLE001
                windrop_combo_outcomes[point] = {"error": type(error).__name__}
        iso = lambda t: t.isoformat() if isinstance(t, datetime) else None
        return {"schema": 2, "date": day, "venue": venue, "meeting_id": meeting_id, "race": n,
                "post_time": iso(s.get("post")), "rollover_from_race": rollover_from,
                "events": {"stop_sell": iso(s.get("close")), "off": iso(s.get("start")),
                           "off_anchor": s.get("start_anchor"), "win_payout": iso(s.get("paid")),
                           "result": iso(s.get("finish")), "first_observed": iso(s.get("first_seen"))},
                "target_times": {k: iso(t) for k, t in (s.get("targets") or {}).items()} | {"after_start": iso(s.get("start"))},
                "points": points, "missing": missing, "final_open": final, "win_final_open": win_final,
                "close_points": cpoints, "close_missing": cmissing,
                "win_close_points": wcpoints, "win_close_missing": wcmissing,
                "t2_prediction": s.get("t2_prediction"), "t2_prediction_outcome": outcomes["t2"],
                "t3_prediction": s.get("t3_prediction"), "t3_prediction_outcome": outcomes["t3"],
                "windrop": {p: s.get(f"windrop_{p}") for p in windrop.POINTS},
                "windrop_outcome": windrop_outcomes,
                "windrop_longshot": s.get("windrop_longshot_t2"), "windrop_longshot_outcome": windrop_longshot_outcome,
                "windrop_dbl": {p: s.get(f"windrop_dbl_{p}") for p in windrop.DBL_POINTS},
                "windrop_dbl_outcome": windrop_dbl_outcomes,
                "windrop_combined": {p: s.get(f"windrop_combo_{p}") for p in windrop.DBL_COMBINED_POINTS},
                "windrop_combined_outcome": windrop_combo_outcomes,
                "win_points": win_points, "win_missing": win_missing, "win_superseded": s.get("win_superseded", []),
                "qpl_points": s.get("qpl_points", {}), "qpl_superseded": s.get("qpl_superseded", []),
                "pair_cutoff": s.get("pair_cutoff"),
                "superseded": s.get("superseded", []),
                "suspensions": s.get("suspensions", []), "combinations": rows, "win_runners": win_rows}


# ---- private archive (GitHub Contents API) ----
class Archive:
    def __init__(self):
        self.repo = os.environ["PRIVATE_DATA_REPO"]
        self.token = os.environ["PRIVATE_DATA_TOKEN"]
        self.run = f"{os.environ.get('GITHUB_RUN_ID', 'local')}-{os.environ.get('GITHUB_RUN_ATTEMPT', '1')}"
        self.ok_once = False

    def _call(self, method, path, body=None):
        url = f"https://api.github.com/repos/{self.repo}/contents/{quote(path)}"
        if method == "GET":
            url += "?ref=odds-data"
        headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
                   "Content-Type": "application/json", "User-Agent": "qin-recorder"}
        data = json.dumps(body).encode() if body is not None else None
        return request(url, headers, data=data, method=method, timeout=15)

    def listing(self, folder):
        try:
            return [item["name"] for item in self._call("GET", folder) or [] if isinstance(item, dict)]
        except HTTPError as error:
            if error.code == 404:
                return []
            raise

    def read(self, path):
        """Parsed JSON of a stored file. The contents API only inlines files up to 1 MB (`content` comes back empty above
        that, which once made a 1.6 MB hand-over file read as nothing), so larger files are fetched as a git blob (up to 100 MB)."""
        item = self._call("GET", path)
        content = item.get("content") if isinstance(item, dict) else None
        if content:
            return json.loads(base64.b64decode(content))
        sha = item.get("sha") if isinstance(item, dict) else None
        if not sha:
            raise ValueError(f"{path}: no content and no sha in the contents API reply")
        blob = request(f"https://api.github.com/repos/{self.repo}/git/blobs/{sha}",
                       {"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
                        "User-Agent": "qin-recorder"}, timeout=45)
        if not isinstance(blob, dict) or not blob.get("content"):
            raise ValueError(f"{path}: blob {sha} returned no content")
        return json.loads(base64.b64decode(blob["content"]))

    def put_text(self, path, text, message):
        """Create or replace a text file (replacing needs the stored file's sha). True when stored."""
        for attempt in (0, 1):
            try:
                sha = None
                try:
                    sha = (self._call("GET", path) or {}).get("sha")
                except HTTPError as error:
                    if error.code != 404:
                        raise
                body = {"branch": "odds-data", "message": message, "content": base64.b64encode(text.encode("utf-8")).decode()}
                if sha:
                    body["sha"] = sha
                self._call("PUT", path, body)
                self.ok_once = True
                return True
            except HTTPError as error:
                if error.code in (409, 422) and attempt == 0:
                    continue                      # the file changed under us: read its sha again
                log(f"summary write failed (HTTP {error.code}); will retry")
                return False
            except (OSError, ValueError) as error:
                log(f"summary write failed ({type(error).__name__}); will retry")
                return False
        return False

    def put(self, path, payload, message):
        """True when the file is stored (also when an earlier timed-out attempt already stored it)."""
        body = {"branch": "odds-data", "message": message,
                "content": base64.b64encode(json.dumps(payload, indent=2).encode()).decode()}
        try:
            self._call("PUT", path, body)
            self.ok_once = True
            return True
        except HTTPError as error:
            code = error.code
            if code == 422:
                try:
                    self._call("GET", path)
                    self.ok_once = True
                    return True
                except (OSError, ValueError):
                    pass
            if code in (401, 404) and not self.ok_once:
                raise SystemExit("Private destination rejected the write. Check token, repository and branch.") from None
            log(f"archive write failed (HTTP {code}); will retry")
        except (OSError, ValueError) as error:
            log(f"archive write failed ({type(error).__name__}); will retry")
        return False


def race_folder(day, venue):
    return f"qin-history/{day}_{venue}"


def prediction_folder(day, venue):
    return f"predictions/{day}_{venue}"


def publish_predictions(recorder, archive, day, venue, meeting_id):
    """Write each prediction the moment it exists (its own small file), so it can be read before the race."""
    for n, point in recorder.make_predictions(now()):
        s = recorder.state[n]
        pred = s[f"{point}_prediction"]
        try:
            body = {"schema": 1, "date": day, "venue": venue, "meeting_id": meeting_id, "race": n, "point": point,
                    "post_time": s["post"].isoformat() if s.get("post") else None,
                    "prediction": pred, "written_at": now().isoformat()}
            if archive.put(f"{prediction_folder(day, venue)}/race-{n:02}-{point}-{archive.run}.json", body,
                           f"Prediction R{n} at {point}"):
                s[f"{point}_prediction_published"] = True
                log(f"R{n} {point} prediction written: {pred.get('top') or pred.get('error')}")
        except SystemExit:
            raise
        except Exception as error:  # noqa: BLE001
            log(f"R{n} {point} prediction could not be written ({type(error).__name__}); will retry")


def publish_windrops(recorder, archive, day, venue, meeting_id):
    """Write each windrop_v1 prediction the moment it exists (its own file next to the other predictions)."""
    for n, point in recorder.make_windrops(now()):
        s = recorder.state[n]
        pred = s[f"windrop_{point}"]
        try:
            body = {"schema": 1, "date": day, "venue": venue, "meeting_id": meeting_id, "race": n, "point": point,
                    "kind": "windrop", "post_time": s["post"].isoformat() if s.get("post") else None,
                    "prediction": pred, "longshot": s.get("windrop_longshot_t2") if point == "t2" else None,
                    "written_at": now().isoformat()}
            if archive.put(f"{prediction_folder(day, venue)}/race-{n:02}-windrop-{point}-{archive.run}.json", body,
                           f"Windrop prediction R{n} at {point}"):
                s[f"windrop_{point}_published"] = True
                log(f"R{n} {point} windrop written: {pred.get('top') or pred.get('error')}")
        except SystemExit:
            raise
        except Exception as error:  # noqa: BLE001
            log(f"R{n} {point} windrop could not be written ({type(error).__name__}); will retry")


def publish_windrops_dbl(recorder, archive, day, venue, meeting_id):
    """Write each windrop_dbl_v1 prediction the moment it exists; an error here never affects the other records."""
    for n, point in recorder.make_windrops_dbl(now()):
        s = recorder.state[n]
        pred = s[f"windrop_dbl_{point}"]
        try:
            body = {"schema": 1, "date": day, "venue": venue, "meeting_id": meeting_id, "race": n, "point": point,
                    "kind": "windrop_dbl", "post_time": s["post"].isoformat() if s.get("post") else None,
                    "prediction": pred, "combined": s.get(f"windrop_combo_{point}"), "written_at": now().isoformat()}
            if archive.put(f"{prediction_folder(day, venue)}/race-{n:02}-windrop-dbl-{point}-{archive.run}.json", body,
                           f"Windrop DBL prediction R{n} at {point}"):
                s[f"windrop_dbl_{point}_published"] = True
                log(f"R{n} {point} windrop_dbl written: {pred.get('top') or pred.get('error')}")
        except SystemExit:
            raise
        except Exception as error:  # noqa: BLE001
            log(f"R{n} {point} windrop_dbl could not be written ({type(error).__name__}); will retry")


def store_board(archive, path, svg, narrow, latest, message):
    """Upload one colour table, its phone version and, when newest, `boards/latest*.svg`. True when the race file is stored."""
    stored = archive.put_text(path, svg, message)
    if stored:
        archive.put_text(path.replace(".svg", "-m.svg"), narrow, message)
        if latest:
            archive.put_text("boards/latest.svg", svg, message)
            archive.put_text("boards/latest-mobile.svg", narrow, message)
    return stored


def placings(archive, day, venue, races):
    """{race: {horse: finishing position}} from the post-race archive; races without a stored result are left out."""
    out = {}
    for n in races:
        try:
            record = archive.read(f"post-race/{day}_{venue}/race-{n:02}.json")
            runners = next(v for v in record.values() if isinstance(v, list) and v and "final_position" in v[0])
            out[n] = {str(x["horse_no"]): int(x["final_position"]) for x in runners
                      if str(x.get("final_position") or "").isdigit()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError, StopIteration):
            continue
    return out


def write_scorecard(archive, day, venue, states):
    """`boards/<meeting>/scorecard.md`: how the tables' top three did. Never raises."""
    try:
        text = odds_board.scorecard(f"{day} {venue}", states, placings(archive, day, venue, states))
        if text:
            archive.put_text(f"boards/{day}_{venue}/scorecard.md", text, f"Odds board scorecard {day} {venue}")
    except Exception as error:  # noqa: BLE001 - a report must never stop the recorder
        log(f"Scorecard skipped ({type(error).__name__})")


def refresh_scorecard(archive, day):
    """Rewrite the previous meeting's scorecard from its stored records: its last results arrive after the run ended."""
    try:
        earlier = [name for name in archive.listing("boards") if re.fullmatch(r"\d{4}-\d{2}-\d{2}_(ST|HV)", name) and name < day]
        if not earlier:
            return
        folder = max(earlier)
        last_day, venue = folder.split("_")

        def stored(kind):
            out = {}
            for name in sorted(archive.listing(f"{kind}/{folder}")):
                match = re.fullmatch(r"race-(\d{2})-.+\.json", name)
                if match:
                    out[int(match.group(1))] = archive.read(f"{kind}/{folder}/{name}")
            return out

        doubles = stored("dbl-history")
        states = {n: odds_board.state_from_record(rec, doubles.get(n)) for n, rec in stored("qin-history").items()}
        write_scorecard(archive, last_day, venue, states)
    except Exception as error:  # noqa: BLE001
        log(f"Previous scorecard skipped ({type(error).__name__})")


def publish_boards(recorder, archive, day, venue, meeting):
    """Queue the T-10, T-5 and T-2 colour table of each race once its boards and ranking model are in. Never raises.

    Uploads run on their own thread so the odds polling around a capture point is never delayed."""
    try:
        for key, task in list(recorder.board_jobs.items()):
            if not task.done():
                continue
            del recorder.board_jobs[key]
            n, point = key
            if task.exception() is None and task.result():
                recorder.state[n][f"board_{point}_published"] = True
                log(f"R{n} {point} board written")
        races = {int(r["no"]): r for r in meeting["races"]}
        for n, s in sorted(recorder.state.items()):
            for order, point in enumerate(odds_board.POINTS):
                observed = stamp(((s.get("points") or {}).get(point) or {}).get("observed_at"))
                if s.get(f"board_{point}_published") or (n, point) in recorder.board_jobs or not observed \
                        or n not in races:
                    continue
                prev = recorder.state.get(n - 1)
                waiting = f"windrop_{point}" not in s or (
                    point != "t10" and prev is not None and f"windrop_dbl_{point}" not in s)
                if waiting and now() - observed < PREDICT_WIN_WAIT:
                    continue
                names = {str(int(r["no"])): r.get("name_ch") or "" for r in races[n].get("runners") or []
                         if str(r.get("no") or "").isdigit()}
                post = s.get("post")
                title = f"　{post:%H:%M} 開跑　盤 {observed:%H:%M:%S}" if post else ""
                svg = odds_board.render(n, point, s, prev, names, title)
                narrow = odds_board.render(n, point, s, prev, names, f"　盤 {observed:%H:%M}", compact=True)
                if svg is None:
                    continue
                rank = (post.timestamp() if post else 0, order)
                latest = recorder.board_latest is None or rank >= recorder.board_latest
                if latest:
                    recorder.board_latest = rank
                if recorder.board_executor is None:
                    recorder.board_executor = ThreadPoolExecutor(max_workers=1)
                recorder.board_jobs[n, point] = recorder.board_executor.submit(
                    store_board, archive, f"boards/{day}_{venue}/race-{n:02}-{point}.svg", svg, narrow, latest,
                    f"Odds board R{n} at {point}")
    except Exception as error:  # noqa: BLE001 - a display table must never stop the recorder
        log(f"Odds board skipped ({type(error).__name__})")


def flush_boards(recorder):
    """Wait for queued tables before the run ends."""
    if recorder.board_executor is not None:
        recorder.board_executor.shutdown(wait=True)
        recorder.board_executor = None


SUMMARY_MIN_GAP = timedelta(seconds=45)


def store_forward(archive, path, payload):
    if archive.put(path, payload, f"Freeze cross-pool research {payload['stage']} R{payload['race']}"):
        return archive.read(path)
    return None


def publish_forward(recorder, archive, day, venue, meeting_id, captured):
    """Queue create-only research files without delaying the production odds polling loop."""
    if not getattr(archive, "forward_enabled", False):
        return
    if recorder.research_executor is None:
        recorder.research_executor = ThreadPoolExecutor(max_workers=1)
    for n, state in sorted(recorder.state.items()):
        post = state.get("post")
        if not post:
            continue
        for stage, minutes in cross_pool_forward.STAGES.items():
            done = state.setdefault("forward_research", {})
            if stage in done or captured < post - timedelta(minutes=minutes):
                continue
            key = (n, stage)
            work = recorder.research_jobs.get(key)
            if work:
                task, payload = work
                if not task.done():
                    continue
                try:
                    record = task.result()
                except (OSError, ValueError, TypeError, SystemExit) as error:
                    log(f"Cross-pool research write R{n} {stage} failed ({type(error).__name__})")
                    record = None
                if record:
                    done[stage] = record
                    recorder.research_jobs.pop(key)
                    log(f"Cross-pool research R{n} {stage} stored ({record['status']})")
                    continue
            else:
                payload = cross_pool_forward.finish(stage, state, max(captured, now()))
                payload.update(day=day, venue=venue, race=n, meeting_id=meeting_id, archive_run=archive.run)
            path = f"{prediction_folder(day, venue)}/{cross_pool_forward.VERSION}/race-{n:02}-{stage}.json"
            task = recorder.research_executor.submit(store_forward, archive, path, payload)
            recorder.research_jobs[key] = task, payload


def publish_summary(recorder, archive, day, venue, force=False):
    """Keep `predictions/<date>_<venue>/summary.md` current: rewritten when its content changed, at most every 45 seconds. Never raises."""
    try:
        text = windrop_summary.build_summary(day, venue, recorder.state, getattr(archive, "summary_config", None))
        if not text or text == getattr(recorder, "summary_text", None):
            return
        last = getattr(recorder, "summary_at", None)
        previous = getattr(recorder, "summary_text", "") or ""
        urgent = ("試行投注提示" in text) != ("試行投注提示" in previous)
        forward_title = windrop_summary.FORWARD_TITLE
        if forward_title in text and text.partition(forward_title)[2].splitlines()[:2] != previous.partition(forward_title)[2].splitlines()[:2]:
            urgent = True
        lead = text.partition("<details>")[0]
        previous_lead = previous.partition("<details>")[0]
        watch_title = windrop_summary.POOL_WATCH_TITLE
        if watch_title in lead and (watch_title not in previous_lead
                or lead.partition(watch_title)[2].splitlines()[0] != previous_lead.partition(watch_title)[2].splitlines()[0]):
            urgent = True
        if not force and not urgent and last and now() - last < SUMMARY_MIN_GAP:
            return
        stamp_line = f"_更新 {now().astimezone(HK):%Y-%m-%d %H:%M:%S} HKT_"
        stamped = text.replace("\n", f"\n\n{stamp_line}\n", 1)
        if archive.put_text(f"{prediction_folder(day, venue)}/summary.md", stamped, f"windrop summary {day} {venue}"):
            recorder.summary_text, recorder.summary_at = text, now()
            log("windrop summary updated")
    except SystemExit:
        raise
    except Exception as error:  # noqa: BLE001 - the summary must never stop the recorder
        log(f"windrop summary skipped ({type(error).__name__})")


def publish_momentum(recorder, archive, day, venue, force=False):
    """Keep `predictions/<date>_<venue>/momentum.md` current (t3/t2 momentum predictions + after-the-race check). Never raises."""
    try:
        text = momentum_summary.build_momentum(day, venue, recorder.state, predict_outcome)
        if not text or text == getattr(recorder, "momentum_text", None):
            return
        last = getattr(recorder, "momentum_at", None)
        if not force and last and now() - last < SUMMARY_MIN_GAP:
            return
        stamped = text + f"\n_更新：{now().astimezone(HK):%Y-%m-%d %H:%M:%S} HKT_\n"
        if archive.put_text(f"{prediction_folder(day, venue)}/momentum.md", stamped, f"momentum summary {day} {venue}"):
            recorder.momentum_text, recorder.momentum_at = text, now()
            log("momentum summary updated")
    except SystemExit:
        raise
    except Exception as error:  # noqa: BLE001 - the page must never stop the recorder
        log(f"momentum summary skipped ({type(error).__name__})")


def dbl_folder(day, venue):
    return f"dbl-history/{day}_{venue}"


def archived_dbl(archive, day, venue):
    races = set()
    for name in archive.listing(dbl_folder(day, venue)):
        match = re.fullmatch(r"race-(\d{2})-.+\.json", name)
        if match:
            races.add(int(match.group(1)))
    return races


def publish_dbl(recorder, archive, day, venue, meeting_id):
    """Store every finished Double record. A failure here never affects the Quinella recording."""
    for n in sorted(recorder.state):
        d = recorder.state[n].get("dbl") or {}
        if not d.get("done") or d.get("published") or n in recorder.dbl_archived:
            continue
        try:
            record = recorder.dbl_record(n, day, venue, meeting_id)
            path = f"{dbl_folder(day, venue)}/race-{n:02}-{archive.run}.json"
            if archive.put(path, record, f"Archive Double R{n}-R{n + 1}"):
                d["published"] = archive.run
                got = [k for k in DBL_POINTS if record["points"][k]]
                log(f"Double R{n}-R{n + 1} archived: {len(got)}/{len(DBL_POINTS)} points {got}; missing {record['missing'] or 'none'}")
        except SystemExit:
            raise
        except Exception as error:
            log(f"Double R{n} record could not be stored ({type(error).__name__}); will retry")


def archived_races(archive, day, venue):
    races = set()
    for name in archive.listing(race_folder(day, venue)):
        match = re.fullmatch(r"race-(\d{2})-.+\.json", name)
        if match:
            races.add(int(match.group(1)))
    return races


def load_handoff(archive, day, venue):
    folder = f"qin-handoff/{day}_{venue}"
    names = sorted((n for n in archive.listing(folder) if n.endswith(".json")),
                   key=lambda n: [int(x) for x in re.findall(r"\d+", n)])
    if not names:
        return None
    data = archive.read(f"{folder}/{names[-1]}")
    saved = stamp(data.get("saved_at"))
    if not saved or now() - saved > timedelta(minutes=20):
        log("Ignoring stale hand-over state.")
        return None
    return data


def quiet_moment(recorder, at):
    """True when no snapshot target or race event is due within the next 6 minutes."""
    for s in recorder.state.values():
        if "published" in s or s.get("late") or s.get("void"):
            continue
        post = s.get("post")
        if post and post - timedelta(minutes=12) <= at <= post + timedelta(minutes=3):
            return False
        target = (s.get("targets") or {}).get("after_rollover")
        if target and at - WINDOW <= target <= at + timedelta(minutes=6) and "after_rollover" not in s["points"]:
            return False
    return True


def next_due(recorder, at):
    """Seconds until the next known snapshot target or post time (None if none soon)."""
    due = []
    for s in recorder.state.values():
        if "published" in s or s.get("late") or s.get("void"):
            continue
        for name, target in (s.get("targets") or {}).items():
            if target and name not in s["points"] and target > at:
                due.append(target)
        if s.get("post") and s["post"] > at:
            due.append(s["post"])
    return min((d - at).total_seconds() for d in due) if due else None


def pause(recorder, spent):
    """Sleep until the next poll: normally every POLL seconds, but wake right at a target."""
    wait = max(0.5, POLL - spent)
    due = next_due(recorder, now())
    if due is not None and due + 0.3 < wait:
        wait = max(0.2, due + 0.3)
    time.sleep(wait)


def settle_doubles(recorder, archive, day, venue, meeting_id, attempts=4):
    """Write every Double that is still open when the run ends; a failed write is retried, never dropped."""
    recorder.finish_dbl()
    for attempt in range(attempts):
        publish_dbl(recorder, archive, day, venue, meeting_id)
        left = [n for n, s in recorder.state.items() if (s.get("dbl") or {}).get("done")
                and not s["dbl"].get("published") and n not in recorder.dbl_archived]
        if not left:
            return
        if attempt + 1 < attempts:
            time.sleep(5)
    log(f"Double records not stored for leg-1 races {left}")


def dispatch_successor(why):
    """Queue another run of this workflow. It waits in the concurrency group until this job has ended.

    GitHub's own schedule is not dependable (runs are delayed by hours or dropped), so a run that has to
    stop (hand-over, or a long wait before the meeting) queues its own successor instead of hoping for one.
    """
    token, repo = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    if not token or not repo:
        return False
    url = f"https://api.github.com/repos/{repo}/actions/workflows/{os.environ.get('QIN_WORKFLOW_FILE', 'record.yml')}/dispatches"
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
               "Content-Type": "application/json", "User-Agent": "qin-recorder"}
    for attempt in range(3):
        try:
            request(url, headers, data=json.dumps({"ref": os.environ.get("GITHUB_REF_NAME") or "main"}).encode(),
                    method="POST", timeout=15)
            log(f"Queued the next run ({why}).")
            return True
        except (OSError, ValueError) as error:
            log(f"Could not queue the next run ({type(error).__name__}: {str(error)[:60]}); attempt {attempt + 1}/3")
            time.sleep(3)
    return False


def paired_pool_due(meetings, at, forward=False):
    for meeting in meetings:
        for race in meeting["races"]:
            post = stamp(race.get("postTime"))
            if not post or upper(race.get("status")) in RACE_OFF | RACE_VOID:
                continue
            if forward and timedelta(minutes=3) <= post - at <= timedelta(minutes=3) + cross_pool_forward.WINDOW:
                return True
            if timedelta(minutes=2) <= post - at <= timedelta(minutes=2) + PAIR_CUTOFF_LOOKBACK:
                return True
            if any(timedelta(minutes=m) - WINDOW <= post - at <= timedelta(minutes=m)
                   for m in PAIR_SUPPORT_POINTS.values()):
                return True
    return False


def race_pools(day, venue, include_qpl, clock=None):
    if include_qpl:
        try:
            pools = odds_pools(day, venue, ("QIN", "WIN", "QPL"))
            received = clock() if clock else None
            if len(pools) == 1 and {"QIN", "WIN"} <= {p.get("oddsType") for p in pools[0]["pmPools"]}:
                if received is None or any(p.get("oddsType") == "QPL" for p in pools[0]["pmPools"]):
                    if received:
                        pools[0]["received_at"] = received
                    return pools
                # Keep WIN/QIN usable if the QPL-only request fails or returns no complete board.
                try:
                    separate = odds_pools(day, venue, ("QPL",))
                    if received and len(separate) == 1:
                        qpl_at = clock().isoformat()
                        pools[0]["pmPools"] += [dict(p, _received_at=qpl_at) for p in separate[0]["pmPools"]
                                                if p.get("oddsType") == "QPL"]
                except (OSError, ValueError, KeyError, TypeError, AttributeError):
                    pass
                if received:
                    pools[0]["received_at"] = received
                return pools
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
    return odds_pools(day, venue)


def todays_meetings(day, at):
    """[(meeting, capture window opens at)] for local meetings today that are not over yet."""
    found = []
    for attempt in range(3):                # one bad reply must not end a job that has waited for the meeting
        try:
            meetings = calendar(day)
            break
        except (OSError, ValueError, KeyError, TypeError):
            if attempt == 2:
                raise
            time.sleep(5)
    for meeting in meetings:
        posts = [stamp(r.get("postTime")) for r in meeting["races"]]
        if not meeting["races"] or not all(posts) or meeting.get("date", day) != day:
            continue
        if at <= max(posts) + timedelta(minutes=40) and not all(
                upper(r.get("status")) in RACE_RESULT | RACE_VOID for r in meeting["races"]):
            found.append((meeting, min(posts) - START_LEAD))
    return found


def main():
    started = now()
    day = started.date().isoformat()
    while True:
        candidates = todays_meetings(day, now())
        if not candidates:
            print("No local meeting in the capture window.")
            return
        if len(candidates) != 1:
            raise SystemExit("Could not uniquely identify today's local meeting.")
        opens = candidates[0][1]
        if now() >= opens:
            break
        # Started early: wait here rather than exit, because the next trigger may never come in time.
        until = min(opens, started + WAIT_LIMIT)
        log(f"Meeting {candidates[0][0]['id']} opens for recording at {opens:%H:%M}; waiting until {until:%H:%M}.")
        while now() < until:
            time.sleep(min(600, max(1, (until - now()).total_seconds())))
        if now() < opens:
            if dispatch_successor("still waiting for the meeting"):
                return
            raise SystemExit("Waited as long as one job can and could not queue the next run.")
        if now() - started > FRESH_RUN_AFTER and dispatch_successor("meeting about to start; fresh job for the full time budget"):
            return
    candidates = [candidates[0][0]]
    if not all(os.environ.get(key) for key in ("PRIVATE_DATA_REPO", "PRIVATE_DATA_TOKEN")):
        raise SystemExit("Configure the private destination before starting live collection.")
    meeting_id, venue = candidates[0]["id"], candidates[0]["venueCode"]
    total = len(candidates[0]["races"])
    archive = Archive()
    done, handoff, read_failed = set(), None, False
    for attempt in range(3):
        try:
            done = archived_races(archive, day, venue)
            handoff = load_handoff(archive, day, venue)
            read_failed = False
            break
        except (OSError, ValueError, KeyError, TypeError) as error:
            read_failed = True
            log(f"Could not read the archive ({type(error).__name__}: {error}); attempt {attempt + 1}/3")
            time.sleep(5)
    if read_failed:
        log("WARNING: the archive or the hand-over state could not be read; this run starts WITHOUT the previous run's state, "
            "so races already under way will have gaps.")
    log(f"Meeting {day} {venue}: {total} races; already archived: {sorted(done) or 'none'}")
    if len(done) >= total:
        print("All races already archived.")
        return
    recorder = Recorder.load(handoff["state"]) if handoff else Recorder()
    try:
        archive.summary_config = windrop_summary.settings(archive.read("config/summary.json"))
        start_day = (archive.summary_config or {}).get("forward_research_start")
        archive.forward_enabled = bool(start_day and day >= start_day)
    except (OSError, ValueError, TypeError, KeyError):
        archive.summary_config = None
    if not archive.summary_config:
        log("No summary filters available; keeping the standard forecasts.")
    try:
        recorder.dbl_archived = archived_dbl(archive, day, venue)
    except (OSError, ValueError, KeyError, TypeError) as error:
        log(f"Could not list archived Doubles ({type(error).__name__}); continuing")
    if handoff:
        log("Resumed hand-over state from the previous run.")
    for n in done:
        recorder.state.setdefault(n, {"points": {}, "missing": {}, "superseded": [], "suspensions": [],
                                      "first_seen": started})["published"] = "earlier run"
    healthy, failures, last_post = False, 0, None
    if not handoff:
        refresh_scorecard(archive, day)
    while True:
        tick = time.monotonic()
        try:
            meetings = [m for m in calendar(day) if m["venueCode"] == venue]
            watch = (archive.summary_config or {}).get("pool_support_watch")
            forward = getattr(archive, "forward_enabled", False)
            pools = race_pools(day, venue, (bool(watch) or forward) and paired_pool_due(meetings, now(), forward),
                               clock=now if forward else None)
            if len(meetings) != 1 or len(pools) != 1 or meetings[0]["id"] != meeting_id:
                raise ValueError("meeting not uniquely identified")
            meeting = meetings[0]
            captured = pools[0].get("received_at") or now()
            for message in recorder.observe(meeting, pools[0]["pmPools"], captured, pair_cutoff=bool(watch), forward=forward):
                log(message)
            failures = 0
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            failures += 1
            if failures == 1 or failures % 8 == 0:
                log(f"HKJC poll failed x{failures} ({type(error).__name__}: {str(error)[:80]})")
            due = next_due(recorder, now())
            time.sleep(2 if due is not None and due < 60 or any(
                s.get("targets") and any(t and now() - WINDOW < t <= now() for t in s["targets"].values())
                for s in recorder.state.values() if "published" not in s) else POLL)
            if now() - started > HARD_HANDOFF:
                break
            continue
        try:
            publish_forward(recorder, archive, day, venue, meeting_id, captured)
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            log(f"Cross-pool research skipped ({type(error).__name__})")
        publish_predictions(recorder, archive, day, venue, meeting_id)
        publish_windrops(recorder, archive, day, venue, meeting_id)
        publish_windrops_dbl(recorder, archive, day, venue, meeting_id)
        publish_boards(recorder, archive, day, venue, meeting)
        publish_summary(recorder, archive, day, venue)
        publish_momentum(recorder, archive, day, venue)
        if recorder.dbl_wanted(captured):
            try:                              # isolated: a Double failure must never disturb the Quinella loop
                dbl = odds_pools(day, venue, ("DBL",))
                if len(dbl) == 1:
                    for message in recorder.observe_dbl(meeting, dbl[0]["pmPools"], now()):
                        log(message)
                else:
                    recorder.dbl_source_failed(captured)
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
                recorder.dbl_source_failed(captured)
                log(f"HKJC Double poll failed ({type(error).__name__}: {str(error)[:80]})")
        publish_dbl(recorder, archive, day, venue, meeting_id)
        last_post = max(s["post"] for s in recorder.state.values() if s.get("post"))
        if not healthy and any(s.get("board") for s in recorder.state.values()):
            healthy = True
            log("First complete Quinella board observed.")
        for n in sorted(recorder.state):
            if recorder.ready(n, captured):
                try:
                    record = recorder.record(n, day, venue, meeting_id)
                except Exception as error:  # keep recording the other races
                    log(f"Race {n} record could not be built ({type(error).__name__}); will retry")
                    continue
                path = f"{race_folder(day, venue)}/race-{n:02}-{archive.run}.json"
                if archive.put(path, record, f"Archive Quinella R{n}"):
                    recorder.state[n]["published"] = archive.run
                    got = [k for k in POINTS if record["points"][k]]
                    log(f"Race {n} archived: {len(got)}/{len(POINTS)} points {got}; missing {record['missing'] or 'none'}; WIN missing {record['win_missing'] or 'none'}")
        if all("published" in recorder.state.get(int(r["no"]), {}) for r in meeting["races"]):
            settle_doubles(recorder, archive, day, venue, meeting_id)
            publish_summary(recorder, archive, day, venue, force=True)
            publish_momentum(recorder, archive, day, venue, force=True)
            flush_boards(recorder)
            write_scorecard(archive, day, venue, recorder.state)
            log("All races archived.")
            return
        elapsed = now() - started
        if elapsed > HARD_HANDOFF or (elapsed > SOFT_HANDOFF and quiet_moment(recorder, captured)):
            break
        if captured > last_post + timedelta(minutes=40):
            for n in sorted(recorder.state):
                s = recorder.state[n]
                if "published" not in s:
                    s["after_start_done"] = True
                    record = recorder.record(n, day, venue, meeting_id)
                    if archive.put(f"{race_folder(day, venue)}/race-{n:02}-{archive.run}.json", record,
                                   f"Archive Quinella R{n} (incomplete)"):
                        s["published"] = archive.run
                        log(f"Race {n} archived incomplete; missing {record['missing']}")
            settle_doubles(recorder, archive, day, venue, meeting_id)
            publish_summary(recorder, archive, day, venue, force=True)
            publish_momentum(recorder, archive, day, venue, force=True)
            flush_boards(recorder)
            write_scorecard(archive, day, venue, recorder.state)
            raise SystemExit("Meeting window ended before every race completed.")
        pause(recorder, time.monotonic() - tick)
    flush_boards(recorder)
    state = {"saved_at": now().isoformat(), "meeting_id": meeting_id, "state": recorder.dump()}
    for _ in range(5):
        if archive.put(f"qin-handoff/{day}_{venue}/state-{archive.run}.json", state, "Recorder hand-over state"):
            log("Job time limit near: state handed over to the next queued run.")
            dispatch_successor("hand-over")
            return
        time.sleep(5)
    dispatch_successor("hand-over state could not be saved")
    raise SystemExit("Could not save hand-over state.")


def rehearsal():
    """End-to-end test on the live HKJC meeting: shift the clock to 20 s before the next race's
    T-5, run the real capture loop for 4 min (T-5, T-3 and T-2), save the record to the private
    archive and read it back. Times in the saved record are on the shifted clock."""
    global CLOCK_OFFSET
    archive = Archive()
    meetings = hkjc(GATE, {"date": None, "venueCode": None})["raceMeetings"] or []
    if len(meetings) != 1:
        raise SystemExit("HKJC calendar did not return exactly one meeting.")
    meeting = meetings[0]
    upcoming = [r for r in sorted(meeting["races"], key=lambda r: int(r["no"]))
                if (stamp(r.get("postTime")) or now()) > now() + timedelta(minutes=8)]
    if not upcoming:
        raise SystemExit("No upcoming race to rehearse on.")
    n, post = int(upcoming[0]["no"]), stamp(upcoming[0]["postTime"])
    CLOCK_OFFSET = (post - timedelta(minutes=5, seconds=20)) - datetime.now(HK)
    log(f"Rehearsal on {meeting['id']} R{n}; clock shifted by {CLOCK_OFFSET.total_seconds():.0f} s")
    recorder, end = Recorder(), now() + timedelta(minutes=4)
    while now() < end:
        tick = time.monotonic()
        try:
            calendar_now = hkjc(GATE, {"date": None, "venueCode": None})["raceMeetings"]
            pools = hkjc(QUERY, {"date": meeting["date"], "venueCode": meeting["venueCode"], "raceNo": None,
                                 "oddsTypes": ["QIN", "WIN"]})["raceMeetings"]
            for message in recorder.observe(calendar_now[0], pools[0]["pmPools"], now()):
                if message.startswith(f"R{n} ") and "captured" in message:
                    log(message)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError) as error:
            log(f"HKJC poll failed ({type(error).__name__})")
            time.sleep(2)
            continue
        recorder.state = {k: v for k, v in recorder.state.items() if k == n}
        pause(recorder, time.monotonic() - tick)
    record = recorder.record(n, meeting["date"], meeting["venueCode"], meeting["id"])
    record["rehearsal"] = {"clock_offset_seconds": round(CLOCK_OFFSET.total_seconds(), 3),
                           "note": "times are shifted; real time = time - clock_offset_seconds"}
    path = f"qin-diagnostics/rehearsal-{archive.run}.json"
    if not archive.put(path, record, "Rehearsal record"):
        raise SystemExit("Rehearsal record could not be saved.")
    stored = archive.read(path)
    problems = []
    for name in BASE_PRE_POST_MINUTES:
        point = stored["points"].get(name)
        if not point:
            problems.append(f"{name} missing ({stored['missing'].get(name)})")
            continue
        late = (stamp(point["observed_at"]) - stamp(point["target_at"])).total_seconds()
        log(f"{name}: target {point['target_at'][11:19]} observed {point['observed_at'][11:23]} "
            f"(+{late:.1f} s), {len(point['odds'])} combinations, HKJC odds time {point['source_odds_at']}")
    log(f"Saved and read back from the private archive: {path}")
    if problems:
        raise SystemExit("Rehearsal failed: " + "; ".join(problems))
    print("Rehearsal passed.")


def source_check():
    """Checks the live HKJC source. HKJC serves only the current/next meeting, never history."""
    all_meetings = hkjc(GATE, {"date": None, "venueCode": None})["raceMeetings"] or []
    # Overseas simulcast meetings (e.g. venue S1/S2) are listed too; only the local ST/HV meeting is recorded.
    meetings = [m for m in all_meetings if m.get("venueCode") in ("ST", "HV")
                and str(m.get("id", "")).startswith("MTG_" + str(m.get("date", "")).replace("-", "") + "_")]
    if len(meetings) != 1:
        raise SystemExit(f"HKJC calendar returned {len(meetings)} local meetings ({len(all_meetings)} in total).")
    meeting = meetings[0]
    pools = hkjc(QUERY, {"date": meeting["date"], "venueCode": meeting["venueCode"], "raceNo": None,
                         "oddsTypes": ["QIN", "WIN"]})["raceMeetings"] or []
    if len(pools) != 1:
        raise SystemExit("HKJC odds query did not return exactly one meeting.")
    by_race = pools_by_race(meeting["id"], pools[0]["pmPools"])
    print(f"HKJC active meeting {meeting['id']} ({meeting['date']} {meeting['venueCode']}), "
          f"{len(meeting['races'])} races. This source has no historical boards.")
    bad = 0
    for race in sorted(meeting["races"], key=lambda r: int(r["no"])):
        n = int(race["no"])
        qin = by_race.get((n, "QIN"))
        if upper(race.get("status")) in RACE_VOID:      # abandoned/cancelled races have no board by design
            print(f"  R{n}: post {race.get('postTime', '')[11:16]} race={race.get('status')} skipped (no board expected)")
            continue
        result = board(qin, race, now()) if qin else None
        if not result:
            bad += 1
        print(f"  R{n}: post {race.get('postTime', '')[11:16]} race={race.get('status')} "
              f"QIN={'missing' if not qin else qin.get('sellStatus')} "
              f"board={'complete ' + str(len(result['odds'])) + ' combinations, ' + result['field_check'] if result else 'NOT COMPLETE'}")
    # Double (孖寶) is informational: it never fails the check, it only shows what HKJC publishes now.
    try:
        dbl = dbl_pools_by_race(meeting["id"], odds_pools(meeting["date"], meeting["venueCode"], ("DBL",))[0]["pmPools"])
        races = {int(r["no"]): r for r in meeting["races"]}
        for n in sorted(races):
            if n + 1 not in races:          # the last race has no Double
                continue
            pool = dbl.get(n)
            result = dbl_board(pool, races[n], races[n + 1], now()) if pool and n + 1 in races else None
            print(f"  R{n}-R{n + 1}: DBL={'missing' if not pool else pool.get('sellStatus')} "
                  f"board={'complete ' + str(len(result['odds'])) + ' combinations, ' + result['field_check'] if result else 'NOT COMPLETE'}")
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        print(f"  DBL check could not run ({type(error).__name__}: {str(error)[:80]})")
    if bad:
        raise SystemExit(f"{bad} race(s) without a complete Quinella board.")


if __name__ == "__main__":
    if os.environ.get("QIN_SOURCE_TEST") == "true":
        source_check()
    elif os.environ.get("QIN_REHEARSAL") == "true":
        rehearsal()
    elif os.environ.get("QIN_WRITE_TEST") == "true":
        try:
            archive = Archive()
            stored = archive.put(f"qin-diagnostics/write-test-{archive.run}.json",
                                 {"date": now().date().isoformat(), "purpose": "private archive write test"},
                                 "Archive write test")
            archive.listing("qin-diagnostics")
        except (OSError, KeyError, ValueError):
            raise SystemExit("Private archive write test failed.") from None
        if not stored:
            raise SystemExit("Private archive write test failed.")
        print("Private archive write and read test passed.")
    else:
        main()
