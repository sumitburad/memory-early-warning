"""Price history and the price signals built from it. Plain Python, no AI.

History comes from three places, merged by date (later sources win on the same date):
1. data/history/archive_prices.csv: archived copies of TrendForce's public price pages (Internet Archive), 2016 on,
   built once by mew/backfill.py; every row keeps the snapshot it came from.
2. data/seed/spot_weekly.csv: TrendForce weekly spot updates (news posts), from Oct 2025.
3. data/boards/*.csv: the live boards, read every week.

Archived copies of the DRAMeXchange home page carry no price date, only the day of the capture. NAND wafer prices change
once a week and that page showed them up to three weeks late, so from the start of the dated weekly readings an undated
wafer capture counts only where no dated reading exists in the UNDATED_GAP days before it.
"""
import datetime as dt
import functools
import json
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
# changed: DDR4 2133 -> 2400 -> 2666 -> 3200), so items are matched loosely; eTT (untested) grades are left out.
SERIES = {
    "ddr4_8gb_spot": dict(kind="chip_spot", label="DDR4 8Gb chip spot", unit="$ per chip",
                          match=r"^DDR4 8Gb? ?\(?1G[x*]8\)?(?!.*eTT)"),
    "ddr5_16gb_spot": dict(kind="chip_spot", label="DDR5 16Gb chip spot", unit="$ per chip",
                           match=r"^DDR5 16Gb? ?\(?2G[x*]8\)? ?4800"),
    "ddr4_16gb_spot": dict(kind="chip_spot", label="DDR4 16Gb chip spot", unit="$ per chip",
                           match=r"^DDR4 16Gb? ?\(?2G[x*]8\)?(?!.*eTT)"),
    "ddr3_4gb_spot": dict(kind="chip_spot", label="DDR3 4Gb chip spot", unit="$ per chip",
                          match=r"^DDR3 4Gb 512Mx8 1[36]"),
    "ddr4_8gb_contract": dict(kind="contract", label="DDR4 8Gb chip contract", unit="$ per chip",
                              match=r"^DDR4 8Gb ?\(?1G[x*]8\)?"),
    "ddr4_16gb_contract": dict(kind="contract", label="DDR4 16Gb chip contract", unit="$ per chip",
                               match=r"^DDR4 16Gb ?\(?2G[x*]8\)?"),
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
    "flash_mlc64_spot": dict(kind="flash_spot", label="64Gb MLC NAND chip spot", unit="$ per chip",
                             match=r"^(MLC )?64Gb ?8G"),
    "ssd_512_contract": dict(kind="ssd_contract", label="512GB PC-client OEM SSD contract price (TLC PCIe, value grade)",
                           unit="$ per drive", match=r"^512GB.*TLC PCIe"),
    "ssd_1tb_contract": dict(kind="ssd_contract", label="1TB PC-client OEM SSD contract price (TLC PCIe, value grade)",
                           unit="$ per drive", match=r"^1TB.*TLC PCIe"),
}

CHIP = re.compile(r"^(DDR\d?|LPDDR ?\d|GDDR\d) ?\d+G", re.I)
RETAIL = r"^(ADATA|AVEXIR|G\.SKILL|Kingston|Tigo|tigo|Asgard|KLEVV|BR|Intel|Samsung|Crucial|WD|Kimtigo|Toshiba|PNY|Silicon Power)\b"


def _norm(item):
    return re.sub(r"\s+", " ", str(item or "")).strip()


def table_kind(items, headers):
    """What a price table holds: from its header row when it has one, else from its items (the archived
    DRAMeXchange home page has no header row)."""
    h = " ".join(headers or [])
    its = [_norm(i) for i in items]

    def has(pat):
        return any(re.search(pat, i, re.I) for i in its)

    if (headers and headers[0] == "Brand") or has(RETAIL):
        return "other"            # brand SSDs and retail modules
    if has(r"GDDR|LPDDR|eMMC|MicroSD|USB|mCOB"):
        return "other"
    if has(r"TB-|GB-mSATA|PCIe-Value"):
        return "ssd_contract"
    if has(r"^\d+Gb TLC$"):
        return "wafer_spot"
    if has(r"SO-DIMM"):
        return "contract"         # contract table: SO-DIMM modules (with hyphen) and chips
    if has(r"[SUR]DIMM"):
        return "module_spot"      # module spot: "DDR4 SODIMM 8GB 2666", "DDR5 UDIMM 16GB 4800/5600"
    if has(r"MLC|SLC|3D TLC"):
        return "flash_spot" if ("Daily" in h or not headers) else "flash_contract"
    if any(CHIP.search(i) for i in its):
        return "chip_spot" if ("Daily" in h or not headers) else "contract"
    return "other"


