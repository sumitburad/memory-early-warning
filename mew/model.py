"""Score, forecast and backtest. Plain Python, no AI, no judgement inputs.

Method (from the early-warning design note, simplified to signals with free data):
1. Every indicator is compared with its own trailing 8 observations: z = (latest - mean) / standard deviation.
   z >= +0.5 is an up vote, z <= -0.5 a down vote, anything between is neutral. The vote is then multiplied by
   the indicator's direction (+1 if a rise points to higher memory prices, -1 if it points to lower prices).
   A reading older than about two of its own periods (21 days weekly, 75 monthly, 200 quarterly) does not vote.
2. Correlated indicators sit in one group and the group takes the vote of its strongest member (largest |z|),
   so one underlying move is not counted three times.
3. Near term (next 1-2 quarters) = average of the market-tightness and corroboration groups.
   Further out (quarters 3-4) = average of the market-tightness, demand and capacity groups.
4. Composite above +0.4 is Red (strong upward cost pressure), -0.1 to +0.4 Amber, below -0.1 Green.
   With fewer than two groups holding current data there is no call. A move between colours shows on the
   page only after two weekly runs in a row agree.
5. The same calculation is replayed at every past quarter end with only the data published by then, and compared
   with what contract prices did next. The likely range shown for today is what followed past quarters in the
   same state.
"""
import datetime as dt
import json
import math
import statistics as st
import sys

import functools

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
MIN_MOVE = 3.0   # realized moves smaller than this (in %) count as flat in the backtest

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


