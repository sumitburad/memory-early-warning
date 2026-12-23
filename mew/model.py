"""Score, forecast and backtest. Plain Python, no AI, no judgement inputs.

Method (the early-warning design note, memory components only, signals with free data):
1. Price signals vote on fixed bands: spot momentum (last 13 weeks vs the 13 before) up or down 5%; chips against the
   module they go into above 1.1x or below 0.9x; spot against contract above or below 10%. Slower signals vote by a
   z-score of their latest reading against their own last 8 quarters (+0.5 up, -0.5 down), times their direction.
   A reading older than about two of its own periods does not vote.
2. Signals sit in groups by the note's tiers and each group votes by majority. Tier 1: market tightness, supplier
   inventory, AI demand. Tier 2: confirmation (memory makers' revenue and margin, notebook builds, PC makers'
   inventory). Tier 3 (capacity, equipment, new fabs) never votes; share prices and energy are context.
3. Next 1-2 quarters = average of market tightness and supplier inventory; a red or green call is held at amber when
   confirmation points the other way. Quarters 3-4 = average of market tightness, supplier inventory and AI demand.
4. Composite above +0.4 is Red (upward cost pressure), -0.1 to +0.4 Amber (mixed signals), below -0.1 Green
   (easing: flat to down). With fewer than two groups holding current data there is no call. A move between colours
   shows on the page only after two weekly runs in a row agree.
5. The same calculation is replayed at every past quarter end with only the data published by then (mew/replay.py),
   with equal and with the note's weights, with and without the confirmation check, against TrendForce's published
   figures and PC DRAM / client SSD prices measured from its own prints.
"""
import datetime as dt
import json
import math
import statistics as st
import sys

import functools

from . import catalog as cat
from . import pc
from . import series as S
from . import readings as rd
from . import replay as rp
from .common import (DATA, SITE_DATA, add_quarters, num, path, quarter_end, quarter_of, read_json,
                     today, write_csv, write_json)
from .common import read_csv as _read_csv


@functools.lru_cache(maxsize=None)
def _cached(p):
    return tuple(_read_csv(p))


def read_csv(p):
    """Input files do not change during a run, so each is read once (the backtest replays 40+ quarters)."""
    return list(_cached(p))

K = 8            # trailing observations for the z-score
THR = 0.5        # |z| needed for a vote
RED, GREEN = 0.4, -0.1

D = dt.date


def pdate(s):
    s = str(s or "")[:10]
    try:
        return D.fromisoformat(s)
    except ValueError:
        return None


# ---------------------------------------------------------------- raw data -> point-in-time series
# A series is a list of (date, available_date, value), sorted by date.

def board_series(board, match):
    rows = read_csv(path("boards", board + ".csv"))
    out = {}
    for r in rows:
        if not match(r["item"]):
            continue
        d, v = pdate(r["as_of"]) or pdate(r["fetched"]), num(r["avg"])
        if d and v is not None:
            out[d] = v
    return [(d, d, v) for d, v in sorted(out.items())]


def seed_spot(series_id):
    rows = read_csv(path("seed", "spot_weekly.csv"))
    return [(pdate(r["date"]), pdate(r["date"]), float(r["value"])) for r in rows if r["series"] == series_id]


def merge(*series):
    out = {}
    for s in series:
        for d, a, v in s:
            out[d] = (a, v)  # later sources win on the same date
    return [(d, a, v) for d, (a, v) in sorted(out.items())]


def weekly(series):
    """Last observation in each week."""
    wk = {}
    for d, a, v in series:
        wk[d.isocalendar()[:2]] = (d, a, v)
    return [wk[k] for k in sorted(wk)]


def spread_series(spot, contract, tol_days=7):
    """Spot premium over contract, in %, at each monthly contract print, against the spot reading nearest that
    print (within tol_days). Never pairs this week's spot with an old contract price."""
    out = []
    for cd, ca, cv in contract:
        near = [(abs((d - cd).days), d, a, v) for d, a, v in spot if abs((d - cd).days) <= tol_days]
        if near and cv:
            _, d, a, v = min(near)
            out.append((cd, max(a, ca), round((v / cv - 1) * 100, 2)))
    return out


# ---------------------------------------------------------------- SEC EDGAR
def edgar_rows(ticker):
    return read_csv(path("edgar", ticker + ".csv"))


def quarterly(rows, concepts, as_of=None, instant=False):
    """Calendar-quarter values from XBRL facts, using only facts filed by as_of.
    Returns {quarter: (value, available_date)}."""
    best = {}
    for c_rank, c in enumerate(concepts):
        facts = {}
        for r in rows:
            if r["concept"] != c:
                continue
            filed = pdate(r["filed"])
            if as_of and (not filed or filed > as_of):
                continue
            key = (r["start"], r["end"])
            if key not in facts or filed >= facts[key][1]:
                facts[key] = (float(r["val"]), filed)
        quarters = {}
        if instant:
            for (s, e), (v, f) in facts.items():
                ed = pdate(e)
                if ed:
                    q = quarter_of(ed)
                    if q not in quarters or ed > quarters[q][2]:
                        quarters[q] = (v, f, ed)
        else:
            by_start = {}
            for (s, e), (v, f) in facts.items():
                sd, ed = pdate(s), pdate(e)
                if sd and ed:
                    by_start.setdefault(sd, []).append((ed, v, f))
            for sd, lst in by_start.items():
                lst.sort()
                for i, (ed, v, f) in enumerate(lst):
                    days = (ed - sd).days
                    qs, qv, qf = None, None, None
                    if 80 <= days <= 100:
                        qs, qv, qf = sd, v, f
                    else:
                        prev = [(e2, v2, f2) for e2, v2, f2 in lst[:i] if 80 <= (ed - e2).days <= 100]
                        if prev:
                            e2, v2, f2 = prev[-1]
                            qs, qv, qf = e2 + dt.timedelta(days=1), v - v2, max(f, f2)
                    if qs is None:
                        continue
                    mid = qs + (ed - qs) / 2
                    q = quarter_of(mid)
                    direct = 80 <= days <= 100
                    if q not in quarters or (direct and not quarters[q][3]):
                        quarters[q] = (qv, qf, ed, direct)
        for q, val in quarters.items():
            if q not in best:  # earlier concepts in the list win
                best[q] = (val[0], val[1])
    return best


def ttm_yoy(qvals):
    """Trailing-four-quarter sum, year on year, in %. Input {quarter: (value, available)}."""
    out = []
    for q in sorted(qvals):
        cur = [qvals.get(add_quarters(q, -i)) for i in range(4)]
        old = [qvals.get(add_quarters(q, -4 - i)) for i in range(4)]
        if all(cur) and all(old) and sum(o[0] for o in old) > 0:
            avail = max(x[1] for x in cur if x[1])
            out.append((quarter_end(q), avail, round((sum(c[0] for c in cur) / sum(o[0] for o in old) - 1) * 100, 2)))
    return out


def group_ttm_yoy(tickers, concepts, as_of):
    """Year-on-year growth of the trailing-four-quarter total across companies that have both windows."""
    per = {t: quarterly(edgar_rows(t), concepts, as_of) for t in tickers}
    quarters = sorted({q for v in per.values() for q in v})
    out = []
    for q in quarters:
        cur_tot = old_tot = 0.0
        avail, used = None, 0
        for t, qv in per.items():
            cur = [qv.get(add_quarters(q, -i)) for i in range(4)]
            old = [qv.get(add_quarters(q, -4 - i)) for i in range(4)]
            if all(cur) and all(old):
                cur_tot += sum(abs(c[0]) for c in cur)
                old_tot += sum(abs(o[0]) for o in old)
                a = max(c[1] for c in cur if c[1])
                avail = a if avail is None or a > avail else avail
                used += 1
        if used >= max(1, len(tickers) - 1) and old_tot > 0:
            out.append((quarter_end(q), avail, round((cur_tot / old_tot - 1) * 100, 2)))
    return out


REV = ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet"]
CAPEX = ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"]


def micron(as_of):
    rows = edgar_rows("MU")
    rev = quarterly(rows, REV, as_of)
    gp = quarterly(rows, ["GrossProfit"], as_of)
    cogs = quarterly(rows, ["CostOfGoodsAndServicesSold", "CostOfRevenue"], as_of)
    inv = quarterly(rows, ["InventoryNet"], as_of, instant=True)
    gm, dio = [], []
    for q in sorted(rev):
        r = rev[q]
        cost = (r[0] - gp[q][0]) if q in gp else (cogs[q][0] if q in cogs else None)
        if q in gp and r[0]:
            gm.append((quarter_end(q), max(r[1], gp[q][1]), round(gp[q][0] / r[0] * 100, 2)))
        if q in inv and cost:
            dio.append((quarter_end(q), max(r[1], inv[q][1]), round(inv[q][0] / cost * 91, 1)))
    capex = ttm_yoy({q: (abs(v), a) for q, (v, a) in quarterly(rows, CAPEX, as_of).items()})
    return gm, dio, capex


