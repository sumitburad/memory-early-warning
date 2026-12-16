"""Weekly fetch of public data. Plain Python, no AI.

Each fetcher stores what it read under data/ and never deletes good history when a source fails:
the run log (data/fetch_log.json) records what worked, and the page shows it.
"""
import datetime as dt
import json
import os
import re
import sys
import traceback

from bs4 import BeautifulSoup

from .common import BROWSER_UA, get, num, path, read_csv, today, write_csv, write_json

# ---------------------------------------------------------------- TrendForce / DRAMeXchange price boards
BOARDS = {
    "dram_spot": "https://www.trendforce.com/price/dram/dram_spot",
    "dram_contract": "https://www.trendforce.com/price/dram/dram_contract",
    "wafer_spot": "https://www.trendforce.com/price/flash/wafer_spot",
}
BOARD_FIELDS = ["fetched", "as_of", "table", "item", "avg", "change_pct", "high", "low", "headers", "cells", "source_url"]
STAMP = re.compile(r"Last\s+Update\s*:?\s*(?:<[^>]*>\s*)*([0-9]{4}-[0-9]{2}-[0-9]{2}(?:\s+[0-9]{1,2}:[0-9]{2})?)", re.I)


def _cell_text(td):
    t = td.get_text(" ", strip=True)
    classes = [c for el in [td, *td.find_all(True)] for c in (el.get("class") or [])]
    falling = any(re.match(r"(fall|down|minus)([-_]|$)", c, re.I) for c in classes)
    if falling and re.search(r"[0-9]", t) and "▼" not in t:
        t = "▼ " + t  # arrow drawn as an icon: mark the fall so num() reads it as negative
    return t


def parse_board(html, source_url, fetched):
    """Read every price table on a board page into one row per item."""
    stamps = [(m.start(), m.group(1)) for m in STAMP.finditer(html)]
    rows = []
    for ti, m in enumerate(re.finditer(r"<table\b.*?</table>", html, re.S | re.I)):
        as_of = next((s for pos, s in reversed(stamps) if pos < m.start()), stamps[0][1] if stamps else "")
        soup = BeautifulSoup(m.group(0), "html.parser")
        headers = [th.get_text(" ", strip=True) for th in soup.find_all("th")]
        for tr in soup.find_all("tr"):
            tds = tr.find_all("td")
            if len(tds) < 3:
                continue
            cells = [_cell_text(td) for td in tds]
            item = cells[0]
            if not item or len(item) > 80 or num(item) is not None:
                continue
            vals = [num(c) for c in cells[1:]]
            hdr = headers[-len(cells):] if len(headers) >= len(cells) else []
            named = dict(zip(hdr[1:], vals)) if hdr else {}
            avg = next((v for h, v in named.items() if "average" in h.lower() and "change" not in h.lower() and v is not None), None)
            chg = next((v for h, v in named.items() if "change" in h.lower() and v is not None), None)
            hi = next((v for h, v in named.items() if "high" in h.lower() and v is not None), None)
            lo = next((v for h, v in named.items() if "low" in h.lower() and "change" not in h.lower() and v is not None), None)
            if avg is None:  # no usable header row: spot boards list high, low, session high, session low, average, change
                plain = [v for c, v in zip(cells[1:], vals) if v is not None and "%" not in c]
                pct = [v for c, v in zip(cells[1:], vals) if v is not None and "%" in c]
                avg = plain[4] if len(plain) >= 5 else (plain[2] if len(plain) >= 3 else None)
                chg = pct[0] if pct else chg
            if avg is None:
                continue
            rows.append({"fetched": fetched, "as_of": as_of, "table": ti, "item": item, "avg": avg, "change_pct": chg,
                         "high": hi, "low": lo, "headers": json.dumps(hdr, ensure_ascii=False),
                         "cells": json.dumps(cells, ensure_ascii=False), "source_url": source_url})
    return rows


def fetch_boards(log):
    for board, url in BOARDS.items():
        try:
            html = get(url).text
            rows = parse_board(html, url, today().isoformat())
            if len(rows) < 2:
                raise RuntimeError(f"parsed {len(rows)} rows")
            p = path("boards", board + ".csv")
            old = read_csv(p)
            seen = {(r["as_of"], r["item"], str(r["table"])) for r in old}
            new = [r for r in rows if (r["as_of"], r["item"], str(r["table"])) not in seen]
            write_csv(p, old + new, BOARD_FIELDS)
            log[board] = {"ok": True, "rows": len(rows), "new": len(new), "as_of": sorted({r["as_of"] for r in rows}),
                          "items": [r["item"] for r in rows][:40]}
        except Exception as e:  # noqa: BLE001
            log[board] = {"ok": False, "error": str(e)[:300]}