def spread_series(spot, contract):
    out = []
    for d, a, v in spot:
        c = [cv for cd, ca, cv in contract if cd <= d]
        if c and c[-1]:
            out.append((d, a, round((v / c[-1] - 1) * 100, 2)))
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
def taiwan_3m_yoy(sid):
    rows = read_csv(path("taiwan", sid + ".csv"))
    m = {(int(r["year"]), int(r["month"])): float(r["revenue"]) for r in rows}
    out = []
    for (y, mo) in sorted(m):
        def back(k):
            t = y * 12 + mo - 1 - k
            return m.get((t // 12, t % 12 + 1))
        cur = [back(i) for i in range(3)]
        old = [back(12 + i) for i in range(3)]
        if all(cur) and all(old):
            end = D(y + (mo == 12), mo % 12 + 1, 1) - dt.timedelta(days=1)
            out.append((end, end + dt.timedelta(days=10), round((sum(cur) / sum(old) - 1) * 100, 2)))
    return out


def equity(sym):
    rows = read_csv(path("equities", sym.replace("^", "") + ".csv"))
    return [(pdate(r["date"]), pdate(r["date"]), float(r["close"])) for r in rows if pdate(r["date"])]


# ---------------------------------------------------------------- indicator catalogue
SRC = {
    "tf_dram_spot": ("TrendForce DRAM spot price board", "https://www.trendforce.com/price/dram/dram_spot"),
    "tf_dram_contract": ("TrendForce DRAM contract price board", "https://www.trendforce.com/price/dram/dram_contract"),
    "tf_wafer_spot": ("TrendForce NAND wafer spot price board", "https://www.trendforce.com/price/flash/wafer_spot"),
    "tf_flash_contract": ("TrendForce NAND Flash contract price board", "https://www.trendforce.com/price/flash/flash_contract"),
    "nwfella": ("TrendForce weekly spot updates, as compiled by nwfella/memory-price-index (MIT)", "https://github.com/nwfella/memory-price-index"),
    "sec_mu": ("Micron 10-Q and 10-K filings (SEC XBRL)", "https://data.sec.gov/api/xbrl/companyfacts/CIK0000723125.json"),
    "sec_hyper": ("Microsoft, Alphabet, Amazon, Meta and Oracle filings (SEC XBRL)", "https://www.sec.gov/edgar/search/"),
    "sec_equip": ("Applied Materials, Lam Research and KLA filings (SEC XBRL)", "https://www.sec.gov/edgar/search/"),
    "finmind_2408": ("Nanya Technology monthly revenue (TWSE, via FinMind open data)", "https://finmindtrade.com/"),
    "finmind_8299": ("Phison Electronics monthly revenue (TPEx, via FinMind open data)", "https://finmindtrade.com/"),
    "yahoo_mu": ("Micron share price (weekly close)", "https://finance.yahoo.com/quote/MU"),
    "yahoo_skh": ("SK hynix share price (weekly close)", "https://finance.yahoo.com/quote/000660.KS"),
}

GROUPS = {
    "tightness": "Market tightness",
    "demand": "Demand pull",
    "capacity": "Capacity cycle",
    "corroboration": "Corroboration",
}
NEAR = ["tightness", "corroboration"]
FAR = ["tightness", "demand", "capacity"]


def build_indicators(as_of):
    """Every indicator as a point-in-time series cut at as_of. Returns {id: dict}."""
    def cut(s):
        return [(d, a, v) for d, a, v in s if d and d <= as_of and (a is None or a <= as_of)]

    ddr4 = weekly(merge(seed_spot("spot_ddr4_8gb"), board_series("dram_spot", lambda i: i.startswith("DDR4 8Gb (1Gx8) 3200"))))
    ddr5 = weekly(board_series("dram_spot", lambda i: i.startswith("DDR5 16Gb (2Gx8) 4800/5600") or i.startswith("DDR5 16G (2Gx8) 4800/5600")))
    wafer = weekly(merge(seed_spot("spot_nand_wafer_512gb_tlc"), board_series("wafer_spot", lambda i: i.strip() == "512Gb TLC")))
    c_ddr4 = board_series("dram_contract", lambda i: i.replace(" ", "").startswith("DDR48Gb1Gx8"))
    c_nand = board_series("flash_contract", lambda i: "512Gb" in i and "TLC" in i)
    gm, dio, mu_capex = micron(as_of)
    hyper = group_ttm_yoy(["MSFT", "GOOGL", "AMZN", "META", "ORCL"], CAPEX, as_of)
    equip = group_ttm_yoy(["AMAT", "LRCX", "KLAC"], REV, as_of)
    defs = [
        # id, name, products, group, direction, unit, series, source, frequency
        ("spot_ddr5", "DDR5 16Gb spot price", ["DRAM"], "tightness", 1, "$ per chip", ddr5, "tf_dram_spot", "weekly"),
        ("spot_ddr4", "DDR4 8Gb spot price", ["DRAM"], "tightness", 1, "$ per chip", ddr4, "tf_dram_spot", "weekly"),
        ("spread_ddr4", "DDR4 8Gb spot premium over contract", ["DRAM"], "tightness", 1, "%", spread_series(ddr4, c_ddr4), "tf_dram_contract", "weekly"),
        ("spot_wafer", "512Gb TLC NAND wafer spot price", ["NAND"], "tightness", 1, "$ per 512Gb", wafer, "tf_wafer_spot", "weekly"),
        ("spread_nand", "512Gb TLC wafer spot premium over contract", ["NAND"], "tightness", 1, "%", spread_series(wafer, c_nand), "tf_flash_contract", "weekly"),
        ("mu_dio", "Micron inventory days", ["DRAM", "NAND"], "tightness", -1, "days", dio, "sec_mu", "quarterly"),
        ("hyper_capex", "Hyperscaler capex growth (trailing four quarters)", ["DRAM", "NAND"], "demand", 1, "% YoY", hyper, "sec_hyper", "quarterly"),
        ("mu_capex", "Micron capex growth (trailing four quarters)", ["DRAM", "NAND"], "capacity", -1, "% YoY", mu_capex, "sec_mu", "quarterly"),
        ("equip_rev", "Chip-equipment makers' revenue growth (trailing four quarters)", ["DRAM", "NAND"], "capacity", -1, "% YoY", equip, "sec_equip", "quarterly"),
        ("nanya_rev", "Nanya Technology revenue, three months, year on year", ["DRAM"], "corroboration", 1, "% YoY", taiwan_3m_yoy("2408"), "finmind_2408", "monthly"),
        ("phison_rev", "Phison revenue, three months, year on year", ["NAND"], "corroboration", 1, "% YoY", taiwan_3m_yoy("8299"), "finmind_8299", "monthly"),
        ("mu_gm", "Micron gross margin", ["DRAM", "NAND"], "corroboration", 1, "%", gm, "sec_mu", "quarterly"),
        ("eq_mu", "Micron share price", ["DRAM", "NAND"], "corroboration", 1, "$", equity("MU"), "yahoo_mu", "weekly"),
        ("eq_skh", "SK hynix share price", ["DRAM"], "corroboration", 1, "KRW", equity("000660.KS"), "yahoo_skh", "weekly"),
    ]
    out = {}
    for iid, name, prods, grp, direction, unit, series, src, freq in defs:
        s = cut(series)
        rec = {"id": iid, "name": name, "products": prods, "group": grp, "direction": direction, "unit": unit,
               "frequency": freq, "source": SRC[src][0], "source_url": SRC[src][1], "n": len(s),
               "latest": None, "as_of": None, "mean8": None, "z": None, "vote": None, "series": s}
        if s:
            rec["latest"], rec["as_of"] = s[-1][2], s[-1][0].isoformat()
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
        if not members:
            groups[g] = {"vote": None, "driver": None, "members": []}
            continue
        top = max(members, key=lambda r: (abs(r["z"]) if not r.get("stale") else -1))
        groups[g] = {"vote": top["vote"], "driver": top["id"], "members": [r["id"] for r in members]}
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
            conf = "High" if agree >= 0.75 and len(member_votes) >= 4 else "Medium" if agree >= 0.5 else "Low"
        res[name] = {"horizon": label, "composite": comp, "state": state_of(comp), "confidence": conf,
                     "agreement": None if agree is None else round(agree * 100), "groups_used": gl}
    return res


# ---------------------------------------------------------------- contract price history (the outcome)
def contract_history():
    rows = read_csv(path("seed", "contract_quarterly.csv"))
    out = {"DRAM": {}, "NAND": {}}
    for r in rows:
        out[r["product"]][r["quarter"]] = {"qoq": float(r["qoq_pct"]), "basis": r["basis"], "source_url": r["source_url"].split(" ")[0]}
    # Quarters after the seed come from the contract boards: quarterly average of the monthly prints, QoQ.
    for product, board, match in (("DRAM", "dram_contract", lambda i: i.replace(" ", "").startswith("DDR48Gb1Gx8")),
                                  ("NAND", "flash_contract", lambda i: "512Gb" in i and "TLC" in i)):
        months = {}
        for d, _, v in board_series(board, match):
            months[(d.year, d.month)] = v
        qavg = {}
        for (y, m), v in months.items():
            qavg.setdefault(f"{y}Q{(m - 1) // 3 + 1}", []).append(v)
        qavg = {q: sum(v) / len(v) for q, v in qavg.items() if len(v) == 3}
        for q in sorted(qavg):
            p = add_quarters(q, -1)
            if p in qavg and q not in out[product]:
                out[product][q] = {"qoq": round((qavg[q] / qavg[p] - 1) * 100, 1), "basis": "board average",
                                   "source_url": BOARD_URL[board]}
    return out


BOARD_URL = {"dram_contract": "https://www.trendforce.com/price/dram/dram_contract",
             "flash_contract": "https://www.trendforce.com/price/flash/flash_contract"}


def realized(hist, q, a, b):
    """Cumulative contract price change over quarters q+a .. q+b, in %."""
    f = 1.0
    for k in range(a, b + 1):
        x = hist.get(add_quarters(q, k))
        if x is None:
            return None
        f *= 1 + x["qoq"] / 100
    return round((f - 1) * 100, 1)


def pct(vals, p):
    s = sorted(vals)
    k = (len(s) - 1) * p
    lo, hi = math.floor(k), math.ceil(k)
    return round(s[lo] + (s[hi] - s[lo]) * (k - lo), 1)


def backtest(hist):
    first = D(2015, 12, 31)
    last_q = max(max(h) for h in hist.values() if h)
    rows = []
    q = quarter_of(first)
    while q <= last_q:
        T = quarter_end(q)
        if T > today():
            break
        ind = build_indicators(T)
        for product in ("DRAM", "NAND"):
            s = score(ind, product)
            h = hist[product]
            rows.append({"quarter": q, "product": product,
                         "near": s["near"]["composite"], "near_state": s["near"]["state"],
                         "far": s["far"]["composite"], "far_state": s["far"]["state"],
                         "last_qoq": h.get(q, {}).get("qoq"),
                         "realized_near": realized(h, q, 1, 2), "realized_far": realized(h, q, 3, 4)})
        q = add_quarters(q, 1)
    summary = {}
    for product in ("DRAM", "NAND"):
        pr = [r for r in rows if r["product"] == product]
        summary[product] = {}
        for hz in ("near", "far"):
            scored = [r for r in pr if r["realized_" + hz] is not None and r[hz] is not None]
            moved = [r for r in scored if abs(r["realized_" + hz]) >= MIN_MOVE]
            calls = [r for r in moved if r[hz] != 0]
            hit = sum(1 for r in calls if (r[hz] > 0) == (r["realized_" + hz] > 0))
            pers = [r for r in calls if r["last_qoq"] is not None]
            phit = sum(1 for r in pers if abs(r["last_qoq"]) >= 2 and (r["last_qoq"] > 0) == (r["realized_" + hz] > 0))
            by_state = {}
            for stt in ("Red", "Amber", "Green"):
                v = [r["realized_" + hz] for r in scored if r[hz + "_state"] == stt]
                by_state[stt] = ({"n": len(v), "median": pct(v, 0.5), "p25": pct(v, 0.25), "p75": pct(v, 0.75),
                                  "min": min(v), "max": max(v)} if v else {"n": 0})
            summary[product][hz] = {"quarters_scored": len(scored), "quarters_with_moves": len(moved),
                                    "calls": len(calls), "hits": hit,
                                    "hit_rate": round(hit / len(calls) * 100) if calls else None,
                                    "persistence_hit_rate": round(phit / len(pers) * 100) if pers else None,
                                    "by_state": by_state}
    return rows, summary


# ---------------------------------------------------------------- run
STATE_FIELDS = ["run_date", "product", "horizon", "composite", "raw_state", "state"]


def confirm_states(result, run_date):
    """A state shown on the page changes only when two weekly runs in a row agree."""
    p = path("history", "states.csv")
    rows = [r for r in _read_csv(p) if r["run_date"] != run_date]
    for product, res in result.items():
        for hz in ("near", "far"):
            mine = [r for r in rows if r["product"] == product and r["horizon"] == hz]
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
                         "raw_state": raw, "state": shown})
    write_csv(p, rows, STATE_FIELDS)
    return rows


