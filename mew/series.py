"""Price history and the price signals built from it. Plain Python, no AI.

History comes from three places, merged by date (later sources win on the same date):
1. data/history/archive_prices.csv: archived copies of TrendForce's public price pages (Internet Archive), 2016 on,
   built once by mew/backfill.py; every row keeps the snapshot it came from.
2. data/seed/spot_weekly.csv: TrendForce weekly spot updates (news posts), from Oct 2025.
3. data/boards/*.csv: the live boards, read every week.
"""
import datetime as dt
import functools
import re
import statistics as st

from .common import path, num
from .common import read_csv as _read_csv

D = dt.date


@functools.lru_cache(maxsize=None)
def _rows(p):
    return _read_csv(p)


def pdate(s):
    try:
        return D.fromisoformat(str(s or "")[:10])
    except ValueError:
        return None


# Which items make up each price series. A series can chain several items over time (the mainstream speed grade
# changed: DDR4 2133 -> 2400 -> 2666 -> 3200); "rank" breaks ties when two are listed on the same day.
SERIES = {
    "ddr4_8gb_spot": dict(kind="chip_spot", label="DDR4 8Gb chip spot", unit="$ per chip",
                          match=r"^DDR4 8Gb \(?1Gx8\)? ?(2133|2400|2666|3200)", rank=r"(3200|2666|2400|2133)"),
    "ddr5_16gb_spot": dict(kind="chip_spot", label="DDR5 16Gb chip spot", unit="$ per chip",
                           match=r"^DDR5 16Gb? \(2Gx8\) 4800/5600"),
    "ddr4_16gb_spot": dict(kind="chip_spot", label="DDR4 16Gb chip spot", unit="$ per chip",
                           match=r"^DDR4 16Gb \(2Gx8\) (2666|3200)", rank=r"(3200|2666)"),
    "ddr3_4gb_spot": dict(kind="chip_spot", label="DDR3 4Gb chip spot", unit="$ per chip",
                          match=r"^DDR3 4Gb 512Mx8 1600/1866"),
    "ddr4_8gb_contract": dict(kind="contract", label="DDR4 8Gb chip contract", unit="$ per chip",
                              match=r"^DDR4 8Gb ?\(?1Gx8\)?$"),
    "ddr4_16gb_contract": dict(kind="contract", label="DDR4 16Gb chip contract", unit="$ per chip",
                               match=r"^DDR4 16Gb ?\(?2Gx8\)?$"),
    "ddr5_8gb_sodimm": dict(kind="contract", label="DDR5 8GB SO-DIMM contract", unit="$ per module",
                            match=r"^DDR5 8GB SO-?DIMM"),
    "ddr4_8gb_sodimm": dict(kind="contract", label="DDR4 8GB SO-DIMM contract", unit="$ per module",
                            match=r"^DDR4 8GB SO-?DIMM"),
    "ddr4_4gb_sodimm": dict(kind="contract", label="DDR4 4GB SO-DIMM contract", unit="$ per module",
                            match=r"^DDR4 4GB SO-?DIMM"),
    "ddr5_16gb_udimm": dict(kind="module_spot", label="DDR5 16GB UDIMM module spot", unit="$ per module",
                            match=r"^DDR5 UDIMM 16GB"),
    "ddr4_16gb_udimm": dict(kind="module_spot", label="DDR4 16GB UDIMM module spot", unit="$ per module",
                            match=r"^DDR4 UDIMM 16GB"),
    "ddr4_8gb_udimm": dict(kind="module_spot", label="DDR4 8GB UDIMM module spot", unit="$ per module",
                           match=r"^DDR4 UDIMM 8GB"),
    "wafer_512_tlc": dict(kind="wafer_spot", label="512Gb TLC NAND wafer spot", unit="$ per 512Gb",
                          match=r"^512Gb TLC$"),
    "wafer_256_tlc": dict(kind="wafer_spot", label="256Gb TLC NAND wafer spot", unit="$ per 256Gb",
                          match=r"^256Gb TLC$"),
    "wafer_128_tlc": dict(kind="wafer_spot", label="128Gb TLC NAND wafer spot", unit="$ per 128Gb",
                          match=r"^128Gb TLC$"),
    "ssd_512_street": dict(kind="ssd_street", label="512GB client SSD street price (TLC PCIe, value grade)",
                           unit="$ per drive", match=r"^512GB.*TLC PCIe"),
    "ssd_1tb_street": dict(kind="ssd_street", label="1TB client SSD street price (TLC PCIe, value grade)",
                           unit="$ per drive", match=r"^1TB.*TLC PCIe"),
    "ssd_256_street": dict(kind="ssd_street", label="256GB client SSD street price (TLC PCIe, value grade)",
                           unit="$ per drive", match=r"^256GB.*TLC PCIe"),
}

BOARD_TABLE_KIND = {  # current board layout: (board, table) -> kind
    ("dram_spot", "0"): "chip_spot", ("dram_spot", "1"): "contract", ("dram_spot", "2"): "module_spot",
    ("dram_contract", "0"): "chip_spot", ("dram_contract", "1"): "contract", ("dram_contract", "2"): "module_spot",
    ("wafer_spot", "0"): "flash_spot", ("wafer_spot", "1"): "flash_contract", ("wafer_spot", "2"): "wafer_spot",
    ("wafer_spot", "4"): "ssd_street",
}


