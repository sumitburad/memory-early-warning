"""Replay of the rules at every past quarter end, scored the way a buyer would judge them.

Point in time: at each quarter end the model sees only data published by then (filings by their filing date, monthly
revenue ten days after the month, prices as of their date). The thresholds were fixed before the replay and are never
fitted to it. The outcome is TrendForce's published quarterly contract price change. Quarters for which only
TrendForce's forecast was ever published are kept apart from realized ones, and quarters that have not ended are never
treated as known.

The question each call answers: will contract prices rise by 3% or more over the window? Red says yes, Green says no,
Amber (mixed signals) makes no call. Baselines on the same dates: "persistence" (yes if the quarter just ended rose
3% or more) and "spot only" (yes if the spot price rose over the last 13 weeks; spot history from archived price pages, 2015 on).
Besides TrendForce's published DRAM and NAND figures, PC-specific outcomes are measured from TrendForce's own price
prints: SO-DIMM contract prices (PC DRAM) and PC-client OEM SSD contract prices.
"""
import datetime as dt
import math

from .common import add_quarters, quarter_end, quarter_of

MIN_VALIDATED = 8                         # calls on the same quarters as the persistence rule, at least
UP = 3.0                                  # % over the window: at or above is a rise, at or below -UP a fall
ACTUAL = {"actual", "estimate", "derived", "measured"}
FIRST = "2015Q4"
WINDOWS = {"near": (1, 2), "far": (3, 4)}
CALL = {"Red": "rise", "Green": "no rise", "Amber": "mixed"}


def outcome_class(x):
    return None if x is None else "up" if x >= UP else "down" if x <= -UP else "flat"


def window(hist, q, a, b, today):
    """Cumulative change over quarters q+a..q+b and its basis: 'actual', 'forecast' (some quarter has only a published
    forecast) or 'unknown' (a quarter is missing or has not ended yet)."""
    f, basis = 1.0, "actual"
    for k in range(a, b + 1):
        t = add_quarters(q, k)
        x = hist.get(t)
        if x is None or quarter_end(t) >= today:
            return None, "unknown"
        f *= 1 + x["qoq"] / 100
        if x["basis"] not in ACTUAL:
            basis = "forecast"
    return round((f - 1) * 100, 1), basis


def pct(vals, p):
    s = sorted(vals)
    if not s:
        return None
    k = (len(s) - 1) * p
    lo, hi = math.floor(k), math.ceil(k)
    return round(s[lo] + (s[hi] - s[lo]) * (k - lo), 1)


def spot_call(series, T):
    """Spot-only rule: did the spot price rise over the 13 weeks to T? None if spot history does not reach back."""
    pts = [(d, v) for d, _, v in series if d <= T]
    if not pts:
        return None
    then = [(d, v) for d, v in pts if d <= T - dt.timedelta(days=91)]
    if not then or (T - pts[-1][0]).days > 21:
        return None
    return "rise" if pts[-1][1] > then[-1][1] else "no rise"


def _vintage(ind):
    filed = [ind[i].get("available") for i in ("mu_gm", "mu_dio", "mu_capex", "hyper_capex") if ind.get(i, {}).get("available")]
    rev = ind.get("nanya_rev", {}).get("as_of")
    spot = ind.get("spot_ddr4", {}).get("as_of")
    return {"filings_published_by": max(filed) if filed else None, "revenue_to": rev[:7] if rev else None,
            "spot_to": spot}


