"""Weekly written summary. The only AI step: Gemini sees the aggregated numbers (a few kilobytes), never the raw data.

Every number in the reply must already be in those aggregated numbers. If it is not, the reply is rejected and a
plain template summary is published instead, so a bad week can never put an invented figure on the page.
"""
import datetime as dt
import json
import os
import re
import sys
import time

import requests

from .common import SITE_DATA, path, read_json, write_json

FIELDS = ["headline", "summary", "dram", "nand", "likely_scenario", "watch", "procurement", "caveats"]
ACTION = {"Red": "buy ahead and lock in allocation", "Amber": "stagger purchases and hedge",
          "Green": "delay non-urgent buys, use spot, and avoid long-term price floors"}


def compact(latest):
    """The aggregated numbers the AI may use, and nothing else."""
    prods = {}
    names = {i["id"]: i["name"] for i in latest["indicators"]}
    for p, r in latest["products"].items():
        prods[p] = {
            hz: {k: r[hz].get(k) for k in ("horizon", "composite", "state", "raw_state", "pending", "confidence", "agreement")}
            | {"likely_range_from_past_quarters_in_this_state": r[hz].get("likely"),
               "backtest_hit_rate_pct": latest["backtest"][p][hz]["hit_rate"],
               "backtest_naive_hit_rate_pct": latest["backtest"][p][hz]["persistence_hit_rate"],
               "backtest_calls": latest["backtest"][p][hz]["calls"],
               "backtest_hit_rate_on_published_actuals_only_pct": latest["backtest"][p][hz].get("hit_rate_on_actuals"),
               "backtest_calls_on_published_actuals_only": latest["backtest"][p][hz].get("calls_on_actuals")}
            for hz in ("near", "far")}
        prods[p]["groups"] = {latest["method"]["group_names"][g]: {"vote": v["vote"], "strongest_indicator": names.get(v["driver"])}
                              for g, v in r["groups"].items()}
        prods[p]["suggested_action_near_term"] = ACTION.get(r["near"]["state"])
        prods[p]["recent_contract_price_change_pct_by_quarter"] = [r[:2] for r in latest["contract_history"][p][-4:]]
    inds = []
    for i in latest["indicators"]:
        h = [v for _, v in i["history"]]
        prev = h[-5] if len(h) >= 5 else None
        inds.append({"name": i["name"], "products": i["products"],
                     "group": latest["method"]["group_names"][i["group"]], "latest": i["latest"], "unit": i["unit"],
                     "as_of": i["as_of"], "z_vs_trailing_8": i["z"], "vote": i["vote"], "stale": i.get("stale"),
                     "change_vs_4_readings_ago_pct": round((h[-1] / prev - 1) * 100, 1) if prev not in (None, 0) and h else None})
    failed = [k for k, v in latest.get("fetch", {}).items() if isinstance(v, dict) and not v.get("ok")]
    names = {"dram_spot": "TrendForce DRAM price board", "dram_contract": "TrendForce DRAM contract board",
             "wafer_spot": "TrendForce NAND price board", "taiwan_2408": "Nanya monthly revenue",
             "taiwan_8299": "Phison monthly revenue", "equity_MU": "Micron share price",
             "equity_000660.KS": "SK hynix share price", "equity_^SOX": "chip share index"}
    sec = [k[6:] for k in failed if k.startswith("edgar_")]
    failed = [names.get(k, k) for k in failed if not k.startswith("edgar_")] + (["SEC filings for " + ", ".join(sec)] if sec else [])
    return {"run_date": latest["run_date"], "products": prods, "indicators": inds, "state_changes_since_last_week": latest["changes"],
            "data_this_pipeline_could_not_fetch_this_week": failed,
            "method": "Votes from each indicator vs its trailing 8 readings (|z| >= 0.5); strongest member per group; "
                      "near = average of market tightness and corroboration; quarters 3-4 = average of market tightness, demand and capacity; "
                      "Red above 0.4, Green below -0.1; no call with fewer than two groups holding current data; "
                      "a colour change shows after two weekly runs agree."}