def _norm(item):
    return re.sub(r"\s+", " ", str(item or "")).strip()


def _pick(points, spec):
    """points: {date: [(item, value, source)]} -> one value per date, preferring the higher-ranked item."""
    out = {}
    for d, lst in points.items():
        if spec.get("rank"):
            order = spec["rank"].strip("()").split("|")
            def rk(x):
                m = re.search(spec["rank"], x[0])
                return order.index(m.group(1)) if m else len(order)
            lst = sorted(lst, key=rk)
        out[d] = lst[0]
    return out


@functools.lru_cache(maxsize=None)
def history(sid):
    """[(date, available_date, value, item, source)] for one series, all sources merged."""
    spec = SERIES[sid]
    pat = re.compile(spec["match"], re.I)
    by_src = []
    # 1) archived pages
    arch = {}
    for r in _rows(path("history", "archive_prices.csv")):
        if r.get("kind") != spec["kind"] or not pat.search(_norm(r["item"])):
            continue
        d, v = pdate(r["date"]), num(r["value"])
        if d and v is not None:
            arch.setdefault(d, []).append((_norm(r["item"]), v, r.get("snapshot_url") or ""))
    by_src.append(_pick(arch, spec))
    # 2) weekly news seed (spot only)
    seed_map = {"ddr4_8gb_spot": "spot_ddr4_8gb", "wafer_512_tlc": "spot_nand_wafer_512gb_tlc"}
    if sid in seed_map:
        sd = {}
        for r in _rows(path("seed", "spot_weekly.csv")):
            if r["series"] == seed_map[sid] and pdate(r["date"]):
                sd[pdate(r["date"])] = [("seed", float(r["value"]), r["source_url"])]
        by_src.append(_pick(sd, {}))
    # 3) live boards
    live = {}
    for board in ("dram_spot", "dram_contract", "wafer_spot"):
        for r in _rows(path("boards", board + ".csv")):
            if BOARD_TABLE_KIND.get((board, str(r["table"]))) != spec["kind"] or not pat.search(_norm(r["item"])):
                continue
            d, v = pdate(r["as_of"]) or pdate(r["fetched"]), num(r["avg"])
            if d and v is not None:
                live.setdefault(d, []).append((_norm(r["item"]), v, r["source_url"]))
    by_src.append(_pick(live, spec))
    merged = {}
    for src in by_src:
        for d, (item, v, url) in src.items():
            merged[d] = (item, v, url)
    return [(d, d, v, item, url) for d, (item, v, url) in sorted(merged.items())]


def plain(sid):
    """(date, available, value) triples, the format mew.model uses."""
    return [(d, a, v) for d, a, v, _, _ in history(sid)]


def weekly_last(series):
    wk = {}
    for d, a, v in series:
        wk[d.isocalendar()[:2]] = (d, a, v)
    return [wk[k] for k in sorted(wk)]


def monthly_avg(series):
    """Average of each calendar month, dated at month end."""
    m = {}
    for d, a, v in series:
        m.setdefault((d.year, d.month), []).append((a, v))
    out = []
    for (y, mo), lst in sorted(m.items()):
        end = D(y + (mo == 12), mo % 12 + 1, 1) - dt.timedelta(days=1)
        out.append((end, max(a for a, _ in lst), sum(v for _, v in lst) / len(lst)))
    return out


def momentum(series, days=91, min_pts=2):
    """Average over the last `days` versus the `days` before that, in %, at each observation.
    The document's 'spot momentum': the quarterly average change that led contract prices by 1-2 quarters."""
    out = []
    pts = [(d, a, v) for d, a, v in series if v]
    for i, (d, a, v) in enumerate(pts):
        cur = [x for e, _, x in pts[:i + 1] if (d - e).days < days]
        prev = [x for e, _, x in pts[:i + 1] if days <= (d - e).days < 2 * days]
        if len(cur) >= min_pts and len(prev) >= min_pts:
            out.append((d, a, round((st.mean(cur) / st.mean(prev) - 1) * 100, 2)))
    return out


def chain_momentum(*sids, days=91, min_pts=2):
    """Momentum per item series, then one value per date from the first series (in order of preference) that has
    it. Percent changes chain cleanly across item switches, where price levels do not."""
    out = {}
    for sid in reversed(sids):  # earlier sids win
        for d, a, v in momentum(plain(sid), days, min_pts):
            out[d] = (a, v, sid)
    return [(d, a, v) for d, (a, v, _) in sorted(out.items())]


def ratio(num_series, den_series, factor=1.0, tol_days=7):
    """num * factor / den at each den date, pairing the nearest num reading within tol_days."""
    out = []
    for d, a, v in den_series:
        near = [(abs((e - d).days), e, b, x) for e, b, x in num_series if abs((e - d).days) <= tol_days]
        if near and v:
            _, e, b, x = min(near)
            out.append((d, max(a, b), round(x * factor / v, 3)))
    return out


def spread(spot, contract, tol_days=7):
    """Spot premium over the contract price, in %, at each contract print (nearest spot within tol_days)."""
    return [(d, a, round((r - 1) * 100, 2)) for d, a, r in ratio(spot, contract, 1.0, tol_days)]
