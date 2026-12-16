"""Score, forecast and backtest. Plain Python, no AI, no judgement inputs.

Method (from the early-warning design note, simplified to signals with free data):
1. Every indicator is compared with its own trailing 8 observations: z = (latest - mean) / standard deviation.
   z >= +0.5 is an up vote, z <= -0.5 a down vote, anything between is neutral. The vote is then multiplied by
   the indicator's direction (+1 if a rise points to higher memory prices, -1 if it points to lower prices).
   A reading older than about two of its own periods (21 days weekly, 75 monthly, 200 quarterly) does not vote.
2. Correlated indicators sit in one group and the group votes by majority: up if more members vote up than down,
   down if more vote down, neutral otherwise. One outlier cannot override the rest, and one underlying move is not
   counted three times across groups. Share prices, chip-equipment revenue and energy are shown for context only.
3. Near term (next 1-2 quarters) = average of the market-tightness and corroboration groups.
   Further out (quarters 3-4) = average of the market-tightness, demand and capacity groups.
4. Composite above +0.4 is Red (upward cost pressure), -0.1 to +0.4 Amber (mixed signals), below -0.1 Green
   (easing: flat to down).
   With fewer than two groups holding current data there is no call. A move between colours shows on the
   page only after two weekly runs in a row agree.
5. The same calculation is replayed at every past quarter end with only the data published by then (mew/replay.py),
   and compared with what contract prices did next, against two simple baselines on the same dates.
"""
import datetime as dt
import json
import math
import statistics as st
import sys

import functools

from . import catalog as cat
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
    "tf_dram_spot": ("TrendForce DRAM spot price board", "https://www.trendforce.com/price/dram/dram_spot"),
    "tf_dram_contract": ("TrendForce DRAM contract price board", "https://www.trendforce.com/price/dram/dram_contract"),
    "tf_wafer_spot": ("TrendForce NAND wafer spot price board", "https://www.trendforce.com/price/flash/wafer_spot"),
    "nwfella": ("TrendForce weekly spot updates, as compiled by nwfella/memory-price-index (MIT)", "https://github.com/nwfella/memory-price-index"),
    "sec_mu": ("Micron 10-Q and 10-K filings (SEC XBRL)", "https://data.sec.gov/api/xbrl/companyfacts/CIK0000723125.json"),
    "sec_hyper": ("Microsoft, Alphabet, Amazon, Meta and Oracle filings (SEC XBRL)", "https://www.sec.gov/edgar/search/"),
    "sec_equip": ("Applied Materials, Lam Research and KLA filings (SEC XBRL)", "https://www.sec.gov/edgar/search/"),
    "finmind_2408": ("Nanya Technology monthly revenue (TWSE, via FinMind open data)", "https://finmindtrade.com/"),
    "finmind_8299": ("Phison Electronics monthly revenue (TPEx, via FinMind open data)", "https://finmindtrade.com/"),
    "yahoo_mu": ("Micron share price (weekly close)", "https://finance.yahoo.com/quote/MU"),
    "yahoo_skh": ("SK hynix share price (weekly close)", "https://finance.yahoo.com/quote/000660.KS"),
    "yahoo_brent": ("Brent crude futures, weekly close (EIA publishes the spot series)", "https://finance.yahoo.com/quote/BZ%3DF"),
}

GROUPS = {
    "tightness": "Market tightness",
    "demand": "Demand",
    "capacity": "Capacity",
    "corroboration": "Confirmation",
}
NEAR = ["tightness", "corroboration"]
FAR = ["tightness", "demand", "capacity"]