def run(hist, build_indicators, score, spot_for, today, targets=None, configs=None):
    """Ledger rows (one per target, quarter end and horizon) for each scoring configuration.
    targets maps an outcome series to the model product whose call it judges (e.g. "PC DRAM" -> "DRAM");
    configs maps a name to keyword arguments for score (weights, confirmation gate). Returns {config: ledger}."""
    targets = targets or {"DRAM": "DRAM", "NAND": "NAND"}
    configs = configs or {"main": {}}
    ledgers = {c: [] for c in configs}
    q = FIRST
    while quarter_end(q) < today:
        T = quarter_end(q)
        ind = build_indicators(T)
        vint = _vintage(ind)
        for cname, kw in configs.items():
            scored = {m: score(ind, m, **kw) for m in set(targets.values())}
            for target, model_p in targets.items():
                s = scored[model_p]
                h = hist.get(target, {})
                last = h.get(q)
                pers = None if last is None else ("rise" if last["qoq"] >= UP else "no rise")
                spot = spot_call(spot_for.get(model_p, []), T)
                for hz, (a, b) in WINDOWS.items():
                    val, basis = window(h, q, a, b, today)
                    state = s[hz]["state"]
                    call = CALL.get(state)
                    out = outcome_class(val)
                    rose = None if out is None else out == "up"

                    def hit(c):
                        return None if rose is None or c not in ("rise", "no rise") else (c == "rise") == rose
                    ledgers[cname].append({
                        "product": target, "horizon": hz, "forecast_date": T.isoformat(), "quarter": q,
                        "target": f"{add_quarters(q, a)}–{add_quarters(q, b)}",
                        "inputs": vint, "composite": s[hz]["composite"], "state": state, "model_call": call,
                        "persistence_call": pers, "spot_call": spot, "realized": val, "basis": basis, "outcome": out,
                        "model_hit": hit(call), "persistence_hit": hit(pers), "spot_hit": hit(spot),
                    })
        q = add_quarters(q, 1)
    return ledgers


def _rate(rows, key):
    xs = [r[key] for r in rows if r[key] is not None]
    return (round(sum(xs) / len(xs) * 100) if xs else None), len(xs)


def summarize(ledger):
    """Scores per product and horizon. The headline uses realized quarters only; the same figures including quarters
    with only a published forecast are given alongside."""
    out = {}
    for product in dict.fromkeys(r["product"] for r in ledger):
        out[product] = {}
        for hz, (a, b) in WINDOWS.items():
            rows = [r for r in ledger if r["product"] == product and r["horizon"] == hz]
            res = {}
            for label, ok in (("actual", {"actual"}), ("all_published", {"actual", "forecast"})):
                known = [r for r in rows if r["basis"] in ok]
                calls = [r for r in known if r["model_call"] in ("rise", "no rise")]
                rate, n = _rate(calls, "model_hit")
                prate, pn = _rate(calls, "persistence_hit")
                spot_rows = [r for r in calls if r["spot_hit"] is not None]
                srate, sn = _rate(spot_rows, "spot_hit")
                srate_model, _ = _rate(spot_rows, "model_hit")
                both = [r for r in calls if r["persistence_hit"] is not None]   # the same quarters for both rules
                matrix = {}
                for r in known:
                    st = r["state"] or "No call"
                    matrix.setdefault(st, {"up": 0, "flat": 0, "down": 0})[r["outcome"]] += 1
                res[label] = {
                    "windows": len(known), "independent_windows": math.ceil(len(known) / (b - a + 1)),
                    "calls": n, "coverage": round(n / len(known) * 100) if known else None,
                    "hit_rate": rate, "hits": sum(1 for x in calls if x["model_hit"]),
                    "persistence_hit_rate": prate, "persistence_calls": pn,
                    "persistence_hits": sum(1 for x in calls if x["persistence_hit"]),
                    "same_dates": {"calls": len(both), "hits": sum(1 for x in both if x["model_hit"]),
                                   "persistence_hits": sum(1 for x in both if x["persistence_hit"])},
                    "spot_only": {"calls": sn, "hit_rate": srate, "hits": sum(1 for x in spot_rows if x["spot_hit"]),
                                  "model_hit_rate_same_dates": srate_model},
                    "missed_increases": sum(1 for r in calls if r["model_call"] == "no rise" and r["outcome"] == "up"),
                    "false_alarms": sum(1 for r in calls if r["model_call"] == "rise" and r["outcome"] != "up"),
                    "rises": sum(1 for r in known if r["outcome"] == "up"),
                    "matrix": matrix,
                }
            # validated only if the rules were right more often than persistence on the very same calls
            s_ = res["actual"]["same_dates"]
            res["validated"] = s_["calls"] >= MIN_VALIDATED and s_["hits"] > s_["persistence_hits"]
            score = f"right {s_['hits']} of {s_['calls']} times, against {s_['persistence_hits']} for assuming the last quarter repeats"
            res["why"] = (f"Beat the persistence rule on the same realized quarters: {score}." if res["validated"] else
                          f"Only {s_['calls']} calls can be compared with the persistence rule on realized quarters; {MIN_VALIDATED} are needed."
                          if s_["calls"] < MIN_VALIDATED else
                          f"Did not beat assuming the last quarter repeats on the same realized quarters: {score}.")
            out[product][hz] = res
    return out