# ---------------------------------------------------------------- Taiwan monthly revenue and equities
def month_end(y, mo):
    return D(y + (mo == 12), mo % 12 + 1, 1) - dt.timedelta(days=1)


def taiwan_monthly(sid):
    return {(int(r["year"]), int(r["month"])): float(r["revenue"]) for r in read_csv(path("taiwan", sid + ".csv"))}


def taiwan_check(sid):
    """Compare the latest month with the exchange's own monthly revenue release (TWSE or TPEx open data).
    A mismatch over 0.5% quarantines that month: it is shown, flagged and left out of the score."""
    off = (read_json(path("taiwan", "official.json"), {}) or {}).get(sid)
    m = taiwan_monthly(sid)
    if not off or not off.get("revenue"):
        return {"status": "not checked", "detail": "The exchange's release could not be read this week."}
    mine = m.get((off["year"], off["month"]))
    label = dt.date(off["year"], off["month"], 1).strftime("%b %Y")
    if mine is None:
        return {"status": "not checked", "detail": f"{label} is not in the stored series yet."}
    gap = abs(mine / off["revenue"] - 1) * 100
    if gap > 0.5:
        return {"status": "quarantined", "month": [off["year"], off["month"]],
                "detail": f"{label}: stored revenue differs from the exchange's release by {gap:.1f}%; left out of the score.",
                "source_url": off.get("source_url")}
    return {"status": "verified", "detail": f"{label} matches the exchange's monthly revenue release.", "source_url": off.get("source_url")}


