"""Per-product readings, the buyer's decision gate and the rule-based note. Fixed rules, no AI.

Each product gets three separate readings, so a cooling price trend is not mistaken for cheap or available supply:
1. Price level against contract (matched where a public series exists),
2. Sustained momentum (spot change over 4 and 13 weeks; "sustained" means both point the same way),
3. Supply and availability (supplier inventory, published supply plans; allocation to HBM/servers has no free data).

The decision gate turns these into the three questions a buyer has to answer. Quotes, allocations and build plans
are internal: the public page states the rule and the public evidence, and leaves the internal check to the buyer.
"""
import datetime as dt

from . import series as S
from .common import add_quarters, path, quarter_of, read_csv

ACTUAL = {"actual", "estimate", "derived"}


def published_forecasts():
    out = []
    for r in read_csv(path("seed", "published_forecasts.csv")):
        lo, hi = r.get("low_pct"), r.get("high_pct")
        out.append({"product": r["product"], "segment": r["segment"], "quarter": r["quarter"],
                    "low": float(lo) if lo not in (None, "") else None, "high": float(hi) if hi not in (None, "") else None,
                    "published": r["published"], "source": r["source_name"], "url": r["source_url"], "note": r.get("note") or ""})
    return out


def _pc(x):
    return "0%" if x == 0 else f"{x:+.0f}%"


def _range(f):
    if f["low"] is None:
        return f["note"] or "no figure"
    return f"{_pc(f['low'])} to {_pc(f['high'])}"


def next_forecast(pubs, product, today, segment_hint=("Conventional", "NAND")):
    """The broad-market published forecast for the first quarter after the current one."""
    q = add_quarters(quarter_of(today), 1)
    rows = [f for f in pubs if f["product"] == product and f["quarter"] == q and f["low"] is not None
            and f["segment"].startswith(segment_hint)]
    return rows[0] if rows else None


def _board_item(board, item):
    rows = [r for r in read_csv(path("boards", board + ".csv")) if r["item"].replace(" ", "").upper() == item.replace(" ", "").upper()]
    by = {}
    for r in rows:
        by[r["as_of"][:10]] = r
    return [by[d] for d in sorted(by)]


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def momentum(series):
    """Spot change over the last 4 and 13 weeks from a [(date, available, value)] series."""
    if not series:
        return None
    d0, _, v0 = series[-1]

    def back(days):
        prior = [(d, v) for d, _, v in series if d <= d0 - dt.timedelta(days=days)]
        return prior[-1] if prior else None
    w4, w13 = back(28), back(91)
    c4 = round((v0 / w4[1] - 1) * 100, 1) if w4 else None
    c13 = round((v0 / w13[1] - 1) * 100, 1) if w13 else None
    if c4 is None or c13 is None:
        word = "too little history"
    elif c4 < 0 and c13 < 0:
        word = "cooling"
    elif c4 > 0 and c13 > 0:
        word = "firming"
    else:
        word = "mixed"
    return {"as_of": d0.isoformat(), "value": v0, "chg4": c4, "chg13": c13, "word": word}


def _pressure_from_vote(v):
    return {1: "up", -1: "down", 0: "neutral"}.get(v, "unknown")