def spot_series():
    """Weekly spot series: DDR4 8Gb and DDR5 16Gb in $ per chip, 512Gb TLC wafer in $ per 512Gb."""
    ddr4 = weekly(merge(seed_spot("spot_ddr4_8gb"), board_series("dram_spot", lambda i: i.startswith("DDR4 8Gb (1Gx8) 3200"))))
    ddr5 = weekly(board_series("dram_spot", lambda i: i.startswith("DDR5 16Gb (2Gx8) 4800/5600") or i.startswith("DDR5 16G (2Gx8) 4800/5600")))
    wafer = weekly(merge(seed_spot("spot_nand_wafer_512gb_tlc"), board_series("wafer_spot", lambda i: i.strip() == "512Gb TLC")))
    return ddr4, ddr5, wafer


def DDR4_CONTRACT(item):
    """DDR4 8Gb chip on the contract table ('DDR4 8Gb 1Gx8'), not the spot item 'DDR4 8Gb (1Gx8) 3200'."""
    return item.replace(" ", "").startswith("DDR48Gb1Gx8")


def build_indicators(as_of):
    """Every indicator as a point-in-time series cut at as_of. Returns {id: dict}."""
    def cut(s):
        return [(d, a, v) for d, a, v in s if d and d <= as_of and (a is None or a <= as_of)]

    ddr4, ddr5, wafer = spot_series()
    c_ddr4 = board_series("dram_contract", DDR4_CONTRACT)
    gm, dio, mu_capex = micron(as_of)
    hyper = group_ttm_yoy(["MSFT", "GOOGL", "AMZN", "META", "ORCL"], CAPEX, as_of)
    equip = group_ttm_yoy(["AMAT", "LRCX", "KLAC"], REV, as_of)
    defs = [
        # id, name, products, group, direction, unit, series, source, frequency
        ("spot_ddr5", "DDR5 16Gb spot price", ["DRAM"], "tightness", 1, "$ per chip", ddr5, "tf_dram_spot", "weekly"),
        ("spot_ddr4", "DDR4 8Gb spot price", ["DRAM"], "tightness", 1, "$ per chip", ddr4, "tf_dram_spot", "weekly"),
        ("spread_ddr4", "DDR4 8Gb spot premium over the month's contract price", ["DRAM"], "tightness", 1, "%", spread_series(ddr4, c_ddr4), "tf_dram_contract", "monthly"),
        ("spot_wafer", "512Gb TLC NAND wafer spot price", ["NAND"], "tightness", 1, "$ per 512Gb", wafer, "tf_wafer_spot", "weekly"),
        ("mu_dio", "Micron inventory days", ["DRAM", "NAND"], "tightness", -1, "days", dio, "sec_mu", "quarterly"),
        ("hyper_capex", "Hyperscaler capex growth", ["DRAM", "NAND"], "demand", 1, "% YoY", hyper, "sec_hyper", "quarterly"),
        ("mu_capex", "Micron capex growth", ["DRAM", "NAND"], "capacity", -1, "% YoY", mu_capex, "sec_mu", "quarterly"),
        ("equip_rev", "Chip-equipment makers' revenue growth", ["DRAM", "NAND"], "context", -1, "% YoY", equip, "sec_equip", "quarterly"),
        ("nanya_rev", "Nanya monthly revenue", ["DRAM"], "corroboration", 1, "NT$bn", taiwan_rev3("2408"), "finmind_2408", "monthly"),
        ("phison_rev", "Phison monthly revenue", ["NAND"], "corroboration", 1, "NT$bn", taiwan_rev3("8299"), "finmind_8299", "monthly"),
        ("mu_gm", "Micron gross margin", ["DRAM", "NAND"], "corroboration", 1, "%", gm, "sec_mu", "quarterly"),
        # context only: shown on the page, not in any scored group, until they show added predictive value
        ("eq_mu", "Micron share price", ["DRAM", "NAND"], "context", 1, "$", equity("MU"), "yahoo_mu", "weekly"),
        ("eq_skh", "SK hynix share price", ["DRAM"], "context", 1, "KRW", equity("000660.KS"), "yahoo_skh", "weekly"),
        ("energy", "Brent crude price (energy cost proxy)", ["DRAM", "NAND"], "context", 1, "$ per barrel", equity("BZ=F"), "yahoo_brent", "weekly"),
    ]
    out = {}
    for iid, name, prods, grp, direction, unit, series, src, freq in defs:
        s = cut(series)
        rec = {"id": iid, "name": name, "products": prods, "group": grp, "direction": direction, "unit": unit,
               "frequency": freq, "source": SRC[src][0], "source_url": SRC[src][1], "n": len(s),
               "latest": None, "as_of": None, "mean8": None, "z": None, "vote": None, "series": s}
        if s:
            rec["latest"], rec["as_of"] = s[-1][2], s[-1][0].isoformat()
            rec["available"] = s[-1][1].isoformat() if s[-1][1] else rec["as_of"]
        if len(s) >= K + 1:
            hist = [v for _, _, v in s[-(K + 1):-1]]
            mu, sd = st.mean(hist), st.pstdev(hist)
            z = (s[-1][2] - mu) / sd if sd > 0 else 0.0
            # a stale reading (older than about two of its own periods) does not vote
            limit = {"weekly": 21, "monthly": 75, "quarterly": 200}[freq]
            stale = (as_of - s[-1][0]).days > limit
            rec.update(mean8=round(mu, 3), z=round(z, 2), stale=stale)
            raw = 1 if z >= THR else -1 if z <= -THR else 0
            rec["vote"] = None if stale else raw * direction
        out[iid] = rec
    return out