def main():
    run = today()
    ind = build_indicators(run)
    result = {p: score(ind, p) for p in ("DRAM", "NAND")}
    prev = read_json(path("history", "last_result.json"), {})
    states = confirm_states(result, run.isoformat())
    hist = contract_history()
    bt_rows, bt = backtest(hist)
    for p in result:
        for hz in ("near", "far"):
            stt = result[p][hz]["state"]
            result[p][hz]["likely"] = bt[p][hz]["by_state"].get(stt, {"n": 0}) if stt else {"n": 0}
    changes = []
    for p in result:
        for hz in ("near", "far"):
            old = (prev.get(p) or {}).get(hz, {})
            if old and old.get("state") != result[p][hz]["state"]:
                changes.append({"product": p, "horizon": hz, "from": old.get("state"), "to": result[p][hz]["state"]})
    fetch_log = read_json(path("fetch_log.json"), {})
    indicators = []
    for r in ind.values():
        s = r.pop("series")
        r["history"] = [[d.isoformat(), v] for d, _, v in s[-160:]]
        indicators.append(r)
    latest = {
        "generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "run_date": run.isoformat(),
        "method": {"trailing_observations": K, "vote_threshold_z": THR, "red_above": RED, "green_below": GREEN,
                   "near_groups": NEAR, "far_groups": FAR, "min_move_pct": MIN_MOVE, "group_names": GROUPS},
        "products": result,
        "changes": changes,
        "indicators": indicators,
        "backtest": bt,
        "backtest_rows": bt_rows,
        "contract_history": {p: [[q, v["qoq"], v["basis"], v["source_url"]] for q, v in sorted(h.items())] for p, h in hist.items()},
        "state_history": states,
        "fetch": {k: v for k, v in fetch_log.items() if isinstance(v, dict)},
    }
    write_json(path("history", "last_result.json"), result)
    write_json(f"{SITE_DATA}/latest.json", latest)
    write_csv(path("history", "backtest.csv"), bt_rows, list(bt_rows[0]) if bt_rows else ["quarter"])
    for p in result:
        for hz in ("near", "far"):
            r = result[p][hz]
            print(f"{p} {hz:4} composite {r['composite']} state {r['state']} (raw {r['raw_state']}) confidence {r['confidence']}"
                  f" | likely n={r['likely'].get('n')} median={r['likely'].get('median')}")
        print("   groups:", {g: (v["vote"], v["driver"]) for g, v in result[p]["groups"].items()})
    for p in bt:
        print(p, {hz: (v["hit_rate"], v["persistence_hit_rate"], v["calls"]) for hz, v in bt[p].items()})
    return 0


if __name__ == "__main__":
    sys.exit(main())
