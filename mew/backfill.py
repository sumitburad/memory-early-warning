"""One-off backfill of price history from archived copies of public price pages (Internet Archive).

Every value keeps the snapshot URL it came from, so each historical point can be opened and checked.
No AI anywhere. Run from GitHub Actions (the runner can reach web.archive.org):
    python -m mew.backfill probe   # list what the archive holds and save sample pages to probe/
    python -m mew.backfill run     # build data/history/archive_prices.csv
"""
import collections
import csv
import datetime as dt
import gzip
import json
import os
import re
import sys
import time

import requests

from mew.common import ROOT, BROWSER_UA, path, write_csv, read_csv
from mew.fetch import parse_board

CDX = "https://web.archive.org/cdx/search/cdx"
RAW = "https://web.archive.org/web/{ts}id_/{url}"
VIEW = "https://web.archive.org/web/{ts}/{url}"
UA = {"User-Agent": "memory-early-warning backfill (github.com/sumitburad/memory-early-warning) " + BROWSER_UA}

PAGES = [
    "www.dramexchange.com/",
    "dramexchange.com/",
    "www.trendforce.com/price/dram/dram_spot",
    "www.trendforce.com/price/dram/dram_contract",
    "www.trendforce.com/price/flash/wafer_spot",
    "www.trendforce.com/price/flash/flash_spot",
    "www.trendforce.com/price/flash/flash_contract",
    "www.trendforce.com/price/ssd/ssd_street",
    "www.trendforce.com/price",
]


def _get(url, params=None, tries=4, timeout=90):
    last = None
    for i in range(tries):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=timeout)
            if r.status_code in (429, 502, 503, 504):
                raise requests.HTTPError(f"HTTP {r.status_code}")
            r.raise_for_status()
            return r
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(5 + 15 * i)
    raise last


def snapshots(url, start="2015", end="2026", collapse="timestamp:8"):
    """One archived capture per day (status 200) for a page."""
    params = {"url": url, "from": start, "to": end, "output": "json", "fl": "timestamp,original,statuscode,length",
              "filter": "statuscode:200", "collapse": collapse}
    r = _get(CDX, params=params)
    rows = r.json() if r.text.strip() else []
    return [dict(zip(rows[0], x)) for x in rows[1:]] if rows else []


def raw_page(ts, url):
    time.sleep(1.5)
    r = _get(RAW.format(ts=ts, url="https://" + url if not url.startswith("http") else url))
    r.encoding = r.encoding or "utf-8"
    return r.text