PROMPT = """You write the weekly note for a public memory-price early-warning dashboard read by PC and notebook procurement and finance teams.

DATA (the only facts you may use) is below. It was computed by deterministic code from public data.
Rules:
- Use only DATA. Do not add events, causes, company news, forecasts or numbers that are not in DATA.
- Every number you write must appear in DATA (you may round it to one decimal place). Write horizons in words ("the next one to two quarters", "quarters three and four").
- "Red" means strong upward cost pressure, "Amber" rising but moderating or mixed, "Green" flat to down. Say which way each state points for buyers.
- A null state means no call: fewer than two signal groups had current data. Say so plainly and do not guess a direction.
- likely_scenario: for each product and horizon, state the likely range from past quarters in the same state (median, middle half, number of quarters) and say plainly it is what happened after similar readings in the past, not a promise. If the number of quarters is under 5, say the evidence is thin.
- watch: the 3 indicators whose change would most likely flip a state, each written as "<indicator name>: <latest value> <unit> (<as_of>), <why it matters in a few words>".
- procurement: one line per product using suggested_action_near_term.
- caveats: one or two sentences on data gaps, failed sources, pending state changes or thin backtests in DATA. Data this pipeline could not fetch is a gap in this dashboard's inputs, not news about the companies: write "could not be fetched", never that a company failed to report.
- Plain English, no hype, no investment advice, no mention of any company's internal views.
Return one JSON object with string fields headline (max 20 words), summary (3 sentences), dram (2-3 sentences), nand (2-3 sentences), likely_scenario (2-4 sentences), caveats, and list-of-string fields watch and procurement.

DATA:
"""


def numbers_in(obj, out=None):
    out = set() if out is None else out
    if isinstance(obj, dict):
        for v in obj.values():
            numbers_in(v, out)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            numbers_in(v, out)
    elif isinstance(obj, bool) or obj is None:
        pass
    elif isinstance(obj, (int, float)):
        for x in (obj, abs(obj)):
            out.add(f"{x:g}")
            out.add(f"{round(x, 1):g}")
            out.add(f"{round(x):g}")
    elif isinstance(obj, str):
        for m in re.findall(r"\d+(?:\.\d+)?", obj):
            out.add(f"{float(m):g}")
    return out


def bad_numbers(reply, allowed):
    text = " ".join(" ".join(v) if isinstance(v, list) else str(v) for v in reply.values())
    text = re.sub(r"\b(?:19|20)\d{2}\b|\bQ[1-4]\b|\b[1-4]Q\d{2}\b|\b(?:LP)?DDR\d\b|\bHBM\d\w*\b", " ", text)
    found = {f"{float(m):g}" for m in re.findall(r"\d+(?:\.\d+)?", text)}
    return sorted(n for n in found if n not in allowed and not (float(n).is_integer() and float(n) <= 12))


def gemini(prompt, model):
    key = os.environ["GEMINI_API_KEY"]
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2}}
    for wait in (15, 45, None):
        r = requests.post(url, headers={"x-goog-api-key": key}, json=body, timeout=120)
        if r.status_code in (429, 500, 502, 503, 504) and wait:
            time.sleep(wait)
            continue
        r.raise_for_status()
        j = r.json()
        c = j.get("candidates") or []
        if not c or c[0].get("finishReason") not in ("STOP", None):
            raise RuntimeError("model did not finish normally")
        text = "".join(p.get("text", "") for p in c[0]["content"]["parts"] if not p.get("thought"))
        reply = json.loads(text)
        if isinstance(reply, list) and len(reply) == 1:
            reply = reply[0]
        return reply, j.get("usageMetadata", {})
    raise RuntimeError("Gemini stayed busy")


