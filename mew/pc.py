"""The PC maker layer: what memory and storage cost per notebook, from public prices only. Plain Python, no AI.

- PC DRAM: TrendForce's DDR5 (or DDR4) 8GB SO-DIMM contract price, per GB.
- Client SSD: TrendForce's street price for value-grade TLC PCIe SSDs (512GB and 1TB). OEMs buy on contract, usually
  below street, so this is a public proxy that moves with the market rather than a quote.
- Planning range: today's cost moved by what contract prices did after past quarter ends whose readings matched
  today's (the outlook's middle half). Company quotes, mixes and allocations never enter this page.
"""
import datetime as dt
import statistics as st

from . import series as S
from .common import add_quarters, quarter_of, quarter_end

CONFIGS = [
    {"id": "mainstream", "name": "Mainstream notebook", "spec": "16GB DDR5 + 512GB SSD", "dram_gb": 16, "ssd": "ssd_512_street"},
    {"id": "premium", "name": "Premium notebook", "spec": "32GB DDR5 + 1TB SSD", "dram_gb": 32, "ssd": "ssd_1tb_street"},
]
DRAM_SIDS = ["ddr5_8gb_sodimm", "ddr4_8gb_sodimm"]     # $ per 8GB module -> $ per GB
PC_DRAM_OUTCOME = ["ddr5_8gb_sodimm", "ddr4_8gb_sodimm", "ddr4_4gb_sodimm"]
SSD_OUTCOME = ["ssd_512_street", "ssd_1tb_street"]


def _cut(series, as_of):
    return [x for x in series if x[0] <= as_of and x[1] <= as_of]


def dram_per_gb(as_of):
    """(date, $ per GB, source item, url) from the latest SO-DIMM contract print visible on as_of."""
    for sid in DRAM_SIDS:
        h = _cut(S.history(sid), as_of)
        if h:
            d, _, v, item, url = h[-1]
            return d, v / 8.0, item, url
    return None


def ssd_price(sid, as_of):
    h = _cut(S.history(sid), as_of)
    if h:
        d, _, v, item, url = h[-1]
        return d, v, item, url
    return None


def cost_at(cfg, as_of):
    dg, ss = dram_per_gb(as_of), ssd_price(cfg["ssd"], as_of)
    if not dg or not ss:
        return None
    dram = round(dg[1] * cfg["dram_gb"], 2)
    return {"dram": dram, "ssd": round(ss[1], 2), "total": round(dram + ss[1], 2),
            "dram_as_of": dg[0].isoformat(), "ssd_as_of": ss[0].isoformat(), "dram_per_gb": round(dg[1], 3),
            "dram_item": dg[2], "ssd_item": ss[2], "dram_url": dg[3], "ssd_url": ss[3]}


def month_ends(start, end):
    out, y, m = [], start.year, start.month
    while (y, m) <= (end.year, end.month):
        out.append(dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1))
        y, m = y + (m == 12), m % 12 + 1
    return out


def quarterly_outcome(sids, label, min_prints=2, until=None):
    """Realized quarterly change of the average price, measured from TrendForce's own published prints (archived
    and live). A quarter counts only when both it and the quarter before have at least min_prints prints of the same
    item (contract prints are monthly; SSD street prices are updated about once a quarter, so one print is used)."""
    out = {}
    for sid in reversed(sids):          # earlier sids win
        by_q = {}
        for d, a, v, item, url in S.history(sid):
            by_q.setdefault(quarter_of(d), []).append((v, url))
        for q in sorted(by_q):
            p = add_quarters(q, -1)
            if until and quarter_end(q) > until:
                continue  # a quarter still in progress is not an outcome yet
            if p in by_q and len(by_q[q]) >= min_prints and len(by_q[p]) >= min_prints:
                cur, prev = st.mean(v for v, _ in by_q[q]), st.mean(v for v, _ in by_q[p])
                out[q] = {"qoq": round((cur / prev - 1) * 100, 1), "basis": "measured", "low": None, "high": None,
                          "source_url": by_q[q][-1][1], "item": S.SERIES[sid]["label"], "prints": len(by_q[q])}
    return out


def layer(as_of, outlook):
    """Current cost per configuration, its recent path, and a planning range for the next four quarters."""
    cfgs = []
    for cfg in CONFIGS:
        now = cost_at(cfg, as_of)
        hist = []
        for me in month_ends(dt.date(2025, 1, 1), as_of):
            me = min(me, as_of)
            c = cost_at(cfg, me)
            if c and (me - dt.date.fromisoformat(c["dram_as_of"])).days <= 75 and (me - dt.date.fromisoformat(c["ssd_as_of"])).days <= 75:
                hist.append([me.isoformat(), c["total"], c["dram"], c["ssd"]])
        def back(days):
            t = as_of - dt.timedelta(days=days)
            return next((h for h in reversed(hist) if dt.date.fromisoformat(h[0]) <= t), None)
        q3, y1 = back(90), back(365)
        plan = []
        if now:
            dr = {r["h"]: r for r in (outlook.get("DRAM") or {}).get("rows", []) if r.get("n")}
            nr = {r["h"]: r for r in (outlook.get("NAND") or {}).get("rows", []) if r.get("n")}
            for h in range(1, 5):
                if h in dr and h in nr:
                    def at(key):
                        return round(now["dram"] * (1 + dr[h][key] / 100) + now["ssd"] * (1 + nr[h][key] / 100), 0)
                    lo, mid, hi = at("p25"), at("median"), at("p75")
                    plan.append({"h": h, "quarter": dr[h].get("quarter"), "low": lo, "mid": mid, "high": hi,
                                 "buffer_pct": round((hi / mid - 1) * 100) if mid else None,
                                 "n": min(dr[h]["n"], nr[h]["n"])})
        cfgs.append({**cfg, "now": now, "history": hist,
                     "vs_3m": round((now["total"] / q3[1] - 1) * 100, 1) if now and q3 else None,
                     "vs_12m": round((now["total"] / y1[1] - 1) * 100, 1) if now and y1 else None,
                     "plan": plan})
    lines = []
    for sid in ("ddr5_8gb_sodimm", "ddr4_8gb_sodimm", "ssd_512_street", "ssd_1tb_street"):
        h = S.history(sid)
        lines.append({"id": sid, "name": S.SERIES[sid]["label"], "unit": S.SERIES[sid]["unit"],
                      "points": [[d.isoformat(), v] for d, _, v, _, _ in h if d >= dt.date(2024, 1, 1)],
                      "source_url": h[-1][4] if h else ""})
    return {"configs": cfgs, "lines": lines,
            "note": ("Public prices only: PC DRAM from TrendForce's SO-DIMM contract price (per GB), SSDs from its "
                     "street price for value-grade TLC PCIe drives, a proxy that OEM contract prices usually sit below. "
                     "The planning range moves today's cost by what contract prices did after past quarters with the "
                     "same readings (middle half of those paths); it is a range to budget against, not a quote.")}