@functools.lru_cache(maxsize=None)
def tagged():
    """Every price row from the archive and the live boards, tagged with its table kind:
    [(kind, date, item, value, source_url, seen, dated)], where seen is the first day the row could be read (the
    archive capture or the board fetch) and dated says whether the date is the price's own or only the capture day.
    The free contract table runs a month or more behind, so seen matters there."""
    groups = {}
    for r in _rows(path("history", "archive_prices.csv")):
        if r.get("item"):
            groups.setdefault(("a", r["page"], r["snapshot"], r["table"]), []).append(r)
    for board in ("dram_spot", "dram_contract", "wafer_spot"):
        for r in _rows(path("boards", board + ".csv")):
            groups.setdefault(("b", board, r["as_of"] or r["fetched"], r["table"]), []).append(r)
    out = []
    for key, rows in groups.items():
        try:
            hdr = json.loads(rows[0].get("headers") or "[]")
        except ValueError:
            hdr = []
        kind = table_kind([r["item"] for r in rows], hdr)
        for r in rows:
            d = pdate(r.get("date") or r.get("as_of") or r.get("fetched"))
            v = num(r.get("value") if key[0] == "a" else r.get("avg"))
            seen = pdate(r["snapshot"][:4] + "-" + r["snapshot"][4:6] + "-" + r["snapshot"][6:8]) if key[0] == "a" \
                else pdate(r.get("fetched"))
            if d and v is not None:
                out.append((kind, d, _norm(r["item"]), v, r.get("snapshot_url") or r.get("source_url") or "",
                            max(d, seen or d), not (key[0] == "a" and str(key[1]).startswith(UNDATED_PAGE))))
    return out


def _speed_rank(item):
    """Prefer the fastest (mainstream) speed grade when two are listed on the same day."""
    m = re.findall(r"(\d{4})(?:/\d{4})?", item)
    return -max(int(x) for x in m) if m else 0


UNDATED_PAGE = "www.dramexchange.com"    # archived home page: no price date, only the capture day
UNDATED_GAP = 21                         # days
SEED_SERIES = {"ddr4_8gb_spot": "spot_ddr4_8gb", "wafer_512_tlc": "spot_nand_wafer_512gb_tlc"}


def _seed(sid):
    """TrendForce's dated weekly spot posts for one series: [(date, row)]."""
    rows = [(pdate(r["date"]), r) for r in _rows(path("seed", "spot_weekly.csv")) if r["series"] == SEED_SERIES.get(sid)]
    return sorted([(d, r) for d, r in rows if d], key=lambda x: x[0])


def _drop_undated(rows, seed_dates):
    """Leave out undated captures once dated weekly readings exist, except where those have a gap."""
    if not seed_dates:
        return rows
    start = min(seed_dates)
    dated = set(seed_dates) | {r[1] for r in rows if r[6]}
    return [r for r in rows if r[6] or r[1] < start or not any(0 <= (r[1] - d).days <= UNDATED_GAP for d in dated)]


@functools.lru_cache(maxsize=None)
def history(sid):
    """[(date, available_date, value, item, source)] for one series, all sources merged (one value per date)."""
    spec = SERIES[sid]
    pat = re.compile(spec["match"], re.I)
    rows = [r for r in tagged() if r[0] == spec["kind"] and pat.search(r[2])]
    if spec["kind"] == "wafer_spot":
        rows = _drop_undated(rows, [d for d, _ in _seed("wafer_512_tlc")])
    merged, seen = {}, {}
    for _, d, item, v, url, s, _ in rows:
        merged.setdefault(d, []).append((item, v, url))
        seen[(d, item)] = min(s, seen.get((d, item), s))
    # TrendForce's weekly spot posts fill weeks the archive missed
    for d, r in _seed(sid):
        if d not in merged:
            merged[d] = [("weekly spot update", float(r["value"]), r["source_url"])]
    out = []
    for d in sorted(merged):
        item, v, url = sorted(merged[d], key=lambda x: _speed_rank(x[0]))[0]
        out.append((d, seen.get((d, item), d), v, item, url))
    return out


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
    it. Percent changes chain cleanly across item switches, where price levels do not. Once the preferred series has
    dated weekly readings, the fallbacks are no longer used."""
    out = {}
    seeded = [d for d, _ in _seed(sids[0])]
    for sid in reversed(sids):  # earlier sids win
        for d, a, v in momentum(plain(sid), days, min_pts):
            if sid == sids[0] or not seeded or d < seeded[0]:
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