MIN_GROUPS = 2


def state_of(c):
    if c is None:
        return None
    return "Red" if c > RED else "Green" if c < GREEN else "Amber"


def score(ind, product):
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
        driver = max(side, key=lambda r: abs(r["z"]))["id"] if side else None
        groups[g] = {"vote": vote, "driver": driver, "members": [r["id"] for r in members], "tally": tally}
    res = {"groups": groups}
    for name, gl, label in (("near", NEAR, "next 1-2 quarters"), ("far", FAR, "quarters 3-4")):
        votes = [groups[g]["vote"] for g in gl if groups[g]["vote"] is not None]
        # no call unless at least two of the horizon's groups have current data
        comp = round(sum(votes) / len(votes), 2) if len(votes) >= MIN_GROUPS else None
        member_votes = [ind[m]["vote"] for g in gl for m in groups[g]["members"] if ind[m]["vote"]]
        if comp is None or comp == 0 or not member_votes:
            conf = "Low"
            agree = None
        else:
            agree = sum(1 for v in member_votes if (v > 0) == (comp > 0)) / len(member_votes)
            # signal agreement, not forecast confidence: how many of the signals point the same way
            conf = "High" if agree >= 0.75 and len(member_votes) >= 4 else "Medium" if agree >= 0.5 else "Low"
        res[name] = {"horizon": label, "composite": comp, "state": state_of(comp), "confidence": conf,
                     "agreement": None if agree is None else round(agree * 100), "groups_used": gl}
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
METHOD_VERSION = "2026-12-16 majority-vote"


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
def _impact(rec, scored):
    feeds = " and ".join(rec["products"])
    if rec["latest"] is None:
        return {"code": "none", "label": "No data this week"}
    if rec["z"] is None:
        return {"code": "wait", "label": f"Building history ({rec['n']} of {K + 1} readings)"}
    if rec.get("stale"):
        return {"code": "wait", "label": "Too old to count"}
    raw = 1 if rec["z"] >= THR else -1 if rec["z"] <= -THR else 0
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
    if rec["z"] is None:
        return head + f". Counts once it has {K + 1} readings."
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
                        "vs last 8 readings (z)": rec["z"], "Readings so far": rec["n"]},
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
        if mr:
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
    for prod in ("DRAM", "NAND"):
        qs = sorted(hist[prod])
        last, before = qs[-1], qs[-2]
        def show(q):
            r = hist[prod][q]
            rng = f", range {r['low']:+.0f}% to {r['high']:+.0f}%" if r.get("low") is not None and r.get("high") is not None else ""
            return f"{r['qoq']:+.1f}% QoQ ({r['basis']}{rng})"
        def qdate(q):
            return quarter_end(q)
        r = hist[prod][last]
        rows["outcome_" + prod] = {
            "id": "outcome_" + prod,
            "name": f"{prod} contract price: " + ("published forecast" if r["basis"] == "forecast" else "published figure"),
            "framework": "Contract price print", "component": prod,
            "kind": "outcome", "latest": _reading(r["qoq"], show(last), qdate(last), "quarterly"),
            "previous": _reading(hist[prod][before]["qoq"], show(before), qdate(before), "quarterly"),
            "impact": {"code": "outcome", "label": "Outcome"},
            "meaning": (f"TrendForce's published {'forecast' if r['basis'] == 'forecast' else 'figure'} for "
                        f"{cat.fmt_date(qdate(last), 'quarterly')}" + (" (not yet realized)" if r['basis'] == 'forecast' else "")
                        + ". This is what the signals try to anticipate, not an input."),
            "strongest_for": [],
            "details": {"Type": "Coincident", "Lead": "0", "Rule": "Confirms what happened.", "Frequency": "quarterly",
                        "Reliability": "High", "False-signal risk": "Not a forecast input",
                        "Data": "published quarterly figures, added by hand to data/seed/contract_quarterly.csv"},
            "sources": [["TrendForce, as published", r["source_url"]]],
        }
    names = {i: r["name"] for i, r in ind.items()}
    out = []
    for sec in cat.SECTIONS:
        g = sec["key"]
        votes = None
        if g in GROUPS:
            votes = {p: {"vote": result[p]["groups"][g]["vote"], "driver": names.get(result[p]["groups"][g]["driver"])} for p in result}
        out.append(dict(sec, group_votes=votes, rows=[rows[i] for i in cat.ORDER[g]]))
    return out


