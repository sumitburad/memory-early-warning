"""Synthetic inputs for an offline end-to-end run (no network). Usage: MEW_DATA=tests/out/data python -m tests.fixtures"""
import csv
import datetime as dt
import json
import math
import os
import random
import shutil

from mew import fetch
from mew.common import DATA, ROOT, path, write_csv

random.seed(7)
D = dt.date


def board_html(rows, headers, stamp):
    th = "".join(f"<th>{h}</th>" for h in headers)
    trs = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f"<div><span>Last Update {stamp} (GMT+8)</span><table><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table></div>"


def boards():
    spot_h = ["Item", "Daily High", "Daily Low", "Session High", "Session Low", "Session Average", "Session Change"]
    con_h = ["Item", "Session High", "Session Low", "Session Average", "Average Change", "Low Change"]
    start = D(2026, 6, 5)
    all_rows = {"dram_spot": [], "wafer_spot": [], "dram_contract": [], "flash_contract": []}
    ddr5, ddr4, wafer = 20.0, 12.0, 18.0
    for w in range(28):
        d = start + dt.timedelta(days=7 * w)
        g = 1.06 if w < 18 else 0.97
        ddr5 *= g * random.uniform(0.99, 1.01)
        ddr4 *= g * random.uniform(0.99, 1.01)
        wafer *= (1.02 if w < 12 else 0.95)
        html = board_html([["DDR5 16Gb (2Gx8) 4800/5600", 1, 1, 1, 1, f"{ddr5:.3f}", '<span class="rise-trend">1.2 %</span>'],
                           ["DDR4 8Gb (1Gx8) 3200", 1, 1, 1, 1, f"{ddr4:.3f}", "▼ 0.70 %"]], spot_h, f"{d} 18:10")
        all_rows["dram_spot"] += fetch.parse_board(html, fetch.BOARDS["dram_spot"], d.isoformat())
        html = board_html([["512Gb TLC", 1, 1, 1, 1, f"{wafer:.3f}", "0.00 %"], ["MicroSD 16GB", 1, 1, 1, 1, "2.2", "0 %"]], spot_h, f"{d} 14:40")
        all_rows["wafer_spot"] += fetch.parse_board(html, fetch.BOARDS["wafer_spot"], d.isoformat())
    for m in range(6, 13):
        d = D(2026, m, 28)
        html = board_html([["DDR4 8Gb 1Gx8", 36, 25, f"{8 + 3 * (m - 5):.2f}", "▲ 5.77 %", "▲ 6.38 %"],
                           ["DDR5 8GB SO-DIMM", 175, 160, 165, "▲ 24.06 %", "▲ 35.59 %"]], con_h, f"{d} 15:00")
        all_rows["dram_contract"] += fetch.parse_board(html, fetch.BOARDS["dram_contract"], d.isoformat())
        html = board_html([["TLC 512Gb 64Gx8", 9, 7, f"{6 + 0.5 * (m - 5):.2f}", "▲ 3 %", "0 %"]], con_h, f"{d} 15:00")
        all_rows["flash_contract"] += fetch.parse_board(html, fetch.BOARDS["flash_contract"], d.isoformat())
    for b, rows in all_rows.items():
        assert rows, b
        write_csv(path("boards", b + ".csv"), rows, fetch.BOARD_FIELDS)
    print("boards:", {b: len(r) for b, r in all_rows.items()}, all_rows["dram_spot"][1]["change_pct"], all_rows["dram_contract"][0]["avg"])