def taiwan_rev3(sid):
    """3-month average monthly revenue in NT$ billion, dated at month end and public ten days later. A quarantined
    month (see taiwan_check) and anything after it are left out."""
    m = taiwan_monthly(sid)
    chk = taiwan_check(sid)
    stop = tuple(chk["month"]) if chk["status"] == "quarantined" else None
    out = []
    for (y, mo) in sorted(m):
        if stop and (y, mo) >= stop:
            break
        def back(k):
            t = y * 12 + mo - 1 - k
            return m.get((t // 12, t % 12 + 1))
        cur = [back(i) for i in range(3)]
        if all(cur):
            end = month_end(y, mo)
            out.append((end, end + dt.timedelta(days=10), round(sum(cur) / 3 / 1e9, 3)))
    return out


def taiwan_reported(sid, d):
    """The month's revenue as the company reports it: NT$ billion, change on a year earlier and on the month before."""
    m = taiwan_monthly(sid)
    y, mo = d.year, d.month
    cur, ly = m.get((y, mo)), m.get((y - 1, mo))
    pm = m.get((y - (mo == 1), 12 if mo == 1 else mo - 1))
    if cur is None:
        return None
    yoy = f", {(cur / ly - 1) * 100:+.1f}% YoY" if ly else ""
    mom = f", {(cur / pm - 1) * 100:+.1f}% MoM" if pm else ""
    return f"NT${cur / 1e9:,.2f}bn in {d.strftime('%b %Y')}{yoy}{mom}"


def mu_fiscal():
    """Calendar bucket -> Micron's own fiscal quarter label, period end and first filing date."""
    out = {}
    for r in edgar_rows("MU"):
        if r["concept"] not in ("GrossProfit", "InventoryNet"):
            continue
        end, filed = pdate(r["end"]), pdate(r["filed"])
        fq = {11: 1, 12: 1, 2: 2, 3: 2, 5: 3, 6: 3, 8: 4, 9: 4}.get(end.month) if end else None
        if not fq or not filed:
            continue
        fy = end.year + (1 if end.month >= 11 else 0)
        bucket = quarter_of(end - dt.timedelta(days=45))
        cur = out.get(bucket)
        if cur is None or filed < cur["filed"]:
            out[bucket] = {"label": f"FQ{fq} FY{fy % 100:02d}", "end": end, "filed": filed}
    return out


def equity(sym):
    rows = read_csv(path("equities", sym.replace("^", "") + ".csv"))
    return [(pdate(r["date"]), pdate(r["date"]), float(r["close"])) for r in rows if pdate(r["date"])]


# ---------------------------------------------------------------- indicator catalogue
SRC = {
    "tf_dram_spot": ("TrendForce DRAM price board (live) and archived DRAMeXchange price pages (Internet Archive)", "https://www.trendforce.com/price/dram/dram_spot"),
    "tf_dram_contract": ("TrendForce DRAM contract table (live board and archived copies)", "https://www.trendforce.com/price/dram/dram_contract"),
    "tf_module_spot": ("TrendForce module spot table (live board and archived copies)", "https://www.trendforce.com/price/dram/dram_spot"),
    "tf_wafer_spot": ("TrendForce NAND wafer spot (live board and archived DRAMeXchange pages)", "https://www.trendforce.com/price/flash/wafer_spot"),
    "sec_mu": ("Micron 10-Q and 10-K filings (SEC XBRL)", "https://data.sec.gov/api/xbrl/companyfacts/CIK0000723125.json"),
    "sec_hyper": ("Microsoft, Alphabet, Amazon, Meta and Oracle filings (SEC XBRL)", "https://www.sec.gov/edgar/search/"),
    "sec_equip": ("Applied Materials, Lam Research and KLA filings (SEC XBRL)", "https://www.sec.gov/edgar/search/"),
    "sec_pc": ("HP Inc. and Dell Technologies filings (SEC XBRL)", "https://www.sec.gov/edgar/search/"),
    "finmind_2408": ("Nanya Technology monthly revenue (TWSE, via FinMind open data)", "https://finmindtrade.com/"),
    "finmind_8299": ("Phison Electronics monthly revenue (TPEx, via FinMind open data)", "https://finmindtrade.com/"),
    "finmind_odm": ("Compal Electronics monthly revenue (TWSE, via FinMind open data)", "https://finmindtrade.com/"),
    "finmind_odm3": ("Quanta, Wistron and Inventec monthly revenue (TWSE, via FinMind open data)", "https://finmindtrade.com/"),
    "manual_capex": ("Hyperscaler capex guidance changes, entered by hand from public reports (data/manual/capex_guidance.csv)",
                     "https://github.com/sumitburad/memory-early-warning/blob/main/data/manual/capex_guidance.csv"),
    "manual_hbm": ("HBM share of DRAM wafers, entered by hand from public reports (data/manual/hbm_shift.csv)",
                   "https://github.com/sumitburad/memory-early-warning/blob/main/data/manual/hbm_shift.csv"),
    "yahoo_mu": ("Micron share price (weekly close)", "https://finance.yahoo.com/quote/MU"),
    "yahoo_skh": ("SK hynix share price (weekly close)", "https://finance.yahoo.com/quote/000660.KS"),
    "yahoo_brent": ("Brent crude futures, weekly close (EIA publishes the spot series)", "https://finance.yahoo.com/quote/BZ%3DF"),
}

# Scored groups, following the document's tiers. Tier 1 (direction): market tightness and supplier inventory for
# the next 1-2 quarters, plus AI demand for quarters 3-4. Tier 2 (confirmation): may hold the near-term call at Amber
# when it points the other way. Tier 3 (capacity, new fabs, equipment) sizes and times a move; it never votes.
GROUPS = {
    "tightness": "Market tightness",
    "inventory": "Supplier inventory",
    "demand": "AI demand",
    "corroboration": "Confirmation",
}
NEAR = ["tightness", "inventory"]
FAR = ["tightness", "inventory", "demand"]
GATE = "corroboration"
# The document's weights (lead x reliability), memory signals only: spot/spread 0.20, inventory 0.18, HBM 0.15,
# hyperscaler capex 0.12. Tested against equal weights in the replay; WEIGHTING holds the one in use.
DOC_WEIGHTS = {"tightness": {"DRAM": 0.20, "NAND": 0.20}, "inventory": {"DRAM": 0.18, "NAND": 0.18},
               "demand": {"DRAM": 0.27, "NAND": 0.12}}
# Chosen by the replay (rule fixed before looking: the highest pooled hit rate on realized windows among the four
# combinations, with at least 80% of the most calls; ties to the simpler rule). On 16 Dec 2026: the note's weights
# without the confirmation hold, 59% (23 of 39) against 55-57% for the others. On the quarters where persistence could
# be scored too they only tied with it (18 of 30 each). The hold kept calls at amber near
# turns (2018), when company revenue lags the turn. Confirmation is still shown beside each near-term call.
WEIGHTING = "document"
USE_GATE = False
LOOKBACK_DAYS = 730          # about 8 quarters, the document's look-back
MIN_POINTS = {"weekly": 26, "monthly": 12, "quarterly": 6}
STALE_DAYS = {"weekly": 21, "monthly": 75, "quarterly": 200, "event": 200}


@functools.lru_cache(maxsize=None)
def _spot():
    """Weekly price series used by the signals (one reading per week)."""
    w = S.weekly_last
    return {k: w(S.plain(k)) for k in ("ddr4_8gb_spot", "ddr5_16gb_spot", "ddr4_16gb_spot", "wafer_512_tlc",
                                        "ddr5_16gb_udimm", "ddr4_16gb_udimm", "ddr4_8gb_udimm")}


@functools.lru_cache(maxsize=None)
def price_signals():
    """The document's top-priority price signals, built once from the full history (each point uses only data
    up to its own date, so cutting at a past date is point in time)."""
    sp = _spot()
    inv4 = merge(S.ratio(sp["ddr4_8gb_spot"], sp["ddr4_8gb_udimm"], 8),       # 8 x 8Gb chips in an 8GB module
                 S.ratio(sp["ddr4_16gb_spot"], sp["ddr4_16gb_udimm"], 8))     # 8 x 16Gb chips in a 16GB module
    return {
        "mom_ddr4": S.momentum(sp["ddr4_8gb_spot"]),
        "mom_ddr5": S.momentum(sp["ddr5_16gb_spot"]),
        "mom_wafer": S.chain_momentum("wafer_512_tlc", "wafer_256_tlc", "flash_mlc64_spot"),
        "inv_ddr5": S.ratio(sp["ddr5_16gb_spot"], sp["ddr5_16gb_udimm"], 8),    # 8 x 16Gb chips in a 16GB module
        "inv_ddr4": inv4,
        "spread_ddr4": weekly_spread_pit(sp["ddr4_8gb_spot"], S.plain("ddr4_8gb_contract")),
    }


def weekly_spread_pit(spot, contract, max_age=92):
    """Each spot week over the latest contract print already published that week (the free table lags a month or
    more, so a print counts from the day it was first seen) and at most max_age days old, in %."""
    out = []
    for d, _, v in spot:
        prior = [c for c in contract if c[1] <= d and 0 <= (d - c[0]).days <= max_age and c[2]]
        if prior:
            c = max(prior, key=lambda x: x[0])
            out.append((d, d, round((v / c[2] - 1) * 100, 2)))
    return out


def capex_level(tickers, as_of):
    """Quarterly capex summed across the companies, $bn, for quarters where every company has filed."""
    per = {t: quarterly(edgar_rows(t), CAPEX, as_of) for t in tickers}
    qs = sorted({q for v in per.values() for q in v})
    out = []
    for q in qs:
        have = [per[t][q] for t in tickers if q in per[t]]
        if len(have) == len(tickers):
            out.append((quarter_end(q), max(a for _, a in have), round(sum(abs(v) for v, _ in have) / 1e9, 2)))
    return out


def pc_dio(as_of):
    """Average inventory days of HP Inc. and Dell (inventory / cost of sales x 91), per calendar quarter."""
    per = {}
    for t in ("HPQ", "DELL"):
        rows = edgar_rows(t)
        inv = quarterly(rows, ["InventoryNet"], as_of, instant=True)
        cogs = quarterly(rows, ["CostOfRevenue", "CostOfGoodsAndServicesSold"], as_of)
        per[t] = {q: (inv[q][0] / cogs[q][0] * 91, max(inv[q][1], cogs[q][1])) for q in inv if q in cogs and cogs[q][0]}
    out = []
    for q in sorted(set(per["HPQ"]) & set(per["DELL"])):
        vals = [per["HPQ"][q], per["DELL"][q]]
        out.append((quarter_end(q), max(a for _, a in vals), round(st.mean(v for v, _ in vals), 1)))
    return out


def revenue_sum3(sids):
    """3-month average of the companies' combined monthly revenue, NT$bn (months where all have reported)."""
    ms = [taiwan_monthly(s) for s in sids]
    keys = sorted(set.intersection(*[set(m) for m in ms])) if ms and all(ms) else []
    tot = {k: sum(m[k] for m in ms) for k in keys}
    out = []
    for (y, mo) in keys:
        def back(k):
            t = y * 12 + mo - 1 - k
            return tot.get((t // 12, t % 12 + 1))
        cur = [back(i) for i in range(3)]
        if all(cur):
            end = month_end(y, mo)
            out.append((end, end + dt.timedelta(days=10), round(sum(cur) / 3 / 1e9, 3)))
    return out


def manual_series(pid, window_days=None):
    """Hand-entered public readings as a series. With window_days, each point is the sum over that many days
    (for event counts such as guidance raises and cuts)."""
    pts = [(pdate(r["date"]), r["value"]) for r in manual_rows(pid) if pdate(r["date"]) and r["value"] is not None]
    if not window_days:
        return [(d, d, v) for d, v in pts]
    out = []
    for d, _ in pts:
        out.append((d, d, sum(v for e, v in pts if 0 <= (d - e).days < window_days)))
    return merge(out)


def _vote(rec, s, as_of):
    """Vote of one indicator at as_of: a band rule on the reading itself, or its z-score against the last 8
    quarters of its own history (the document's method)."""
    freq = rec["frequency"]
    stale = (as_of - s[-1][0]).days > STALE_DAYS[freq]
    rec["stale"] = stale
    latest = s[-1][2]
    if rec["rule"] == "band":
        lo, hi = rec["band"]
        raw = 1 if latest >= hi else -1 if latest <= lo else 0
    else:
        hist = [v for d, _, v in s[:-1] if (s[-1][0] - d).days <= LOOKBACK_DAYS]
        if len(hist) < MIN_POINTS.get(freq, 6):
            return None
        mu, sd = st.mean(hist), st.pstdev(hist)
        z = (latest - mu) / sd if sd > 0 else 0.0
        rec.update(mean8=round(mu, 3), z=round(z, 2), lookback_n=len(hist))
        raw = 1 if z >= THR else -1 if z <= -THR else 0
    return None if stale else raw * rec["direction"]


def build_indicators(as_of):
    """Every indicator as a point-in-time series cut at as_of. Returns {id: dict}."""
    def cut(s):
        # what counts is the day a reading became public: a filed quarter is dated at its calendar quarter end, which
        # can still lie ahead (Micron files its quarter to early December before the calendar quarter closes)
        return [(d, a, v) for d, a, v in s if d and (a or d) <= as_of]

    sp, sig = _spot(), price_signals()
    gm, dio, mu_capex = micron(as_of)
    hyper = capex_level(["MSFT", "GOOGL", "AMZN", "META", "ORCL"], as_of)
    equip = group_ttm_yoy(["AMAT", "LRCX", "KLAC"], REV, as_of)
    B = "band"
    defs = [
        # id, name, products, group, direction, unit, series, source, frequency, rule, band (lo, hi)
        ("mom_ddr4", "DDR4 8Gb spot momentum (last 13 weeks vs the 13 before)", ["DRAM"], "tightness", 1, "%",
         sig["mom_ddr4"], "tf_dram_spot", "weekly", B, (-5, 5)),
        ("mom_ddr5", "DDR5 16Gb spot momentum (last 13 weeks vs the 13 before)", ["DRAM"], "tightness", 1, "%",
         sig["mom_ddr5"], "tf_dram_spot", "weekly", B, (-5, 5)),
        ("inv_ddr5", "DDR5 chips vs module: 8 x 16Gb chip spot over the 16GB module spot", ["DRAM"], "tightness", 1, "x",
         sig["inv_ddr5"], "tf_module_spot", "weekly", B, (0.9, 1.1)),
        ("inv_ddr4", "DDR4 chips vs module: 8 chips' spot over the module spot", ["DRAM"], "tightness", 1, "x",
         sig["inv_ddr4"], "tf_module_spot", "weekly", B, (0.9, 1.1)),
        ("spread_ddr4", "DDR4 8Gb spot premium over the latest contract price", ["DRAM"], "tightness", 1, "%",
         sig["spread_ddr4"], "tf_dram_contract", "weekly", B, (-10, 10)),
        ("mom_wafer", "NAND wafer spot momentum (last 13 weeks vs the 13 before)", ["NAND"], "tightness", 1, "%",
         sig["mom_wafer"], "tf_wafer_spot", "weekly", B, (-5, 5)),
        ("mu_dio", "Micron inventory days", ["DRAM", "NAND"], "inventory", -1, "days", dio, "sec_mu", "quarterly", "z", None),
        ("hyper_capex", "Hyperscaler capex per quarter", ["DRAM", "NAND"], "demand", 1, "$bn", hyper, "sec_hyper",
         "quarterly", "z", None),
        ("capex_guide", "Hyperscaler capex guidance: raises minus cuts, last 6 months", ["DRAM", "NAND"], "demand", 1,
         "net raises", manual_series("capex_guidance", 183), "manual_capex", "event", B, (-2, 2)),
        ("hbm_shift", "HBM share of DRAM wafers: expected rise over the next year", ["DRAM"], "demand", 1, "pts",
         manual_series("hbm_shift"), "manual_hbm", "event", B, (0, 3)),
        ("nanya_rev", "Nanya monthly revenue", ["DRAM"], "corroboration", 1, "NT$bn", taiwan_rev3("2408"), "finmind_2408",
         "monthly", "z", None),
        ("phison_rev", "Phison monthly revenue", ["NAND"], "corroboration", 1, "NT$bn", taiwan_rev3("8299"), "finmind_8299",
         "monthly", "z", None),
        ("mu_gm", "Micron gross margin", ["DRAM", "NAND"], "corroboration", 1, "%", gm, "sec_mu", "quarterly", "z", None),
        ("odm_nb", "Compal monthly revenue (notebook builds)", ["DRAM", "NAND"], "corroboration", 1, "NT$bn",
         taiwan_rev3("2324"), "finmind_odm", "monthly", "z", None),
        ("pc_dio", "PC makers' inventory days (HP Inc. and Dell)", ["DRAM", "NAND"], "corroboration", -1, "days",
         pc_dio(as_of), "sec_pc", "quarterly", "z", None),
        # context only: shown on the page, never in a vote
        ("spot_ddr5", "DDR5 16Gb spot price", ["DRAM"], "context", 1, "$ per chip", sp["ddr5_16gb_spot"], "tf_dram_spot", "weekly", "z", None),
        ("spot_ddr4", "DDR4 8Gb spot price", ["DRAM"], "context", 1, "$ per chip", sp["ddr4_8gb_spot"], "tf_dram_spot", "weekly", "z", None),
        ("spot_wafer", "512Gb TLC NAND wafer spot price", ["NAND"], "context", 1, "$ per 512Gb", sp["wafer_512_tlc"], "tf_wafer_spot", "weekly", "z", None),
        ("mu_capex", "Micron capex growth", ["DRAM", "NAND"], "capacity", -1, "% YoY", mu_capex, "sec_mu", "quarterly", "z", None),
        ("equip_rev", "Chip-equipment makers' revenue growth", ["DRAM", "NAND"], "capacity", -1, "% YoY", equip, "sec_equip", "quarterly", "z", None),
        ("odm_srv", "Quanta, Wistron and Inventec monthly revenue (notebooks and AI servers)", ["DRAM", "NAND"], "context", 1,
         "NT$bn", revenue_sum3(["2382", "3231", "2356"]), "finmind_odm3", "monthly", "z", None),
        ("eq_mu", "Micron share price", ["DRAM", "NAND"], "context", 1, "$", equity("MU"), "yahoo_mu", "weekly", "z", None),
        ("eq_skh", "SK hynix share price", ["DRAM"], "context", 1, "KRW", equity("000660.KS"), "yahoo_skh", "weekly", "z", None),
        ("energy", "Brent crude price (energy cost proxy)", ["DRAM", "NAND"], "context", 1, "$ per barrel", equity("BZ=F"), "yahoo_brent", "weekly", "z", None),
    ]
    out = {}
    for iid, name, prods, grp, direction, unit, series, src, freq, rule, band in defs:
        s = cut(series)
        rec = {"id": iid, "name": name, "products": prods, "group": grp, "direction": direction, "unit": unit,
               "frequency": freq, "rule": rule, "band": band, "source": SRC[src][0], "source_url": SRC[src][1],
               "n": len(s), "latest": None, "as_of": None, "mean8": None, "z": None, "vote": None, "series": s}
        if s:
            rec["latest"], rec["as_of"] = s[-1][2], s[-1][0].isoformat()
            rec["available"] = s[-1][1].isoformat() if s[-1][1] else rec["as_of"]
            rec["vote"] = _vote(rec, s, as_of)
        out[iid] = rec
    return out


MIN_GROUPS = 2


def state_of(c):
    if c is None:
        return None
    return "Red" if c > RED else "Green" if c < GREEN else "Amber"


def _weight(g, product, weighting):
    return DOC_WEIGHTS[g][product] if weighting == "document" else 1.0


def score(ind, product, weighting=None, gate=None):
    weighting = weighting or WEIGHTING
    gate = USE_GATE if gate is None else gate
    groups = {}
    for g in GROUPS:
        members = [r for r in ind.values() if product in r["products"] and r["group"] == g and r["vote"] is not None]
        tally = {"up": sum(1 for r in members if r["vote"] > 0), "down": sum(1 for r in members if r["vote"] < 0),
                 "neutral": sum(1 for r in members if r["vote"] == 0)}
        if not members:
            groups[g] = {"vote": None, "driver": None, "members": [], "tally": tally}
            continue
        vote = (tally["up"] > tally["down"]) - (tally["down"] > tally["up"])
        side = [r for r in members if r["vote"] == vote and vote != 0]
        driver = max(side, key=lambda r: abs(r["z"] if r.get("z") is not None else 1))["id"] if side else None
        groups[g] = {"vote": vote, "driver": driver, "members": [r["id"] for r in members], "tally": tally}
    res = {"groups": groups, "weighting": weighting}
    for name, gl, label in (("near", NEAR, "next 1-2 quarters"), ("far", FAR, "quarters 3-4")):
        have = [(g, groups[g]["vote"]) for g in gl if groups[g]["vote"] is not None]
        comp = None
        if len(have) >= MIN_GROUPS:  # no call unless at least two of the horizon's groups have current data
            w = {g: _weight(g, product, weighting) for g, _ in have}
            comp = round(sum(w[g] * v for g, v in have) / sum(w.values()), 2)
        member_votes = [ind[m]["vote"] for g in gl for m in groups[g]["members"] if ind[m]["vote"]]
        if comp is None or comp == 0 or not member_votes:
            conf, agree = "Low", None
        else:
            agree = sum(1 for v in member_votes if (v > 0) == (comp > 0)) / len(member_votes)
            # signal agreement, not forecast confidence: how many of the signals point the same way
            conf = "High" if agree >= 0.75 and len(member_votes) >= 4 else "Medium" if agree >= 0.5 else "Low"
        state = state_of(comp)
        held = None
        if name == "near" and gate and state in ("Red", "Green"):
            cv = groups[GATE]["vote"]
            if cv and (cv > 0) != (state == "Red"):
                held = {"from": state, "confirmation": "up" if cv > 0 else "down"}
                state = "Amber"
        res[name] = {"horizon": label, "composite": comp, "state": state, "confidence": conf,
                     "agreement": None if agree is None else round(agree * 100), "groups_used": gl, "held": held}
    res["near"]["confirmation"] = groups[GATE]["vote"]
    return res


# ---------------------------------------------------------------- contract price history (the outcome)
def contract_history():
    """The outcome: TrendForce's published quarterly contract price changes, from data/seed/contract_quarterly.csv.
    Each new quarter is added there by hand, with its source link, once TrendForce publishes it; git keeps every edit.
    Where only TrendForce's forecast for a quarter was ever published, basis says "forecast" and the backtest reports
    its hit rate with and without those quarters."""
    rows = read_csv(path("seed", "contract_quarterly.csv"))
    out = {"DRAM": {}, "NAND": {}}
    for r in rows:
        out[r["product"]][r["quarter"]] = {"qoq": float(r["qoq_pct"]), "basis": r["basis"], "source_url": r["source_url"].split(" ")[0],
                                           "low": num(r.get("low_pct")), "high": num(r.get("high_pct"))}
    return out


STATE_FIELDS = ["run_date", "product", "horizon", "composite", "raw_state", "state", "method"]
# Bump when the scoring rules change: states from an older method are not carried over by the confirmation rule.
METHOD_VERSION = "2026-12-23 filing dates, wafer dates"


def confirm_states(result, run_date):
    """A state shown on the page changes only when two weekly runs in a row agree."""
    p = path("history", "states.csv")
    rows = [r for r in _read_csv(p) if r["run_date"] != run_date]
    for product, res in result.items():
        for hz in ("near", "far"):
            mine = [r for r in rows if r["product"] == product and r["horizon"] == hz and r.get("method") == METHOD_VERSION]
            raw = res[hz]["state"]  # None = no call (too few groups with current data)
            shown, pending = raw, None
            if mine:
                prev_shown, prev_raw = mine[-1]["state"] or None, mine[-1]["raw_state"] or None
                # a move between two colours waits for a second run; "no call" shows at once
                if raw and prev_shown and raw != prev_shown and raw != prev_raw:
                    shown, pending = prev_shown, raw
            res[hz]["raw_state"] = raw
            res[hz]["state"] = shown
            res[hz]["pending"] = pending
            rows.append({"run_date": run_date, "product": product, "horizon": hz, "composite": res[hz]["composite"],
                         "raw_state": raw, "state": shown, "method": METHOD_VERSION})
    write_csv(p, rows, STATE_FIELDS)
    return rows


# ---------------------------------------------------------------- the signal table on the page
def _raw(rec):
    """The reading's push before its direction (+1 up, -1 down, 0 neither); None while it cannot be read yet."""
    if rec["latest"] is None:
        return None
    if rec["rule"] == "band":
        lo, hi = rec["band"]
        return 1 if rec["latest"] >= hi else -1 if rec["latest"] <= lo else 0
    if rec["z"] is None:
        return None
    return 1 if rec["z"] >= THR else -1 if rec["z"] <= -THR else 0


def _impact(rec, scored):
    feeds = " and ".join(rec["products"])
    if rec["latest"] is None:
        return {"code": "none", "label": "No data this week"}
    raw = _raw(rec)
    if raw is None:
        return {"code": "wait", "label": f"Building history ({rec['n']} readings; needs about 8 quarters)"}
    if rec.get("stale"):
        return {"code": "wait", "label": "Too old to count"}
    push = raw * rec["direction"]
    code = {1: "up", -1: "down", 0: "flat"}[push]
    if not scored:
        return {"code": "ctx-" + code, "label": {1: "Up", -1: "Down", 0: "Neutral"}[push] + " · context, not scored"}
    return {"code": code, "label": {1: f"Pushes {feeds} costs up", -1: f"Eases {feeds} costs", 0: "Neutral"}[push]}


def _meaning(rec, m, prev):
    if rec["latest"] is None:
        return "No reading this week."
    head = cat.change_words(rec["latest"], prev[1] if prev else None, rec["unit"])
    if prev and head not in ("First reading", "—"):
        head += " since " + cat.fmt_date(prev[0], rec["frequency"])
    raw = _raw(rec)
    if rec["rule"] == "band":
        lo, hi = rec["band"]
        val = cat.fmt_value(rec["latest"], rec["unit"])
        if raw == 1:
            return f"{head}; at {val} it is at or above {cat.fmt_value(hi, rec['unit'])}, which {m['up']}."
        if raw == -1:
            return f"{head}; at {val} it is at or below {cat.fmt_value(lo, rec['unit'])}, which {m['down']}."
        return f"{head}; at {val} it is inside the neutral band, so no push either way."
    if raw is None:
        return head + ". Counts once it has about 8 quarters of history."
    pos = cat.position_words(rec["z"])
    if (head.startswith("Down") and rec["z"] >= THR) or (head.startswith("Up") and rec["z"] <= -THR):
        pos = "still " + pos
    if rec["z"] >= THR:
        return f"{head}; {pos}, which {m['up']}."
    if rec["z"] <= -THR:
        return f"{head}; {pos}, which {m['down']}."
    return f"{head}; {pos}, so no push either way."


def _reading(value, display, as_of, frequency):
    return None if value is None else {"value": value, "display": display, "as_of": str(as_of)[:10], "date": cat.fmt_date(as_of, frequency)}


def manual_rows(pid):
    out = []
    for r in read_csv(path("manual", pid + ".csv")):
        v, d = num(r.get("value")), pdate(r.get("date"))
        if v is not None and d:
            out.append({"date": d, "value": v, "unit": (r.get("unit") or "").strip(), "note": (r.get("note") or "").strip(),
                        "source_url": (r.get("source_url") or "").strip()})
    return sorted(out, key=lambda x: x["date"])


@functools.lru_cache(maxsize=None)
def _fiscal():
    return mu_fiscal()


def fiscal_label(iso):
    """Micron's own quarter for a calendar-bucketed reading, e.g. 'FQ4 FY26 (to 3 Sep 2026; filed 30 Sep 2026)'."""
    if not iso:
        return "—"
    f = _fiscal().get(quarter_of(pdate(iso)))
    if not f:
        return cat.fmt_date(iso, "quarterly")
    return f"{f['label']}, quarter to {f['end'].day} {f['end']:%b %Y}, SEC filing {f['filed'].day} {f['filed']:%b %Y}"


REPORTED = {"nanya_rev": "2408", "phison_rev": "8299"}
MICRON_IDS = ("mu_gm", "mu_dio", "mu_capex")


def signal_sections(ind, result, hist):
    """Every framework signal in the framework's lead-time sections, with latest and previous readings, its push on
    costs, and a plain-English reading built by fixed rules (no AI)."""
    rows = {}
    for iid, rec in ind.items():
        m = cat.META[iid]
        h = rec["history"]
        prev = h[-2] if len(h) >= 2 else None
        scored = rec["group"] in GROUPS
        rows[iid] = {
            "id": iid, "name": rec["name"], "framework": m["framework"], "component": m["component"],
            "kind": "scored" if scored else "context",
            "latest": _reading(rec["latest"], cat.fmt_value(rec["latest"], rec["unit"]), rec["as_of"], rec["frequency"]),
            "previous": _reading(prev[1], cat.fmt_value(prev[1], rec["unit"]), prev[0], rec["frequency"]) if prev else None,
            "impact": _impact(rec, scored), "meaning": _meaning(rec, m, prev),
            "strongest_for": [p for p in result if result[p]["groups"].get(rec["group"], {}).get("driver") == iid],
            "details": {"Measured here": m["measure"], "Type": m["type"], "Lead": m["lead"],
                        "Rule": f"Above its recent range it {m['up']}; below it, it {m['down']}.",
                        "Frequency": rec["frequency"], "Reliability": m["reliability"], "False-signal risk": m["risk"],
                        "Scoring": (f"band: up at {cat.fmt_value(rec['band'][1], rec['unit'])} or more, down at "
                                    f"{cat.fmt_value(rec['band'][0], rec['unit'])} or less" if rec["rule"] == "band"
                                    else "z-score against its own last 8 quarters (up at +0.5, down at -0.5)"),
                        "vs last 8 quarters (z)": rec["z"], "Readings so far": rec["n"]},
            "sources": [[rec["source"], rec["source_url"]]],
        }
        row = rows[iid]
        if iid in REPORTED:
            sid = REPORTED[iid]
            for key, pt in (("latest", (rec["as_of"], rec["latest"])), ("previous", prev)):
                if row[key] and pt and pt[0]:
                    row[key]["display"] = taiwan_reported(sid, pdate(pt[0])) or row[key]["display"]
            chk = taiwan_check(sid)
            row["details"]["Scored on"] = "3-month average revenue against its last 8 months (a level, not year-on-year growth)"
            row["details"]["Cross-check"] = chk["detail"]
            if chk["status"] == "quarantined":
                row["impact"] = {"code": "wait", "label": "Quarantined: check the data"}
            if chk.get("source_url", "").startswith("https://"):
                row["sources"].append(["Exchange's monthly revenue release", chk["source_url"]])
        if iid in MICRON_IDS:
            for key in ("latest", "previous"):
                if row[key]:
                    row[key]["date"] = fiscal_label(row[key]["as_of"])
            row["details"]["Quarters"] = "Micron's fiscal quarters (ending around early Mar, Jun, Sep and Dec), dated by period end and filing date; the replay uses the filing date."
    for p in cat.PLACEHOLDERS:
        mr = manual_rows(p["id"])
        details = {"Type": p["type"], "Lead": p["lead"], "Rule": p["rule"], "Frequency": p["frequency"],
                   "Reliability": p["reliability"], "False-signal risk": p["risk"], "Data": p["status"]}
        row = {"id": p["id"], "name": p["name"], "framework": p["name"], "component": p["component"], "details": details,
               "sources": [list(x) for x in p["sources"]], "strongest_for": []}
        if mr and p["id"] == "new_fabs":
            # dated by expected start: show the next opening and the one after, not the furthest date
            run_d = today()
            up = [x for x in mr if pdate(x["date"]) and pdate(x["date"]) >= run_d] or mr[-1:]
            nxt, then = up[0], (up[1] if len(up) > 1 else None)
            opening = lambda x: x["note"] + " (expected " + cat.fmt_date(x["date"], "monthly") + ")"  # noqa: E731
            row.update(kind="manual", latest=_reading(1, "Next: " + opening(nxt), nxt["date"], p["frequency"]),
                       previous=_reading(1, "Then: " + opening(then), then["date"], p["frequency"]) if then else None,
                       impact={"code": "manual", "label": "Context · entered by hand"},
                       meaning=(f"{len(up)} new fabs or phases are due between {cat.fmt_date(up[0]['date'], 'monthly')} and "
                                f"{cat.fmt_date(up[-1]['date'], 'monthly')}: most new DRAM output arrives from mid-2027 into 2028, "
                                "which sizes and times any easing. Shown for context; not scored."))
            if nxt["source_url"].startswith("https://"):
                row["sources"] = [["Source of the next opening", nxt["source_url"]]] + row["sources"]
        elif mr:
            last, before = mr[-1], (mr[-2] if len(mr) > 1 else None)
            def show(x):
                return cat.fmt_value(x["value"], x["unit"]) + (f" ({x['note']})" if x["note"] else "")
            head = cat.change_words(last["value"], before["value"] if before else None, last["unit"])
            if before and head != "First reading":
                head += " since " + cat.fmt_date(before["date"], p["frequency"])
            row.update(kind="manual", latest=_reading(last["value"], show(last), last["date"], p["frequency"]),
                       previous=_reading(before["value"], show(before), before["date"], p["frequency"]) if before else None,
                       impact={"code": "manual", "label": "Context · entered by hand"},
                       meaning=f"{head}. {p['rule']} Shown for context; not scored.")
            if last["source_url"].startswith("https://"):
                row["sources"] = [["Source of the latest reading", last["source_url"]]] + row["sources"]
        else:
            row.update(kind="placeholder", latest=None, previous=None, impact={"code": "none", "label": "No free feed"},
                       meaning=f"{p['rule']} Not scored: {p['status']}.")
        rows[p["id"]] = row
    for prod in ("DRAM", "PC DRAM", "NAND", "Client SSD"):
        qs = sorted(hist.get(prod) or {})
        measured = prod in ("PC DRAM", "Client SSD")
        if len(qs) < 2:
            rows["outcome_" + prod] = {
                "id": "outcome_" + prod, "name": f"{prod}: measured quarterly change", "framework": "Contract price print",
                "component": prod, "kind": "outcome", "latest": None, "previous": None,
                "impact": {"code": "outcome", "label": "Outcome"}, "strongest_for": [],
                "meaning": "Not enough prints yet to measure a quarter.", "details": {}, "sources": []}
            continue
        last, before = qs[-1], qs[-2]
        def show(q, prod=prod):
            r = hist[prod][q]
            rng = f", range {r['low']:+.0f}% to {r['high']:+.0f}%" if r.get("low") is not None and r.get("high") is not None else ""
            return f"{r['qoq']:+.1f}% QoQ ({r['basis']}{rng})"
        r = hist[prod][last]
        if measured:
            name = f"{prod}: " + ("SO-DIMM contract price, measured" if prod == "PC DRAM" else "PC-client OEM SSD contract price, measured")
            meaning = (f"Quarterly change in the average of TrendForce's published {r.get('item', '')} prints for "
                       f"{cat.fmt_date(quarter_end(last), 'quarterly')}. Measured from the price pages, not an estimate; "
                       "what a PC maker's memory and storage costs track. Not an input.")
            data = ("measured from TrendForce's live price board and archived copies of it ("
                    + ("at least two monthly prints a quarter" if prod == "PC DRAM" else "contract prices are published once a quarter, so one print sets a quarter") + ")")
            src = [["Latest print used", r["source_url"]]]
        else:
            name = f"{prod} contract price: " + ("published forecast" if r["basis"] == "forecast" else "published figure")
            meaning = (f"TrendForce's published {'forecast' if r['basis'] == 'forecast' else 'figure'} for "
                       f"{cat.fmt_date(quarter_end(last), 'quarterly')}" + (" (not yet realized)" if r['basis'] == 'forecast' else "")
                       + ". This is what the signals try to anticipate, not an input.")
            data = "published quarterly figures, added by hand to data/seed/contract_quarterly.csv"
            src = [["As published", r["source_url"]]]
        rows["outcome_" + prod] = {
            "id": "outcome_" + prod, "name": name, "framework": "Contract price print", "component": prod,
            "kind": "outcome", "latest": _reading(r["qoq"], show(last), quarter_end(last), "quarterly"),
            "previous": _reading(hist[prod][before]["qoq"], show(before), quarter_end(before), "quarterly"),
            "impact": {"code": "outcome", "label": "Outcome"}, "meaning": meaning, "strongest_for": [],
            "details": {"Type": "Coincident", "Lead": "0", "Rule": "Confirms what happened.", "Frequency": "quarterly",
                        "Reliability": "High", "False-signal risk": "Not a forecast input", "Data": data},
            "sources": src,
        }
    names = {i: r["name"] for i, r in ind.items()}
    out = []
    for sec in cat.SECTIONS:
        g = sec["key"]
        votes = None
        if g in GROUPS:
            votes = {p: {"vote": result[p]["groups"][g]["vote"], "driver": names.get(result[p]["groups"][g]["driver"])} for p in result}
        out.append(dict(sec, group_votes=votes, rows=[rows[i] for i in cat.ORDER[g] if i in rows]))
    return out


# ---------------------------------------------------------------- spot against contract, in the same units
MAX_CONTRACT_AGE = 62   # days: a spot week is compared only with a contract print at most this old
SO_DIMM_CHIPS = 4       # a DDR5 8GB SO-DIMM carries four 16Gb chips (8GB = 64Gb = 4 x 16Gb)


def manual_contract(pid):
    """Hand-entered contract prints from data/manual/<pid>.csv, same columns as other hand-entered readings."""
    return [(r["date"], r["date"], r["value"], r["note"] or "entered by hand", r["source_url"]) for r in manual_rows(pid)]


def series_contract(sid, label, divide=1):
    return [(d, a, round(v / divide, 4), label, url) for d, a, v, _, url in S.history(sid)]


def weekly_spread(spot, contract):
    """Each spot week over the latest contract print published on or before it (at most MAX_CONTRACT_AGE days
    old), in %. Weeks with no recent enough print are left out rather than compared with an old price."""
    out = []
    for d, _, v in spot:
        prior = [c for c in contract if c[0] <= d and (d - c[0]).days <= MAX_CONTRACT_AGE]
        if prior and prior[-1][2]:
            c = prior[-1]
            out.append([d.isoformat(), round((v / c[2] - 1) * 100, 2), c[0].isoformat(), c[2]])
    return out


def price_compare():
    """Spot and contract prices per chip (DRAM) and per 512Gb (NAND wafer), with the spread between them."""
    sp = _spot()
    tf = SRC["tf_dram_contract"]
    items = [
        dict(id="ddr4", name="DDR4 8Gb chip", unit="$ per chip", spot=sp["ddr4_8gb_spot"], manual="contract_ddr4_8gb",
             contract=series_contract("ddr4_8gb_contract", "TrendForce contract table: DDR4 8Gb 1Gx8"),
             basis="TrendForce DRAM contract table, DDR4 8Gb (1Gx8) average, from the live board and archived copies. "
                   "The free table runs a month or more behind the members' figures.",
             sources=[list(tf)]),
        dict(id="ddr5", name="DDR5 16Gb chip", unit="$ per chip", spot=sp["ddr5_16gb_spot"], manual="contract_ddr5_16gb",
             contract=series_contract("ddr5_8gb_sodimm", "DDR5 8GB SO-DIMM contract price \u00f7 4 chips", SO_DIMM_CHIPS),
             basis="The free board has no DDR5 chip contract price. Shown instead: the DDR5 8GB SO-DIMM contract price "
                   "divided by 4, the number of 16Gb chips on that module. It still includes the module's own cost, so it "
                   "reads a little high and the spread a little low.",
             sources=[list(tf)]),
        dict(id="nand", name="512Gb TLC NAND wafer", unit="$ per 512Gb", spot=sp["wafer_512_tlc"], manual="contract_nand_512gb_tlc",
             contract=[],
             basis="TrendForce lists the 512Gb TLC wafer contract price for paying members only, so there is no free "
                   "series. Figures from a public source can be added by hand in data/manual/contract_nand_512gb_tlc.csv.",
             sources=[["TrendForce NAND flash contract prices (members)", "https://www.trendforce.com/price/flash/flash_contract"]]),
    ]
    out = []
    for it in items:
        hand = manual_contract(it["manual"])
        merged = {c[0]: c for c in hand}
        merged.update({c[0]: c for c in it["contract"]})  # TrendForce's own print wins on the same date
        contract = [merged[d] for d in sorted(merged)]
        basis = it["basis"] + (f" Includes {len(hand)} figure(s) entered by hand in data/manual/{it['manual']}.csv."
                               if hand else "")
        sources = it["sources"] + [["Source of a hand-entered figure", c[4]] for c in hand if str(c[4]).startswith("https://")][-1:]
        out.append({
            "id": it["id"], "name": it["name"], "unit": it["unit"], "basis": basis, "sources": sources,
            "spot": [[d.isoformat(), v] for d, _, v in it["spot"][-160:]],
            "contract": [[c[0].isoformat(), c[2], c[3]] for c in contract if c[0] >= it["spot"][-160][0]] if len(it["spot"]) >= 160 else
                        [[c[0].isoformat(), c[2], c[3]] for c in contract],
            "spread": weekly_spread(it["spot"], contract)[-160:],
        })
    return {"max_contract_age_days": MAX_CONTRACT_AGE, "items": out}


# ---------------------------------------------------------------- monitoring triggers (the document's cadence)
def triggers(ind, changes, pcmp):
    """The document's weekly alerts, each with the readings behind it. mew.alerts opens a GitHub issue per fired one."""
    out = []
    sp = next((i for i in pcmp["items"] if i["id"] == "ddr4"), {}).get("spread", [])
    last3 = sp[-3:]
    widen = len(last3) == 3 and last3[2][1] > last3[1][1] > last3[0][1]
    out.append({"key": "spread_widening", "title": "DRAM spot premium over contract widened two weeks running",
                "fired": widen, "why": "A widening spot premium tends to pull contract prices up within 3-6 months.",
                "detail": "DDR4 8Gb spot over the latest DDR4 8Gb contract print, weekly.",
                "lines": [f"{d}: {v:+.1f}% (contract print {c})" for d, v, c, _ in last3],
                "source_url": SRC["tf_dram_contract"][1]})
    for iid, label in (("inv_ddr5", "DDR5"), ("inv_ddr4", "DDR4")):
        s = [x for x in ind[iid]["series"] if (today() - x[0]).days <= 35][-3:]   # recent weekly readings only
        opened = len(s) >= 2 and s[-1][2] >= 1.0 and s[-2][2] < 1.0
        widening = len(s) == 3 and s[2][2] >= 1.0 and s[2][2] > s[1][2] > s[0][2]
        out.append({"key": "inversion_" + label.lower(), "fired": opened or widening,
                    "title": f"{label} chips cost more than the module they go into" + (" (just opened)" if opened else " (widening)" if widening else ""),
                    "why": "Chips dearer than finished modules is the document's early sign of a tight market and higher contract prices to come.",
                    "detail": f"{label}: spot price of the chips in a module over the module's spot price; above 1.0 means inverted.",
                    "lines": [f"{d.isoformat()}: {v:.2f}x" for d, _, v in s] or ["No module price in the last five weeks."],
                    "source_url": SRC["tf_module_spot"][1]})
    m = S.monthly_avg(_spot()["wafer_512_tlc"])
    today_m = (today().year, today().month)
    full = [x for x in m if (x[0].year, x[0].month) != today_m][-3:]
    falling = len(full) == 3 and full[2][2] < full[1][2] < full[0][2]
    out.append({"key": "nand_spot_falling", "title": "NAND wafer spot fell two months running", "fired": falling,
                "why": "Two monthly falls in wafer spot have tended to lead NAND contract prices lower by 1-2 quarters.",
                "detail": "512Gb TLC wafer spot, monthly average.",
                "lines": [f"{d.strftime('%b %Y')}: ${v:.2f}" for d, _, v in full], "source_url": SRC["tf_wafer_spot"][1]})
    out.append({"key": "colour_change", "title": "A colour changed this week (confirmed by two runs)", "fired": bool(changes),
                "why": "The model's call moved; see the page for the readings behind it.", "detail": "Confirmed state changes.",
                "lines": [f"{c['product']} {c['horizon']}: {c['from']} to {c['to']}" for c in changes], "source_url": ""})
    return out


# ---------------------------------------------------------------- executive summary (fixed rules, no AI)
STATE_WORDS = {"Red": "rising cost pressure", "Green": "easing, flat to down", "Amber": "mixed signals", None: "no call"}


def qlabel(q):
    """'2027Q1' -> 'Q1 2027'."""
    return f"Q{q[-1]} {q[:4]}"


def qrange(qs):
    a, b = qs[0], qs[-1]
    return f"Q{a[-1]}–Q{b[-1]} {a[:4]}" if a[:4] == b[:4] else f"{qlabel(a)}–{qlabel(b)}"


def _evidence(ind, product, sign):
    """Up to two of the strongest Tier 1 readings that point the way of the call, in plain words."""
    words = {
        "inv_ddr5": lambda v: f"DDR5 chips cost {v:.2f}x the module they go into",
        "mom_ddr5": lambda v: f"DDR5 spot's last-quarter average is {v:+.0f}% on the quarter before",
        "spread_ddr4": lambda v: f"DDR4 spot sits {v:+.0f}% against the latest contract price",
        "inv_ddr4": lambda v: f"DDR4 chips cost {v:.2f}x the module they go into",
        "mom_ddr4": lambda v: f"DDR4 spot's last-quarter average is {v:+.0f}% on the quarter before",
        "mom_wafer": lambda v: f"NAND wafer spot's last-quarter average is {v:+.0f}% on the quarter before",
    }
    out = []
    for iid, f in words.items():  # in order of relevance to a PC maker: DDR5 before legacy DDR4
        r = ind.get(iid)
        if not r or product not in r["products"] or r["vote"] is None or r["latest"] is None or r["vote"] * sign <= 0 or r.get("stale"):
            continue
        out.append(f(r["latest"]))
    return out[:2]


def executive(result, ind, summ, pubs, pcl, trig, changes, run, same_method=True):
    """A short, rule-built summary for leaders: the calls on a quarter timeline and four plain lines."""
    now_q = quarter_of(run)
    lines = []
    for p in ("DRAM", "NAND"):
        n, f = result[p]["near"], result[p]["far"]
        rec = summ[p]["near"]["actual"]
        def tag(r):
            return "" if r["state"] in (None, "Amber") else " (validated)" if r["validated"] else " (not yet validated)"
        head = f"{p}: {STATE_WORDS[n['state']]} in {qrange(n['quarters'])}{tag(n)}"
        if f["state"] == n["state"] and n["state"] in ("Red", "Green"):
            head += f", continuing into {qrange(f['quarters'])}{tag(f)}"
        else:
            head += f"; {STATE_WORDS[f['state']]} in {qrange(f['quarters'])}{tag(f)}"
        sign = 1 if n["state"] == "Red" else -1 if n["state"] == "Green" else 0
        ev = _evidence(ind, p, sign) if sign else []
        pub = rd.next_forecast(pubs, p, run)
        detail = []
        if ev:
            detail.append("; ".join(ev) + ".")
        if pub:
            pct = lambda x: "0%" if round(x) == 0 else f"{x:+.0f}%"  # noqa: E731
            detail.append(f"TrendForce's published {qlabel(pub['quarter'])} forecast: {pct(pub['low'])} to {pct(pub['high'])}.")
        if rec["calls"]:
            s = rec["same_dates"]
            detail.append(f"In past cycles the rules' calls for the next two quarters were right {rec['hits']} of {rec['calls']} times"
                          + (f"; on the {s['calls']} that can be compared, {s['hits']} against {s['persistence_hits']} for the naive "
                             "'last quarter repeats' guess." if s["calls"] else "."))
        lines.append({"key": p, "head": head + ".", "detail": " ".join(detail)})
    mc = next((c for c in pcl.get("configs", []) if c.get("now")), None)
    if mc:
        nxt = (mc.get("plan") or [None])[0]
        t = (f"A {mc['name'].lower()} ({mc['spec']}) carries ${mc['now']['total']:,.0f} of memory and storage at public prices"
             + (f", {1 + mc['vs_12m'] / 100:.1f}x a year ago" if mc.get("vs_12m") is not None else ""))
        d = (f"Budget ${nxt['low']:,.0f} to ${nxt['high']:,.0f} for {qlabel(nxt['quarter'])} (middle ${nxt['mid']:,.0f}), from what "
             "contract prices did after past quarters with the same readings." if nxt and nxt.get("quarter") else "")
        lines.append({"key": "notebook", "head": t + ".", "detail": d})
    fired = [x["title"] for x in trig if x.get("fired")]
    wk = (("Alerts: " + "; ".join(fired) + ".") if fired else "No alert fired this week.") + " " + (
        "Colour changes: " + "; ".join(f"{c['product']} {c['horizon']} {c['from']} to {c['to']}" for c in changes) + "."
        if changes else "No colour changed since the last run." if same_method else
        "The rules were corrected since the last run, so its colours are not compared with this one.")
    lines.append({"key": "week", "head": "This week", "detail": wk})
    now_pubs = {p: [{"segment": f["segment"], "low": f["low"], "high": f["high"], "source": f["source"], "url": f["url"]}
                    for f in pubs if f["product"] == p and f["quarter"] == now_q and f["low"] is not None] for p in ("DRAM", "NAND")}
    return {"now_quarter": now_q, "now_label": qlabel(now_q), "now_published": now_pubs, "lines": lines,
            "timeline": [qlabel(add_quarters(now_q, k)) for k in range(0, 5)]}


# The replay scores the current rules and three alternatives on the same dates: the document's weights instead of
# equal group weights, each with and without the confirmation gate. The page shows all four.
REPLAY_CONFIGS = {
    "equal_gate": {"weighting": "equal", "gate": True},
    "document_gate": {"weighting": "document", "gate": True},
    "equal_nogate": {"weighting": "equal", "gate": False},
    "document_nogate": {"weighting": "document", "gate": False},
}
TARGETS = {"DRAM": "DRAM", "PC DRAM": "DRAM", "NAND": "NAND", "Client SSD": "NAND"}


def current_config():
    return f"{WEIGHTING}_{'gate' if USE_GATE else 'nogate'}"


def weights_test(ledgers):
    """Pooled hit rates on realized windows for each configuration (DRAM and NAND, both horizons)."""
    out = {}
    for name, led in ledgers.items():
        summ = rp.summarize(led)
        rows = {}
        hits = calls = 0
        same = {"calls": 0, "hits": 0, "persistence_hits": 0}   # only the calls persistence could make too
        for p in ("DRAM", "NAND"):
            for hz in ("near", "far"):
                a = summ[p][hz]["actual"]
                rows[f"{p} {hz}"] = {"hit_rate": a["hit_rate"], "calls": a["calls"], "hits": a["hits"],
                                     "persistence_hit_rate": a["persistence_hit_rate"], "coverage": a["coverage"]}
                hits += a["hits"]
                calls += a["calls"]
                for k in same:
                    same[k] += a["same_dates"][k]
        out[name] = {"rows": rows, "hits": hits, "calls": calls, "same_dates": same,
                     "hit_rate": round(hits / calls * 100) if calls else None, "in_use": name == current_config()}
    return out


def main():
    run = today()
    ind = build_indicators(run)
    result = {p: score(ind, p) for p in ("DRAM", "NAND")}
    prev = read_json(path("history", "last_result.json"), {})
    same_method = prev.pop("_method", None) == METHOD_VERSION  # a rule change is not a market change: no alert for it
    states = confirm_states(result, run.isoformat())
    hist = contract_history()
    hist["PC DRAM"] = pc.quarterly_outcome(pc.PC_DRAM_OUTCOME, "PC DRAM", until=run)
    hist["Client SSD"] = pc.quarterly_outcome(pc.SSD_OUTCOME, "Client SSD", min_prints=1, until=run)
    pubs = rd.published_forecasts()
    readings = rd.build(ind, result, pubs, run, fiscal_label)
    sp = _spot()
    ledgers = rp.run(hist, build_indicators, score, {"DRAM": sp["ddr4_8gb_spot"], "NAND": sp["wafer_512_tlc"]}, run,
                     targets=TARGETS, configs=REPLAY_CONFIGS)
    ledger = ledgers[current_config()]
    summ = rp.summarize(ledger)
    for p in result:
        for hz in ("near", "far"):
            r = result[p][hz]
            r["validated"], r["validation"] = summ[p][hz]["validated"], summ[p][hz]["why"]
    for p in result:
        for hz, (a, b) in rp.WINDOWS.items():
            result[p][hz]["quarters"] = [add_quarters(quarter_of(run), k) for k in range(a, b + 1)]
    outlook = {p: rp.outlook(hist, ledger, p, result[p]["near"]["state"], result[p]["far"]["state"], run) for p in result}
    for p in result:
        for hz, (_, b) in rp.WINDOWS.items():
            result[p][hz]["likely"] = rp.likely(outlook[p], b) if result[p][hz]["state"] and result[p]["near"]["state"] else {"n": 0}
    turns = {p: rp.turns(hist, ledger, p) for p in result}
    changes = []
    for p in result:
        for hz in ("near", "far"):
            old = (prev.get(p) or {}).get(hz, {}) if same_method else {}
            if old and old.get("state") != result[p][hz]["state"]:
                changes.append({"product": p, "horizon": hz, "from": old.get("state"), "to": result[p][hz]["state"]})
    fetch_log = read_json(path("fetch_log.json"), {})
    pcmp = price_compare()
    trig = triggers(ind, changes, pcmp)
    indicators = []
    for r in ind.values():
        if r["id"] in MICRON_IDS and r["as_of"]:
            r["as_of_label"] = fiscal_label(r["as_of"])
        s_ = r.pop("series")
        r["history"] = [[d.isoformat(), v] for d, _, v in s_[-160:]]
        indicators.append(r)
    latest = {
        "generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "run_date": run.isoformat(),
        "method": {"lookback_days": LOOKBACK_DAYS, "vote_threshold_z": THR, "red_above": RED, "green_below": GREEN,
                   "near_groups": NEAR, "far_groups": FAR, "gate_group": GATE, "flat_band_pct": rp.UP,
                   "group_names": GROUPS, "weighting": WEIGHTING, "gate": USE_GATE, "doc_weights": DOC_WEIGHTS},
        "products": result,
        "changes": changes,
        "readings": readings,
        "published_forecasts": pubs,
        "revenue_checks": {sid: taiwan_check(sid) for sid in ("2408", "8299", "2324")},
        "indicators": indicators,
        "signal_sections": signal_sections({r["id"]: r for r in indicators}, result, hist),
        "backtest": summ,
        "weights_test": weights_test(ledgers),
        "replay": {"turns": turns, "outlook": outlook, "ledger": ledger},
        "price_compare": pcmp,
        "pc": pc.layer(run, outlook),
        "triggers": trig,
        "executive": None,
        "contract_history": {p: [[q, v["qoq"], v["basis"], v["source_url"]] for q, v in sorted(h.items())] for p, h in hist.items()},
        "state_history": states,
        "fetch": {k: v for k, v in fetch_log.items() if isinstance(v, dict)},
    }
    latest["executive"] = executive(result, {r["id"]: r for r in indicators}, summ, pubs, latest["pc"], trig, changes, run, same_method)
    write_json(path("history", "last_result.json"), {**result, "_method": METHOD_VERSION})
    write_json(f"{SITE_DATA}/latest.json", latest)
    flat = [{**{k: v for k, v in r.items() if k != "inputs"}, **{"inputs_" + k: v for k, v in r["inputs"].items()}} for r in ledger]
    write_csv(path("history", "ledger.csv"), flat, list(flat[0]) if flat else ["product"])
    for p in result:
        for hz in ("near", "far"):
            r = result[p][hz]
            print(f"{p} {hz:4} composite {r['composite']} state {r['state']} agreement {r['confidence']} validated {r['validated']}"
                  f" | likely n={r['likely'].get('n')} median={r['likely'].get('median')}")
        print("   groups:", {g: (v["vote"], v["tally"]) for g, v in result[p]["groups"].items()})
        print("   conflicts:", readings[p]["conflicts"])
    for p in summ:
        print(p, {hz: (v["actual"]["hit_rate"], v["actual"]["persistence_hit_rate"], v["actual"]["calls"], v["validated"]) for hz, v in summ[p].items()})
    for name, w in latest["weights_test"].items():
        print("config", name, w["hit_rate"], f"{w['hits']}/{w['calls']}", "on the same dates as persistence", w["same_dates"], "in use" if w["in_use"] else "")
    print("triggers fired:", [t["key"] for t in trig if t["fired"]])
    return 0


if __name__ == "__main__":
    sys.exit(main())