# ---------------------------------------------------------------- SEC EDGAR XBRL company facts
COMPANIES = {
    "MU": (723125, ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet",
                    "GrossProfit", "CostOfGoodsAndServicesSold", "CostOfRevenue", "InventoryNet",
                    "PaymentsToAcquirePropertyPlantAndEquipment"]),
    "MSFT": (789019, ["PaymentsToAcquirePropertyPlantAndEquipment"]),
    "GOOGL": (1652044, ["PaymentsToAcquirePropertyPlantAndEquipment"]),
    "AMZN": (1018724, ["PaymentsToAcquireProductiveAssets", "PaymentsToAcquirePropertyPlantAndEquipment"]),
    "META": (1326801, ["PaymentsToAcquirePropertyPlantAndEquipment"]),
    "ORCL": (1341439, ["PaymentsToAcquirePropertyPlantAndEquipment"]),
    "AMAT": (6951, ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet"]),
    "LRCX": (707549, ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet"]),
    "KLAC": (319201, ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet"]),
    # PC makers: inventory days (inventory / cost of sales), a turn detector for PC demand
    "HPQ": (47217, ["InventoryNet", "CostOfRevenue", "CostOfGoodsAndServicesSold"]),
    "DELL": (1571996, ["InventoryNet", "CostOfRevenue", "CostOfGoodsAndServicesSold"]),
}
EDGAR_FIELDS = ["concept", "start", "end", "val", "filed", "form", "accn"]


def fetch_edgar(log):
    # The SEC blocks automated clients that do not declare a name and a real contact email (a GitHub no-reply
    # address is refused). Set the repository variable SEC_USER_AGENT to "Your Name your@email.com".
    ua = (os.getenv("SEC_USER_AGENT") or "").strip()
    if "@" not in ua:
        for ticker in COMPANIES:
            log["edgar_" + ticker] = {"ok": False, "error": "skipped: set the repository variable SEC_USER_AGENT to a name and "
                                                            "contact email; the SEC refuses requests without one"}
        return
    for ticker, (cik, concepts) in COMPANIES.items():
        try:
            url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
            facts = get(url, headers={"User-Agent": ua, "Accept-Encoding": "gzip, deflate"}).json()["facts"].get("us-gaap", {})
            rows = []
            for c in concepts:
                for unit, items in facts.get(c, {}).get("units", {}).items():
                    if unit != "USD":
                        continue
                    for f in items:
                        rows.append({"concept": c, "start": f.get("start", ""), "end": f["end"], "val": f["val"],
                                     "filed": f.get("filed", ""), "form": f.get("form", ""), "accn": f.get("accn", "")})
            if not rows:
                raise RuntimeError("no facts for " + ", ".join(concepts))
            write_csv(path("edgar", ticker + ".csv"), rows, EDGAR_FIELDS)
            last = max(r["end"] for r in rows)
            log["edgar_" + ticker] = {"ok": True, "facts": len(rows), "latest_period_end": last,
                                      "latest_filed": max(r["filed"] for r in rows), "source_url": url}
        except Exception as e:  # noqa: BLE001
            body = re.sub(r"<[^>]+>", " ", getattr(getattr(e, "response", None), "text", "") or "")
            log["edgar_" + ticker] = {"ok": False, "error": (str(e)[:200] + " | " + " ".join(body.split())[:160]).strip(" |")}


# ---------------------------------------------------------------- Taiwan memory makers' monthly revenue (FinMind open data)
TAIWAN = {"2408": "Nanya Technology (DRAM)", "8299": "Phison Electronics (NAND controllers and SSD)",
          # notebook contract makers (ODMs): their monthly revenue tracks notebook builds, a PC demand turn detector
          "2382": "Quanta Computer (notebook ODM)", "2324": "Compal Electronics (notebook ODM)",
          "3231": "Wistron (notebook ODM)", "2356": "Inventec (notebook ODM)"}


def fetch_taiwan(log):
    for sid, name in TAIWAN.items():
        try:
            url = "https://api.finmindtrade.com/api/v4/data"
            params = {"dataset": "TaiwanStockMonthRevenue", "data_id": sid, "start_date": "2012-01-01"}
            token = os.getenv("FINMIND_TOKEN")
            headers = {"User-Agent": BROWSER_UA}
            if token:
                headers["Authorization"] = "Bearer " + token
            j = get(url, headers=headers, params=params).json()
            data = j.get("data") or []
            rows = [{"year": d["revenue_year"], "month": d["revenue_month"], "revenue": d["revenue"], "reported": d["date"]}
                    for d in data if d.get("revenue")]
            if len(rows) < 24:
                raise RuntimeError(f"{len(rows)} months returned ({j.get('msg')})")
            rows.sort(key=lambda r: (r["year"], r["month"]))
            write_csv(path("taiwan", sid + ".csv"), rows, ["year", "month", "revenue", "reported"])
            log["taiwan_" + sid] = {"ok": True, "months": len(rows), "latest": f"{rows[-1]['year']}-{rows[-1]['month']:02d}"}
        except Exception as e:  # noqa: BLE001
            log["taiwan_" + sid] = {"ok": False, "error": str(e)[:300]}


# ---------------------------------------------------------------- equities (weekly closes)
EQUITIES = {"MU": "Micron", "000660.KS": "SK hynix", "^SOX": "PHLX Semiconductor index", "BZ=F": "Brent crude futures"}
STOOQ = {"MU": "mu.us", "^SOX": "^sox"}


def _stooq(sym):
    txt = get(f"https://stooq.com/q/d/l/?s={sym}&i=w").text
    out = []
    for line in txt.strip().splitlines()[1:]:
        p = line.split(",")
        if len(p) >= 5 and num(p[4]) is not None:
            out.append({"date": p[0], "close": num(p[4])})
    return out


def fetch_equities(log):
    try:
        import yfinance as yf
    except Exception:  # noqa: BLE001
        yf = None
    for sym, name in EQUITIES.items():
        rows, err = [], None
        if yf is not None:
            try:
                h = yf.Ticker(sym).history(period="15y", interval="1wk", auto_adjust=True)
                rows = [{"date": d.date().isoformat(), "close": round(float(c), 4)} for d, c in h["Close"].dropna().items()]
            except Exception as e:  # noqa: BLE001
                err = str(e)[:200]
        if len(rows) < 100 and sym in STOOQ:
            try:
                rows = _stooq(STOOQ[sym])
            except Exception as e:  # noqa: BLE001
                err = (err or "") + " | stooq: " + str(e)[:150]
        if len(rows) >= 100:
            write_csv(path("equities", sym.replace("^", "") + ".csv"), rows, ["date", "close"])
            log["equity_" + sym] = {"ok": True, "weeks": len(rows), "latest": rows[-1]["date"]}
        else:
            log["equity_" + sym] = {"ok": False, "error": err or f"{len(rows)} weeks"}


TWSE_REV = "https://openapi.twse.com.tw/v1/opendata/t187ap05_L"          # TWSE listed companies
TPEX_REV = "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O"       # TPEx (OTC) companies
OFFICIAL = {"2408": TWSE_REV, "8299": TPEX_REV, "2382": TWSE_REV, "2324": TWSE_REV, "3231": TWSE_REV, "2356": TWSE_REV}


def fetch_official_revenue(log):
    """The exchanges' own monthly revenue release for the latest month, used to cross-check the stored series."""
    out, cache = {}, {}
    for sid, url in OFFICIAL.items():
        try:
            if url not in cache:
                cache[url] = get(url, headers={"User-Agent": BROWSER_UA, "Accept": "application/json"}).json()
            rows = cache[url]
            row = next(r for r in rows if str(r.get("公司代號", "")).strip() == sid)
            ym = re.sub(r"\D", "", str(row.get("資料年月", "")))
            y, m = int(ym[:-2]) + 1911, int(ym[-2:])
            rev = num(row.get("營業收入-當月營收"))
            if rev is None:
                raise ValueError("no monthly revenue field")
            out[sid] = {"year": y, "month": m, "revenue": rev * 1000, "yoy": num(row.get("營業收入-去年同月增減(%)")),
                        "source_url": url}
            log["official_" + sid] = {"ok": True, "month": f"{y}-{m:02d}"}
        except Exception as e:  # noqa: BLE001
            log["official_" + sid] = {"ok": False, "error": str(e)[:200]}
    if out:
        write_json(path("taiwan", "official.json"), out)


def main():
    log = {"started": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
    for step in (fetch_boards, fetch_edgar, fetch_taiwan, fetch_official_revenue, fetch_equities):
        try:
            step(log)
        except Exception:  # noqa: BLE001
            log[step.__name__] = {"ok": False, "error": traceback.format_exc()[-300:]}
    log["finished"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    write_json(path("fetch_log.json"), log)
    for k, v in log.items():
        if isinstance(v, dict):
            print(f"{k:22} {'ok ' if v.get('ok') else 'FAILED'} {json.dumps({x: y for x, y in v.items() if x != 'ok'})[:400]}")
    ok = sum(1 for v in log.values() if isinstance(v, dict) and v.get("ok"))
    print(f"{ok} sources fetched")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