def likely(out, h):
    """Where contract prices stood h quarters on, against today's level: the outlook table's own row, so the note, the
    cards and the table always show the same figure."""
    r = next((x for x in out["rows"] if x["h"] == h), None)
    if not r or not r.get("n"):
        return {"n": 0}
    return {k: r.get(k) for k in ("n", "median", "p25", "p75", "quarter", "forecast_points")}


def turns(hist, ledger, product):
    """Turning points in the published quarterly changes and how many quarters ahead the near-term state warned.
    A downturn is a quarter that fell 3% or more after the last clear move was a rise of 3% or more; an upturn the
    reverse. A warning is Green before a downturn or Red before an upturn, held up to the quarter before the turn."""
    states = {r["quarter"]: r["state"] for r in ledger if r["product"] == product and r["horizon"] == "near"}
    h = hist[product]
    out, prev = [], None
    for q in sorted(h):
        c = outcome_class(h[q]["qoq"])
        if c == "flat":
            continue
        if prev and c != prev and add_quarters(q, -1) >= FIRST:
            kind = "downturn" if c == "down" else "upturn"
            want = "Green" if kind == "downturn" else "Red"
            lead, k = 0, 1
            while k <= 4 and states.get(add_quarters(q, -k)) == want:
                lead, k = k, k + 1
            out.append({"quarter": q, "type": kind, "change": h[q]["qoq"], "basis": h[q]["basis"],
                        "state_before": states.get(add_quarters(q, -1)), "lead_quarters": lead or None})
        prev = c
    return out


def outlook(hist, ledger, product, near_state, far_state, today, horizons=8):
    """Historical simulation: the paths contract prices actually took after past quarter ends whose readings matched
    today's (same near-term and quarters 3-4 states; if fewer than six such quarters, same near-term state only).
    Quarters with only a published forecast are used as published and counted; unfinished quarters are never used."""
    seen = {}
    for r in ledger:
        if r["product"] == product:
            seen.setdefault(r["quarter"], {})[r["horizon"]] = r["state"]
    both = [q for q, s in seen.items() if s.get("near") == near_state and s.get("far") == far_state] if near_state else []
    near = [q for q, s in seen.items() if s.get("near") == near_state] if near_state else []
    if len(both) >= 6:
        analogs, basis = both, "same states for both horizons"
    elif near:
        analogs, basis = near, "same near-term state"
    else:
        analogs, basis = sorted(seen), "all past quarter ends (no current state to match)"
    h = hist[product]

    def path(q):
        cum, pts = 1.0, []
        for k in range(1, horizons + 1):
            t = add_quarters(q, k)
            x = h.get(t)
            if x is None or quarter_end(t) >= today:
                break
            cum *= 1 + x["qoq"] / 100
            pts.append({"qoq": x["qoq"], "cum": round((cum - 1) * 100, 1), "forecast": x["basis"] not in ACTUAL})
        return pts

    def stats(qs):
        paths = {q: path(q) for q in qs}
        rows = []
        for k in range(1, horizons + 1):
            got = [p[k - 1] for p in paths.values() if len(p) >= k]
            if not got:
                rows.append({"h": k, "n": 0})
                continue
            cums, qoqs = [g["cum"] for g in got], [g["qoq"] for g in got]
            rows.append({"h": k, "n": len(got), "median": pct(cums, 0.5), "p25": pct(cums, 0.25), "p75": pct(cums, 0.75),
                         "p10": pct(cums, 0.1), "p90": pct(cums, 0.9), "qoq_median": pct(qoqs, 0.5),
                         "rise_share": round(sum(1 for x in qoqs if x >= UP) / len(qoqs) * 100),
                         "forecast_points": sum(1 for g in got if g["forecast"])})
        return rows, paths

    rows, paths = stats(sorted(analogs))
    base, _ = stats(sorted(seen))
    start = quarter_of(today)
    for r, b in zip(rows, base):
        r["quarter"] = add_quarters(start, r["h"])
        r["all_quarters_median"] = b.get("median")
    return {"analogs": sorted(analogs), "match": basis, "rows": rows,
            "paths": [{"from": q, "cum": [p["cum"] for p in v]} for q, v in sorted(paths.items()) if v]}
