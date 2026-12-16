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
        # only one signal group has data, so there must be no call rather than a colour
        assert all(v[h]["state"] is None for v in latest["products"].values() for h in ("near", "far")), latest["products"]
        assert summary["source"] == "rules" and "no call" in summary["text"]["states"], summary["text"]
        assert "no call this week" in summary["text"]["likely_scenario"], summary["text"]
        rows = [r for sec in latest["signal_sections"] for r in sec["rows"]]
        assert len(rows) == 28 and all(r["sources"] and all(u.startswith("https://") for _, u in r["sources"]) for r in rows if r["kind"] != "outcome"), rows
        assert {r["kind"] for r in rows} >= {"scored", "placeholder", "manual", "outcome", "context"}, {r["kind"] for r in rows}
        print(name, "ok:", {p: (v["near"]["state"], v["far"]["state"]) for p, v in latest["products"].items()},
              "| indicators voting:", sum(1 for i in latest["indicators"] if i.get("vote")))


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
    with tempfile.TemporaryDirectory() as tmp:
        test_degraded(tmp)
        test_ai_loop(tmp)
    print("all offline tests passed")
