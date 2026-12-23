"""Offline checks: board parsing, degraded runs, and the AI number guard. Run: python -m tests.test_offline"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run(mod, data, site, extra_env=None):
    env = dict(os.environ, MEW_DATA=data, MEW_SITE_DATA=site, **(extra_env or {}))
    env.pop("GEMINI_API_KEY", None) if not (extra_env or {}).get("GEMINI_API_KEY") else None
    r = subprocess.run([sys.executable, "-m", mod], cwd=ROOT, env=env, capture_output=True, text=True)
    assert r.returncode == 0, f"{mod} failed:\n{r.stdout[-2000:]}\n{r.stderr[-3000:]}"
    return r.stdout


def board_html(rows, stamp, with_headers):
    th = ("<thead><tr><th>Item</th><th>Daily High</th><th>Daily Low</th><th>Session High</th><th>Session Low</th>"
          "<th>Session Average</th><th>Session Change</th></tr></thead>") if with_headers else ""
    trs = "".join(f"<tr><td>{n}</td><td>{v*1.1:.3f}</td><td>{v*.9:.3f}</td><td>{v*1.05:.3f}</td><td>{v*.95:.3f}</td><td>{v:.3f}</td>"
                  f"<td><span class=\"trend {'fall' if c < 0 else 'rise'}-trend\">{abs(c):.2f} %</span></td></tr>" for n, v, c in rows)
    return f"<p>Last Update {stamp} (GMT+8)</p><table>{th}<tbody>{trs}</tbody></table>"


def test_parser():
    from mew.common import num
    for cell, want in {"-▼ -1.52 %": -1.52, "▼ 0.70 %": -0.7, "▲ 5.77 %": 5.77, "1,234.5": 1234.5, "—": None,
                       "DDR4 8Gb (1Gx8) 3200": None, "0.00 %": 0.0}.items():
        assert num(cell) == want, (cell, num(cell), want)
    from mew.fetch import parse_board
    rows = [("DDR5 16Gb (2Gx8) 4800/5600", 54.833, -1.79), ("DDR4 8Gb (1Gx8) 3200", 40.321, -0.7), ("GDDR6 8Gb", 12.562, 0.0)]
    for hdr in (True, False):
        out = parse_board(board_html(rows, "2026-12-11 18:10", hdr), "u", "2026-12-14")
        got = {r["item"]: (r["avg"], r["change_pct"], r["as_of"]) for r in out}
        assert got["DDR4 8Gb (1Gx8) 3200"] == (40.321, -0.7, "2026-12-11 18:10"), got
        assert got["DDR5 16Gb (2Gx8) 4800/5600"][1] == -1.79 and got["GDDR6 8Gb"][1] == 0.0, got
    print("parser ok")


def test_degraded(tmp):
    """Seed only (every live source failed), then seed plus one board reading: both must publish a page."""
    for name, boards in (("seed_only", False), ("first_run", True)):
        data, site = os.path.join(tmp, name, "data"), os.path.join(tmp, name, "site")
        shutil.copytree(os.path.join(ROOT, "data", "seed"), os.path.join(data, "seed"))
        shutil.copytree(os.path.join(ROOT, "data", "manual"), os.path.join(data, "manual"))
        os.makedirs(site)
        if boards:
            from mew import fetch
            from mew.common import write_csv
            html = board_html([("DDR5 16Gb (2Gx8) 4800/5600", 54.833, -1.79), ("DDR4 8Gb (1Gx8) 3200", 40.321, -0.7)], "2026-12-11 18:10", False)
            os.makedirs(os.path.join(data, "boards"))
            write_csv(os.path.join(data, "boards", "dram_spot.csv"), fetch.parse_board(html, fetch.BOARDS["dram_spot"], "2026-12-14"), fetch.BOARD_FIELDS)
        json.dump({"dram_spot": {"ok": boards}, "edgar_MU": {"ok": False, "error": "HTTP 403"}}, open(os.path.join(data, "fetch_log.json"), "w"))
        run("mew.model", data, site)
        run("mew.summarize", data, site)
        latest = json.load(open(os.path.join(site, "latest.json")))
        pc = {it["id"]: it for it in latest["price_compare"]["items"]}
        assert set(pc) == {"ddr4", "ddr5", "nand"}, pc.keys()
        assert pc["nand"]["contract"] == [] and pc["nand"]["spread"] == [], pc["nand"]
        if boards:
            assert len(pc["ddr5"]["spot"]) == 1, pc["ddr5"]
        summary = json.load(open(os.path.join(site, "summary.json")))
        # without filings there is no supplier-inventory vote, so the next 1-2 quarters must be no call rather than a
        # colour; quarters 3-4 may still be called from spot momentum and the hand-entered demand facts (two groups)
        assert all(v["near"]["state"] is None for v in latest["products"].values()), latest["products"]
        for v in latest["products"].values():
            if v["far"]["state"]:
                assert sum(1 for g in v["far"]["groups_used"] if v["groups"][g]["vote"] is not None) >= 2, v
        assert summary["source"] == "rules" and "no call" in summary["text"]["states"], summary["text"]
        assert "no call this week" in summary["text"]["likely_scenario"], summary["text"]
        rows = [r for sec in latest["signal_sections"] for r in sec["rows"]]
        assert len(rows) == 39 and all(r["sources"] and all(u.startswith("https://") for _, u in r["sources"]) for r in rows if r["kind"] != "outcome"), rows
        assert {r["kind"] for r in rows} >= {"scored", "placeholder", "manual", "outcome", "context"}, {r["kind"] for r in rows}
        print(name, "ok:", {p: (v["near"]["state"], v["far"]["state"]) for p, v in latest["products"].items()},
              "| indicators voting:", sum(1 for i in latest["indicators"] if i.get("vote")))


def test_signals():
    """Table classification, momentum, the confirmation hold and the trigger rules."""
    import datetime as dt
    from mew import series as S, model as M
    assert S.table_kind(["DDR4 8Gb 1Gx8 2133 MHZ", "DDR3 4Gb 512Mx8 1333/1600MHz"], []) == "chip_spot"
    assert S.table_kind(["DDR4 4GB SO-DIMM 2133MHz", "DDR4 4Gb 512Mx8 2133MHz"], []) == "contract"
    assert S.table_kind(["DDR5 8GB SO-DIMM", "DDR4 8Gb 1Gx8"], ["Item", "Session High", "Session Low", "Session Average"]) == "contract"
    assert S.table_kind(["DDR4 SODIMM 8GB 2666", "DDR4 UDIMM 8GB 2666"], []) == "module_spot"
    assert S.table_kind(["512Gb TLC", "256Gb TLC"], []) == "wafer_spot"
    assert S.table_kind(["64Gb  8Gx8 MLC", "32Gb 4Gx8 MLC"], []) == "flash_spot"
    assert S.table_kind(["ADATA", "Kingston"], []) == "other"
    assert S.table_kind(["1TB-mSATA/M.2 TLC PCIe-Value Grade"], ["Item", "High", "Low", "Average"]) == "ssd_contract"
    d0 = dt.date(2026, 1, 5)
    flat_then_up = [(d0 + dt.timedelta(weeks=i), d0 + dt.timedelta(weeks=i), 10.0 if i < 13 else 12.0) for i in range(26)]
    assert S.momentum(flat_then_up)[-1][2] == 20.0, S.momentum(flat_then_up)[-1]
    ind = {
        "a": {"id": "a", "products": ["DRAM"], "group": "tightness", "vote": 1, "z": None},
        "b": {"id": "b", "products": ["DRAM"], "group": "inventory", "vote": 0, "z": 0.1},
        "c": {"id": "c", "products": ["DRAM"], "group": "corroboration", "vote": -1, "z": -1.0},
    }
    r = M.score(ind, "DRAM", weighting="equal", gate=True)
    assert r["near"]["composite"] == 0.5 and r["near"]["state"] == "Amber" and r["near"]["held"]["from"] == "Red", r["near"]
    assert M.score(ind, "DRAM", weighting="equal", gate=False)["near"]["state"] == "Red"
    assert M.score(ind, "DRAM", weighting="document", gate=False)["near"]["composite"] == 0.53  # 0.20 / (0.20 + 0.18)
    ind["c"]["vote"] = 1
    assert M.score(ind, "DRAM", weighting="equal", gate=True)["near"]["state"] == "Red"
    print("signal rules ok")


def test_corrections():
    """Filing dates, dated wafer prices, validation on the same quarters, and one figure for the outlook."""
    import datetime as dt
    from mew import model as M, replay as rp, series as S, summarize as s
    D = dt.date
    # a quarter filed before its calendar quarter closes counts from its filing date, and not a day earlier
    real = M.micron
    M.micron = lambda as_of: ([], [(D(2026, 9, 30), D(2026, 10, 9), 131.4), (D(2026, 12, 31), D(2026, 12, 18), 118.4)], [])
    try:
        assert M.build_indicators(D(2026, 12, 17))["mu_dio"]["latest"] == 131.4
        assert M.build_indicators(D(2026, 12, 21))["mu_dio"]["latest"] == 118.4
    finally:
        M.micron = real
    # an undated capture gives way to a dated reading, but still fills a long gap and the years before
    row = lambda d, v, dated: ("wafer_spot", d, "512Gb TLC", v, "", d, dated)
    rows = [row(D(2025, 1, 5), 3.0, False), row(D(2026, 12, 14), 9.375, True), row(D(2026, 12, 16), 10.069, False),
            row(D(2026, 11, 1), 18.0, False)]
    kept = [r[3] for r in S._drop_undated(rows, [D(2025, 10, 15), D(2026, 10, 1)])]
    assert kept == [3.0, 9.375, 18.0], kept
    # validated needs more right calls than persistence on the very same quarters, not a better rate on different ones
    def led(pairs):
        return [{"product": "DRAM", "horizon": "near", "basis": "actual", "state": "Red", "model_call": "rise", "outcome": "up" if m else "flat",
                 "model_hit": m, "persistence_hit": p, "spot_hit": None} for m, p in pairs]
    tie = rp.summarize(led([(True, True)] * 9 + [(False, False)] * 3 + [(True, None)]))["DRAM"]["near"]
    assert tie["actual"]["same_dates"] == {"calls": 12, "hits": 9, "persistence_hits": 9} and not tie["validated"], tie
    assert rp.summarize(led([(True, True)] * 8 + [(True, False)]))["DRAM"]["near"]["validated"]
    assert not rp.summarize(led([(True, False)] * 3 + [(True, None)] * 9))["DRAM"]["near"]["validated"]
    out = {"rows": [{"h": 1, "n": 0}, {"h": 2, "n": 7, "median": 5.0, "p25": 1.0, "p75": 9.0, "quarter": "2027Q2", "forecast_points": 1}]}
    assert rp.likely(out, 2)["median"] == 5.0 and rp.likely(out, 1) == {"n": 0}
    old = s.older_prices({"run_date": "2026-12-23", "price_compare": {"items": []},
                          "pc": {"configs": [{"now": {"dram_as_of": "2026-10-30", "ssd_as_of": "2026-12-20"}}]}})
    assert [(o["price"], o["days_old"]) for o in old] == [("PC DRAM contract price", 54)], old
    print("corrections ok")


def test_ai_guard():
    """A reply with a number that is not in the data must be rejected; a clean reply must pass."""
    from mew import summarize as s
    data = {"x": 12.5, "y": [3, -40.2]}
    good = {"headline": "DRAM Amber", "summary": "Up 12.5% then -40.2%", "dram": "", "nand": "", "likely_scenario": "",
            "watch": [], "procurement": [], "caveats": ""}
    bad = dict(good, summary="Prices could rise 27.3% next quarter")
    assert not s.bad_numbers(good, s.numbers_in(data)), s.bad_numbers(good, s.numbers_in(data))
    assert s.bad_numbers(bad, s.numbers_in(data)) == ["27.3"] or "27.3" in s.bad_numbers(bad, s.numbers_in(data)), s.bad_numbers(bad, s.numbers_in(data))
    assert s.colour_words({"a": "DRAM is Green", "b": ["fine", "amber light"]}) == ["amber", "green"]
    assert s.colour_words({"a": "greenfield fabs, reduced output"}) == []
    print("AI number and colour guards ok")


def test_replay_rules():
    """Unfinished quarters are never outcomes; forecast-only quarters are flagged; the flat band is +/-3%."""
    import datetime as dt
    from mew import replay as rp
    hist = {"2026Q1": {"qoq": 10, "basis": "actual"}, "2026Q2": {"qoq": 5, "basis": "forecast"},
            "2026Q4": {"qoq": 12, "basis": "forecast"}}
    today = dt.date(2026, 12, 16)
    assert rp.window(hist, "2025Q4", 1, 1, today) == (10.0, "actual")
    assert rp.window(hist, "2025Q4", 1, 2, today) == (15.5, "forecast")
    assert rp.window(hist, "2026Q3", 1, 1, today) == (None, "unknown")
    assert (rp.outcome_class(2.9), rp.outcome_class(3), rp.outcome_class(-3)) == ("flat", "up", "down")
    print("replay rules ok")


def test_ai_loop(tmp):
    """Run main() with a fake Gemini: a reply naming a colour must be rejected, the next clean one accepted."""
    from mew import summarize as s
    site = os.path.join(tmp, "ai_site"); data = os.path.join(tmp, "ai_data")
    os.makedirs(site); shutil.copytree(os.path.join(ROOT, "data", "seed"), os.path.join(data, "seed"))
    run("mew.model", data, site)
    replies = iter([{"headline": "DRAM Green", "summary": "x", "dram": "x", "nand": "x", "likely_scenario": "x", "watch": [], "caveats": "x"},
                    {"headline": "Spot prices fall", "summary": "x", "dram": "x", "nand": "x", "likely_scenario": "x", "watch": [], "caveats": "x"}])
    s.gemini = lambda prompt, model: (next(replies), {"totalTokenCount": 10})
    s.SITE_DATA = site
    os.environ.update(MEW_DATA=data, GEMINI_API_KEY="test")
    import mew.common as c
    c.DATA = data
    try:
        s.main()
    finally:
        os.environ.pop("GEMINI_API_KEY", None)
    out = json.load(open(os.path.join(site, "summary.json")))
    assert out["source"] == "gemini" and out["text"]["headline"] == "Spot prices fall", out
    assert out["attempts"][0]["colour_words"] == ["green"] and out["text"]["states"].startswith("DRAM: "), out
    latest = json.load(open(os.path.join(site, "latest.json")))
    assert all(len(latest["readings"][p]["gate"]) == 3 for p in ("DRAM", "NAND")), latest["readings"]
    print("AI loop ok:", out["text"]["states"][:80])


if __name__ == "__main__":
    sys.path.insert(0, ROOT)
    test_parser()
    test_ai_guard()
    test_replay_rules()
    test_signals()
    test_corrections()
    with tempfile.TemporaryDirectory() as tmp:
        test_degraded(tmp)
        test_ai_loop(tmp)
    print("all offline tests passed")
