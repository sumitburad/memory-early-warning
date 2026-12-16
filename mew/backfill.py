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


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "probe"
    if mode == "probe":
        probe()
    else:
        raise SystemExit("unknown mode " + mode)