def template(data):
    """Plain sentences built from the numbers; used when no AI reply passes the checks."""
    def line(p):
        r = data["products"][p]
        n, f = r["near"], r["far"]
        if not n["state"] and not f["state"]:
            return f"{p}: no call this week; too few signal groups have current data."
        return (f"{p}: {n['state'] or 'no call'} for the next one to two quarters (composite {n['composite']}, {n['confidence'].lower()} confidence) "
                f"and {f['state'] or 'no call'} for quarters three and four (composite {f['composite']}).")
    def likely(p, hz):
        l = data["products"][p][hz]["likely_range_from_past_quarters_in_this_state"] or {}
        if not l.get("n"):
            return f"{p} {hz}: no past quarters in this state to compare with."
        return (f"{p} {'next one to two quarters' if hz == 'near' else 'quarters three and four'}: after past quarters in the same state, "
                f"contract prices moved a median of {l['median']}% (middle half {l['p25']}% to {l['p75']}%, {l['n']} quarters).")
    states = {p: data["products"][p]["near"]["state"] or "no call" for p in data["products"]}
    return {
        "headline": f"DRAM {states.get('DRAM')}, NAND {states.get('NAND')} for the next one to two quarters",
        "summary": " ".join(line(p) for p in data["products"]),
        "dram": line("DRAM"), "nand": line("NAND"),
        "likely_scenario": " ".join(likely(p, hz) for p in data["products"] for hz in ("near", "far")),
        "watch": [f"{i['name']}: {i['latest']} {i['unit']}" for i in sorted(
            [i for i in data["indicators"] if i["z_vs_trailing_8"] is not None], key=lambda i: -abs(i["z_vs_trailing_8"]))[:3]],
        "procurement": [f"{p}: {data['products'][p]['suggested_action_near_term']}." for p in data["products"]],
        "caveats": ("Could not be fetched this week: " + "; ".join(data["data_this_pipeline_could_not_fetch_this_week"]) + "."
                    if data["data_this_pipeline_could_not_fetch_this_week"] else "All sources refreshed this week."),
    }


def main():
    latest = read_json(f"{SITE_DATA}/latest.json")
    data = compact(latest)
    write_json(path("history", "ai_input.json"), data)
    allowed = numbers_in(data)
    out = {"generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "run_date": data["run_date"],
           "input_bytes": len(json.dumps(data))}
    reply, note = None, None
    if os.getenv("GEMINI_API_KEY"):
        prompt = PROMPT + json.dumps(data, ensure_ascii=False)
        models = [m for m in (os.getenv("GEMINI_MODEL") or "gemini-3.6-flash", os.getenv("GEMINI_BACKUP_MODEL") or "gemini-3.1-flash-lite") if m]
        for attempt in range(2):
            for model in dict.fromkeys(models):
                try:
                    cand, usage = gemini(prompt, model)
                    missing = [k for k in FIELDS if k not in cand]
                    wrong = bad_numbers({k: cand.get(k, "") for k in FIELDS}, allowed)
                    out.setdefault("attempts", []).append({"model": model, "tokens": usage.get("totalTokenCount"),
                                                           "missing_fields": missing, "numbers_not_in_data": wrong})
                    if not missing and not wrong:
                        reply, out["model"], out["tokens"] = cand, model, usage.get("totalTokenCount")
                        break
                    prompt += ("\n\nYour previous answer was rejected. " + (f"Missing fields: {missing}. " if missing else "")
                               + (f"These numbers are not in DATA: {wrong}. Remove them or use DATA's figures." if wrong else ""))
                except Exception as e:  # noqa: BLE001
                    out.setdefault("attempts", []).append({"model": model, "error": str(e)[:200]})
            if reply:
                break
        if not reply:
            note = "The AI reply did not pass the number check, so this week's note is the plain template."
    else:
        note = "No GEMINI_API_KEY secret is set, so this week's note is the plain template."
    out["source"] = "gemini" if reply else "template"
    out["note"] = note
    out["text"] = {k: (reply or template(data)).get(k) for k in FIELDS}
    write_json(f"{SITE_DATA}/summary.json", out)
    print(json.dumps({k: v for k, v in out.items() if k != "text"}, indent=1))
    print(out["text"]["headline"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