def build(ind, result, pubs, today, fiscal_label):
    """Readings, decision gate and conflicts per product."""
    out = {}
    spot = {"DRAM": [("DDR4 8Gb", ind["spot_ddr4"]), ("DDR5 16Gb", ind["spot_ddr5"])], "NAND": [("512Gb TLC wafer", ind["spot_wafer"])]}
    for product in ("DRAM", "NAND"):
        nf = next_forecast(pubs, product, today)
        # 1. price level against contract
        level_lines, level_p = [], "unknown"
        if product == "DRAM":
            so = _board_item("dram_contract", "DDR5 8GB SO-DIMM")
            if so:
                last = so[-1]
                chg = _num(last.get("change_pct"))
                level_lines.append(f"PC module contract (DDR5 8GB SO-DIMM): ${_num(last['avg']):,.2f} at the {last['as_of'][:10]} print"
                                   + (f", {chg:+.1f}% on the previous print." if chg is not None else "."))
                if chg is not None:
                    level_p = "up" if chg > 0 else "down" if chg < 0 else "neutral"
            for iid, label in (("inv_ddr5", "DDR5"), ("inv_ddr4", "DDR4")):
                iv = ind.get(iid) or {}
                if iv.get("latest") is not None:
                    level_lines.append(f"{label} chips against the module they go into: {iv['latest']:.2f}x at the {iv['as_of']} module print"
                                       + (" (inverted: the chips cost more than the module)." if iv["latest"] >= 1 else "."))
            sp = ind["spread_ddr4"]
            if sp["latest"] is not None:
                level_lines.append(f"DDR4 8Gb spot sat {sp['latest']:+.0f}% against the latest published contract price "
                                   f"in the week of {sp['as_of']} (legacy chip; there is no free DDR5 chip contract price).")
                if level_p == "unknown":
                    level_p = "up" if sp["latest"] > 0 else "down"
        else:
            parts, chg = [], None
            for name, sid in (("512GB", "ssd_512_contract"), ("1TB", "ssd_1tb_contract")):
                h = [x for x in S.history(sid) if x[0] <= today]
                if not h:
                    continue
                c = round((h[-1][2] / h[-2][2] - 1) * 100, 1) if len(h) > 1 else None
                chg = c if chg is None else chg
                parts.append(f"{name} ${h[-1][2]:,.2f} at the {h[-1][0].isoformat()} print"
                             + (f", {c:+.1f}% on the previous quarter's" if c is not None else ""))
            if parts:
                level_lines.append("Client SSD contract (PC-client OEM, TLC PCIe value grade): " + "; ".join(parts) + ".")
            if chg is not None:
                level_p = "up" if chg > 0 else "down" if chg < 0 else "neutral"
        # 2. sustained momentum
        mom_lines, words = [], []
        for name, rec in spot[product]:
            m = momentum(rec.get("series"))
            if not m:
                continue
            words.append(m["word"])
            if m["word"] == "too little history":
                mom_lines.append(f"{name} spot: ${m['value']:,.2f} on {m['as_of']}; too little history for a 4- and 13-week change.")
            else:
                mom_lines.append(f"{name} spot: {m['chg4']:+.1f}% over 4 weeks and {m['chg13']:+.1f}% over 13 weeks ({m['word']}).")
        main_word = next((w for w in words if w != "too little history"), "too little history")
        mom_p = {"cooling": "down", "firming": "up", "mixed": "neutral"}.get(main_word, "unknown")
        # 3. supply and availability
        inv = ind["mu_dio"]
        sup_lines = []
        if inv["latest"] is not None:
            lab = fiscal_label(inv["as_of"])
            pos = ("above" if (inv["z"] or 0) >= 0.5 else "below" if (inv["z"] or 0) <= -0.5 else "within the range of")
            sup_lines.append(f"Micron inventory: {inv['latest']:.0f} days ({lab}), {pos} its last 8 quarters.")
        hb = ind.get("hbm_shift") or {}
        if product == "DRAM" and hb.get("latest") is not None:
            sup_lines.append(f"HBM's share of DRAM wafers is expected to rise about {hb['latest']:.0f} points over the next year "
                             f"(public estimate, {hb['as_of']}), leaving fewer wafers for PC and other standard DRAM.")
        else:
            sup_lines.append("Allocation of wafers to servers versus PCs: no free data (TrendForce, paid).")
        sup_p = _pressure_from_vote(inv["vote"]) if inv["vote"] is not None else "unknown"
        if nf:
            pub_line = f"Published forecast for Q{nf['quarter'][-1]} {nf['quarter'][:4]}: {nf['segment']} contract prices {_range(nf)} ({nf['source']}, {nf['published']})."
        else:
            pub_line = "No published contract forecast for next quarter is on file."
        # decision gate
        gate = [{"rule": "Protect committed builds",
                 "test": "Does confirmed supply cover committed builds through your replenishment lead time?",
                 "status": "Check internally",
                 "evidence": pub_line + (" Rising published prices make shortfalls costlier." if nf and nf["low"] is not None and (nf["low"] + nf["high"]) / 2 >= 3 else "")}]
        if level_p in ("up", "down", "neutral") and level_lines and ("SO-DIMM" in level_lines[0] or "Client SSD contract" in level_lines[0]):
            soft = level_p == "down"
            gate.append({"rule": "Re-quote flexible volumes", "test": "Are matched contract quotes softening?",
                         "status": "Yes" if soft else ("Watch" if mom_p == "down" else "Not yet"),
                         "evidence": level_lines[0] + (" Spot is cooling, so ask for fresh quotes." if mom_p == "down" and not soft else "")})
        else:
            gate.append({"rule": "Re-quote flexible volumes", "test": "Are matched contract quotes softening?",
                         "status": "Watch" if mom_p == "down" else "Unknown",
                         "evidence": ("No public matched contract series. " + (mom_lines[0] if mom_lines else ""))})
        if product == "DRAM" and ind["spread_ddr4"]["latest"] is not None:
            above = ind["spread_ddr4"]["latest"] > 0
            gate.append({"rule": "Use spot only for qualified parts", "test": "Do landed cost and delivery beat the contract option?",
                         "status": "No" if above else "Check",
                         "evidence": (f"Spot was {ind['spread_ddr4']['latest']:+.0f}% against the latest published contract price (DDR4 8Gb)."
                                      + (" Spot is the dearer option." if above else " Check qualification, landed cost and delivery."))})
        else:
            gate.append({"rule": "Use spot only for qualified parts", "test": "Do landed cost and delivery beat the contract option?",
                         "status": "Compare quotes", "evidence": "No free NAND wafer contract price to compare with wafer spot."})
        # conflicts
        conflicts = []
        for hz in ("near", "far"):
            votes = [result[product]["groups"][g]["vote"] for g in result[product][hz]["groups_used"]]
            if 1 in votes and -1 in votes:
                conflicts.append(f"{hz}: signal groups point in opposite directions")
        st = result[product]["near"]["state"]
        if nf and nf["low"] is not None:
            mid = (nf["low"] + nf["high"]) / 2
            if mid >= 3 and st == "Green":
                conflicts.append(f"near: the model reads easing while the published forecast for {nf['quarter']} rises")
            if mid <= -3 and st == "Red":
                conflicts.append(f"near: the model reads upward pressure while the published forecast for {nf['quarter']} falls")
        out[product] = {
            "level": {"lines": level_lines, "pressure": level_p},
            "momentum": {"lines": mom_lines, "pressure": mom_p, "word": main_word},
            "supply": {"lines": sup_lines, "pressure": sup_p},
            "published": pub_line, "next_forecast": nf, "gate": gate, "conflicts": conflicts,
        }
    return out