def probe():
    out = os.path.join(ROOT, "probe")
    os.makedirs(out, exist_ok=True)
    report = {"generated": dt.datetime.utcnow().isoformat(), "pages": {}, "samples": [], "price_urls": []}
    for url in PAGES:
        try:
            snaps = snapshots(url)
            years = collections.Counter(s["timestamp"][:4] for s in snaps)
            report["pages"][url] = {"days": len(snaps), "per_year": dict(sorted(years.items())),
                                    "first": snaps[0]["timestamp"] if snaps else None,
                                    "last": snaps[-1]["timestamp"] if snaps else None}
            by_year = {}
            for s in snaps:
                by_year.setdefault(s["timestamp"][:4], []).append(s)
            for y, ss in sorted(by_year.items()):
                if y not in ("2016", "2018", "2020", "2021", "2022", "2023", "2024", "2025"):
                    continue
                s = ss[len(ss) // 2]
                try:
                    html = raw_page(s["timestamp"], s["original"])
                    rows = parse_board(html, VIEW.format(ts=s["timestamp"], url=s["original"]), s["timestamp"][:8])
                    name = re.sub(r"[^a-z0-9]+", "_", url.lower()).strip("_") + "_" + s["timestamp"][:8]
                    with gzip.open(os.path.join(out, name + ".html.gz"), "wt", encoding="utf-8") as f:
                        f.write(html)
                    report["samples"].append({"page": url, "ts": s["timestamp"], "bytes": len(html), "rows": len(rows),
                                              "tables": sorted({r["table"] for r in rows}),
                                              "as_of": sorted({r["as_of"] for r in rows})[:4],
                                              "items": [(r["table"], r["item"], r["avg"]) for r in rows][:60],
                                              "file": name + ".html.gz"})
                except Exception as e:  # noqa: BLE001
                    report["samples"].append({"page": url, "ts": s["timestamp"], "error": str(e)[:300]})
        except Exception as e:  # noqa: BLE001
            report["pages"][url] = {"error": str(e)[:300]}
        time.sleep(2)
    # every distinct archived DRAMeXchange / TrendForce price URL, to find dedicated price pages
    for dom in ("dramexchange.com", "trendforce.com/price"):
        try:
            params = {"url": dom, "matchType": "prefix" if "/" in dom else "domain", "output": "json",
                      "fl": "original", "collapse": "urlkey", "filter": ["statuscode:200", "original:.*[Pp]rice.*"],
                      "limit": "3000"}
            r = _get(CDX, params=params)
            rows = r.json() if r.text.strip() else []
            report["price_urls"] += [x[0] for x in rows[1:]][:1500]
        except Exception as e:  # noqa: BLE001
            report["price_urls"].append(f"ERROR {dom}: {str(e)[:200]}")
    with open(os.path.join(out, "report.json"), "w") as f:
        json.dump(report, f, indent=1)
    print(json.dumps(report["pages"], indent=1))


# ---------------------------------------------------------------- full backfill
# page -> how many captures to read: "week" = the last capture in each ISO week, "month" = the last in each month.
# DRAMeXchange's home page carried the spot tables (chips, modules, NAND wafers) from 2015; TrendForce's price pages
# carry the contract table (SO-DIMM modules, chips) and PC-client OEM SSD contract prices.
TARGETS = [
    ("www.dramexchange.com/", "week"),
    ("www.trendforce.com/price", "month"),
    ("www.trendforce.com/price/dram", "month"),
    ("www.trendforce.com/price/flash", "month"),
    ("www.trendforce.com/price/dram/dram_contract", "month"),
    ("www.trendforce.com/price/dram/dram_spot", "month"),
    ("www.trendforce.com/price/flash/wafer_spot", "month"),
    ("www.trendforce.com/price/flash/flash_spot", "month"),
]
FIELDS = ["date", "snapshot", "page", "table", "item", "value", "headers", "snapshot_url"]
OUT = ("history", "archive_prices.csv")
BUDGET_MIN = float(os.getenv("BACKFILL_MINUTES", "95"))


def _pick(snaps, every):
    key = (lambda s: dt.datetime.strptime(s["timestamp"][:8], "%Y%m%d").isocalendar()[:2]) if every == "week" \
        else (lambda s: s["timestamp"][:6])
    last = {}
    for s in snaps:
        last[key(s)] = s
    return [last[k] for k in sorted(last)]


def _one(page, s):
    url = s["original"]
    html = raw_page(s["timestamp"], url)
    view = VIEW.format(ts=s["timestamp"], url=url)
    snap_day = dt.datetime.strptime(s["timestamp"][:8], "%Y%m%d").date()
    out = []
    for r in parse_board(html, view, snap_day.isoformat()):
        d = (r["as_of"] or "")[:10] or snap_day.isoformat()
        try:  # a stamp later than the capture, or more than 400 days older, is not trusted
            dd = dt.date.fromisoformat(d)
            if dd > snap_day or (snap_day - dd).days > 400:
                d = snap_day.isoformat()
        except ValueError:
            d = snap_day.isoformat()
        out.append({"date": d, "snapshot": s["timestamp"], "page": page, "table": r["table"], "item": r["item"],
                    "value": r["avg"], "headers": r["headers"], "snapshot_url": view})
    return out


def run():
    from concurrent.futures import ThreadPoolExecutor, as_completed
    start = time.time()
    p = path(*OUT)
    rows = read_csv(p)
    done = {(r["page"], r["snapshot"]) for r in rows}
    jobs = []
    for page, every in TARGETS:
        try:
            snaps = _pick(snapshots(page), every)
        except Exception as e:  # noqa: BLE001
            print(f"{page}: CDX failed {e}")
            continue
        todo = [s for s in snaps if (page, s["timestamp"]) not in done]
        print(f"{page}: {len(snaps)} captures picked, {len(todo)} new")
        jobs += [(page, s) for s in todo]
        time.sleep(2)
    # contract and SSD tables (monthly pages) first, then the weekly spot captures newest first, so a run that hits
    # its time budget has filled the most useful gaps
    jobs.sort(key=lambda j: (j[0] == "www.dramexchange.com/", -int(j[1]["timestamp"][:8])))
    stats = collections.Counter()
    new = []
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = {}
        for page, s in jobs:
            futs[ex.submit(_one, page, s)] = (page, s)
        for f in as_completed(futs):
            page, s = futs[f]
            try:
                got = f.result()
                new += got
                stats[page + (" ok" if got else " empty")] += 1
                if not got:  # remember empty captures too, so a rerun does not fetch them again
                    new.append({"date": "", "snapshot": s["timestamp"], "page": page, "table": "", "item": "",
                                "value": "", "headers": "", "snapshot_url": VIEW.format(ts=s["timestamp"], url=s["original"])})
            except Exception as e:  # noqa: BLE001
                stats[page + " failed"] += 1
            if (time.time() - start) / 60 > BUDGET_MIN:
                print("time budget reached; the next run continues from here")
                for g in futs:
                    g.cancel()
                break
    allrows = rows + new
    allrows.sort(key=lambda r: (r["page"], r["snapshot"], str(r["table"]), r["item"]))
    write_csv(p, allrows, FIELDS)
    print(json.dumps(dict(stats), indent=1))
    print(f"{len(new)} new rows, {len(allrows)} in total, {(time.time() - start) / 60:.1f} minutes")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "probe"
    if mode == "probe":
        probe()
    elif mode == "run":
        run()
    else:
        raise SystemExit("unknown mode " + mode)