def edgar_from_micron():
    mic = json.load(open("/home/claude/memsys/data/micron.json"))["rows"] if os.path.exists("/home/claude/memsys/data/micron.json") else []
    rows, fy_start, ytd = [], None, {}
    prev_end = None
    for r in mic:
        end = D.fromisoformat(r["fq_end"])
        start = (prev_end + dt.timedelta(days=1)) if prev_end else end - dt.timedelta(days=90)
        fq = int(r["fiscal_q"][2])
        if fq == 1 or fy_start is None:
            fy_start, ytd = start, {"rev": 0, "gp": 0, "capex": 0}
        filed = (end + dt.timedelta(days=35)).isoformat()
        capex = r["revenue_musd"] * 1e6 * random.uniform(0.25, 0.4)
        ytd["rev"] += r["revenue_musd"] * 1e6
        ytd["gp"] += r["gross_profit_musd"] * 1e6
        ytd["capex"] += capex
        if fq < 4:
            rows.append({"concept": "RevenueFromContractWithCustomerExcludingAssessedTax", "start": start.isoformat(), "end": end.isoformat(), "val": r["revenue_musd"] * 1e6, "filed": filed, "form": "10-Q"})
            rows.append({"concept": "GrossProfit", "start": start.isoformat(), "end": end.isoformat(), "val": r["gross_profit_musd"] * 1e6, "filed": filed, "form": "10-Q"})
            rows.append({"concept": "RevenueFromContractWithCustomerExcludingAssessedTax", "start": fy_start.isoformat(), "end": end.isoformat(), "val": ytd["rev"], "filed": filed, "form": "10-Q"})
            rows.append({"concept": "GrossProfit", "start": fy_start.isoformat(), "end": end.isoformat(), "val": ytd["gp"], "filed": filed, "form": "10-Q"})
        else:
            f10k = (end + dt.timedelta(days=50)).isoformat()
            rows.append({"concept": "RevenueFromContractWithCustomerExcludingAssessedTax", "start": fy_start.isoformat(), "end": end.isoformat(), "val": ytd["rev"], "filed": f10k, "form": "10-K"})
            rows.append({"concept": "GrossProfit", "start": fy_start.isoformat(), "end": end.isoformat(), "val": ytd["gp"], "filed": f10k, "form": "10-K"})
        rows.append({"concept": "PaymentsToAcquirePropertyPlantAndEquipment", "start": fy_start.isoformat(), "end": end.isoformat(), "val": ytd["capex"], "filed": filed, "form": "10-Q"})
        if r.get("inventory_musd"):
            rows.append({"concept": "InventoryNet", "start": "", "end": end.isoformat(), "val": r["inventory_musd"] * 1e6, "filed": filed, "form": "10-Q"})
        prev_end = end
    write_csv(path("edgar", "MU.csv"), rows, fetch.EDGAR_FIELDS)
    return len(rows)


def edgar_synthetic(ticker, concept, base, growth, ytd_style):
    rows = []
    for y in range(2013, 2027):
        tot = 0
        for qn in range(1, 5):
            s = D(y, 3 * qn - 2, 1)
            e = D(y + (qn == 4), (3 * qn) % 12 + 1, 1) - dt.timedelta(days=1)
            if e > D(2026, 10, 1):
                break
            v = base * (growth ** ((y - 2013) * 4 + qn)) * random.uniform(0.9, 1.1)
            tot += v
            filed = (e + dt.timedelta(days=30)).isoformat()
            if ytd_style:
                rows.append({"concept": concept, "start": D(y, 1, 1).isoformat(), "end": e.isoformat(), "val": tot, "filed": filed, "form": "10-Q"})
            else:
                rows.append({"concept": concept, "start": s.isoformat(), "end": e.isoformat(), "val": v, "filed": filed, "form": "10-Q"})
    write_csv(path("edgar", ticker + ".csv"), rows, fetch.EDGAR_FIELDS)


def taiwan():
    for sid, base in (("2408", 5e9), ("8299", 4e9)):
        rows = []
        for i in range(12 * 15):
            y, m = 2012 + i // 12, i % 12 + 1
            if (y, m) > (2026, 11):
                break
            v = base * (1 + 0.5 * math.sin(i / 9)) * (1.1 ** (i / 12)) * random.uniform(0.95, 1.05)
            rows.append({"year": y, "month": m, "revenue": round(v), "reported": f"{y + (m == 12)}-{m % 12 + 1:02d}-01"})
        write_csv(path("taiwan", sid + ".csv"), rows, ["year", "month", "revenue", "reported"])


def equities():
    for sym, base in (("MU", 30), ("000660.KS", 60000), ("SOX", 800)):
        rows, v = [], base
        d = D(2012, 1, 6)
        while d <= D(2026, 12, 11):
            v *= math.exp(random.gauss(0.002, 0.04))
            rows.append({"date": d.isoformat(), "close": round(v, 2)})
            d += dt.timedelta(days=7)
        write_csv(path("equities", sym + ".csv"), rows, ["date", "close"])


def main():
    for sub in ("seed",):
        src = os.path.join(ROOT, "data", sub)
        dst = os.path.join(DATA, sub)
        if os.path.abspath(src) != os.path.abspath(dst):
            shutil.rmtree(dst, ignore_errors=True)
            shutil.copytree(src, dst)
    boards()
    print("micron facts:", edgar_from_micron())
    for t in ("MSFT", "GOOGL", "AMZN", "META", "ORCL"):
        edgar_synthetic(t, "PaymentsToAcquirePropertyPlantAndEquipment", 3e9, 1.05, True)
    for t in ("AMAT", "LRCX", "KLAC"):
        edgar_synthetic(t, "RevenueFromContractWithCustomerExcludingAssessedTax", 2e9, 1.025, False)
    taiwan()
    equities()
    json.dump({"started": "test", "dram_spot": {"ok": True, "rows": 2}, "edgar_MU": {"ok": True, "latest_period_end": "2026-08-27"},
               "taiwan_8299": {"ok": False, "error": "HTTP 402"}}, open(path("fetch_log.json"), "w"))


if __name__ == "__main__":
    main()