def rule_note(readings):
    """The note in fixed words, used whenever the evidence conflicts (and as the fallback)."""
    clauses, lines = [], {}
    for product, r in readings.items():
        nf, m = r["next_forecast"], r["momentum"]["word"]
        quotes = "client SSD quotes" if product == "NAND" else "PC DRAM module quotes"
        pub = None if not nf or nf["low"] is None else ("rising" if (nf["low"] + nf["high"]) / 2 >= 3 else
                                                         "falling" if (nf["low"] + nf["high"]) / 2 <= -3 else "flat")
        if m == "cooling" and pub == "rising":
            c = f"{product} spot is cooling; near-term contract and allocation risk remains"
        elif m == "cooling":
            c = f"{product} is showing earlier easing; confirm pass-through in {quotes}"
        elif m == "firming" and pub in ("flat", "falling"):
            c = f"{product} spot is firming against softer published guidance; watch for a turn back up"
        elif m == "firming":
            c = f"{product} spot and published guidance both point up; protect committed builds"
        elif m == "mixed":
            c = f"{product} signals are mixed; follow matched contract quotes"
        else:
            c = f"{product} spot has too little history for a trend; follow matched contract quotes"
        clauses.append(c)
        lines[product] = " ".join([c + "."] + r["momentum"]["lines"][:1] + [r["published"]])
    return {"headline": ". ".join(clauses) + ".", "lines": lines}