# ---------------------------------------------------------------- spot against contract, in the same units
MAX_CONTRACT_AGE = 62   # days: a spot week is compared only with a contract print at most this old
SO_DIMM_CHIPS = 4       # a DDR5 8GB SO-DIMM carries four 16Gb chips (8GB = 64Gb = 4 x 16Gb)


def manual_contract(pid):
    """Hand-entered contract prints from data/manual/<pid>.csv, same columns as other hand-entered readings."""
    return [(r["date"], r["date"], r["value"], r["note"] or "entered by hand", r["source_url"]) for r in manual_rows(pid)]


def board_contract(match, label, divide=1):
    url = SRC["tf_dram_contract"][1]
    return [(d, a, round(v / divide, 4), label, url) for d, a, v in board_series("dram_contract", match)]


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
    """Spot and contract prices per chip (DRAM) and per 512Gb (NAND wafer), with the spread between them.
    Shown on the page for context; the scored signals are unchanged."""
    ddr4, ddr5, wafer = spot_series()
    tf = SRC["tf_dram_contract"]
    items = [
        dict(id="ddr4", name="DDR4 8Gb chip", unit="$ per chip", spot=ddr4, manual="contract_ddr4_8gb",
             contract=board_contract(DDR4_CONTRACT, "TrendForce contract board: DDR4 8Gb 1Gx8"),
             basis="TrendForce DRAM contract board, DDR4 8Gb (1Gx8) average. Published twice a month; the free board "
                   "can lag the members' figures by a few weeks.",
             sources=[list(tf)]),
        dict(id="ddr5", name="DDR5 16Gb chip", unit="$ per chip", spot=ddr5, manual="contract_ddr5_16gb",
             contract=board_contract(lambda i: i.replace(" ", "").upper() == "DDR58GBSO-DIMM",
                                     "DDR5 8GB SO-DIMM contract price \u00f7 4 chips", SO_DIMM_CHIPS),
             basis="The free board has no DDR5 chip contract price. Shown instead: the DDR5 8GB SO-DIMM contract price "
                   "divided by 4, the number of 16Gb chips on that module. It still includes the module's own cost, so it "
                   "reads a little high and the spread a little low.",
             sources=[list(tf)]),
        dict(id="nand", name="512Gb TLC NAND wafer", unit="$ per 512Gb", spot=wafer, manual="contract_nand_512gb_tlc",
             contract=[],
             basis="TrendForce lists the 512Gb TLC wafer contract price for paying members only, so there is no free "
                   "series. Figures from a public source can be added by hand in data/manual/contract_nand_512gb_tlc.csv.",
             sources=[["TrendForce NAND flash contract prices (members)", "https://www.trendforce.com/price/flash/flash_contract"]]),
    ]
    out = []
    for it in items:
        hand = manual_contract(it["manual"])
        merged = {c[0]: c for c in hand}
        merged.update({c[0]: c for c in it["contract"]})  # the board wins on the same date
        contract = [merged[d] for d in sorted(merged)]
        basis = it["basis"] + (f" Includes {len(hand)} figure(s) entered by hand in data/manual/{it['manual']}.csv."
                               if hand else "")
        sources = it["sources"] + [["Source of a hand-entered figure", c[4]] for c in hand if str(c[4]).startswith("https://")][-1:]
        out.append({
            "id": it["id"], "name": it["name"], "unit": it["unit"], "basis": basis, "sources": sources,
            "spot": [[d.isoformat(), v] for d, _, v in it["spot"][-160:]],
            "contract": [[c[0].isoformat(), c[2], c[3]] for c in contract],
            "spread": weekly_spread(it["spot"], contract)[-160:],
        })
    return {"max_contract_age_days": MAX_CONTRACT_AGE, "items": out}


def main():
    run = today()
    ind = build_indicators(run)
    result = {p: score(ind, p) for p in ("DRAM", "NAND")}
    prev = read_json(path("history", "last_result.json"), {})
    states = confirm_states(result, run.isoformat())
    hist = contract_history()
    pubs = rd.published_forecasts()
    readings = rd.build(ind, result, pubs, run, fiscal_label)
    ledger = rp.run(hist, build_indicators, score, spot_series, run)
    summ = rp.summarize(ledger)
    for p in result:
        for hz in ("near", "far"):
            r = result[p][hz]
            r["likely"] = rp.likely(ledger, p, hz, r["state"]) if r["state"] else {"n": 0}
            r["validated"], r["validation"] = summ[p][hz]["validated"], summ[p][hz]["why"]
    outlook = {p: rp.outlook(hist, ledger, p, result[p]["near"]["state"], result[p]["far"]["state"], run) for p in result}
    turns = {p: rp.turns(hist, ledger, p) for p in result}
    changes = []
    for p in result:
        for hz in ("near", "far"):
            old = (prev.get(p) or {}).get(hz, {})
            if old and old.get("state") != result[p][hz]["state"]:
                changes.append({"product": p, "horizon": hz, "from": old.get("state"), "to": result[p][hz]["state"]})
    fetch_log = read_json(path("fetch_log.json"), {})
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
        "method": {"trailing_observations": K, "vote_threshold_z": THR, "red_above": RED, "green_below": GREEN,
                   "near_groups": NEAR, "far_groups": FAR, "flat_band_pct": rp.UP, "group_names": GROUPS},
        "products": result,
        "changes": changes,
        "readings": readings,
        "published_forecasts": pubs,
        "revenue_checks": {sid: taiwan_check(sid) for sid in ("2408", "8299")},
        "indicators": indicators,
        "signal_sections": signal_sections({r["id"]: r for r in indicators}, result, hist),
        "backtest": summ,
        "replay": {"turns": turns, "outlook": outlook, "ledger": ledger},
        "price_compare": price_compare(),
        "contract_history": {p: [[q, v["qoq"], v["basis"], v["source_url"]] for q, v in sorted(h.items())] for p, h in hist.items()},
        "state_history": states,
        "fetch": {k: v for k, v in fetch_log.items() if isinstance(v, dict)},
    }
    write_json(path("history", "last_result.json"), result)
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
