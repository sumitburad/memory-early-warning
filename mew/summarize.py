"""Weekly written note. Fixed rules first; Gemini only when the evidence does not conflict.

Whenever signal groups disagree, or the model reads the opposite way to the latest published forecast for next
quarter, the note is written by fixed rules (mew.readings.rule_note) and no AI is called. Otherwise Gemini sees the
aggregated numbers (a few kilobytes), never the raw data, and every number in its reply must already be in them; a
reply that adds a number or names a colour is rejected and the rule-based note is published instead. Buying advice
is never written by the AI: the decision gate on the page comes from fixed rules.
"""
import datetime as dt
import json
import os
import re
import sys
import time

import requests

from .common import SITE_DATA, path, read_json, write_json
from .catalog import fmt_value
from .readings import rule_note

FIELDS = ["headline", "summary", "dram", "nand", "likely_scenario", "watch", "caveats"]  # written by the AI
MEANING = {"Red": "upward cost pressure", "Amber": "mixed signals", "Green": "easing: flat to down"}
COLOUR = re.compile(r"\b(red|amber|green)\b", re.I)
HZ = {"near": "the next one to two quarters", "far": "quarters three and four"}


OLD_DAYS = 14


def older_prices(latest):
    """Prices in use that were last published more than OLD_DAYS before this run (reading a page is not a new price)."""
    run = dt.date.fromisoformat(latest["run_date"])
    dates = {}
    now = next((c["now"] for c in (latest.get("pc") or {}).get("configs", []) if c.get("now")), None)
    if now:
        dates["PC DRAM contract price"] = now["dram_as_of"]
        dates["client SSD contract price"] = now["ssd_as_of"]
    for i in (latest.get("price_compare") or {}).get("items", []):
        if i["id"] == "ddr4" and i["contract"]:
            dates["DDR4 8Gb chip contract price"] = i["contract"][-1][0]
        if i["spot"]:
            dates[i["name"] + " spot price"] = i["spot"][-1][0]
    out = [{"price": k, "last_published": d, "days_old": (run - dt.date.fromisoformat(d)).days} for k, d in dates.items()]
    return [o for o in out if o["days_old"] > OLD_DAYS]


def compact(latest):
    """The aggregated numbers the AI may use, and nothing else."""
    bt = latest["backtest"]
    groups = latest["method"]["group_names"]
    prods = {}
    for p, r in latest["products"].items():
        prods[p] = {}
        for hz in ("near", "far"):
            x, a = r[hz], bt[p][hz]["actual"]
            prods[p][hz] = {
                "horizon": HZ[hz], "state": x["state"], "meaning": MEANING.get(x["state"], "no call"), "pending": x["pending"],
                "composite": x["composite"], "signal_agreement": x["confidence"], "agreement_pct": x["agreement"],
                "validated_in_replay": x["validated"], "validation_note": x["validation"],
                "where_prices_stood_after_past_quarters_with_the_same_readings_vs_start_pct": x["likely"],
                "replay_calls_realized": a["calls"], "replay_hit_rate_pct": a["hit_rate"],
                "same_quarters_as_persistence_rule": a["same_dates"],
                "missed_increases": a["missed_increases"], "false_alarms": a["false_alarms"],
                "held_at_amber_by_confirmation": x.get("held"),
            }
        prods[p]["groups"] = {groups[g]: {"vote": v["vote"], **v["tally"]} for g, v in r["groups"].items()}
        rd = latest["readings"][p]
        prods[p]["readings"] = {"price_level": rd["level"]["lines"], "momentum": rd["momentum"]["lines"],
                                "supply": rd["supply"]["lines"], "published_forecast": rd["published"]}
        prods[p]["decision_gate"] = [{"rule": g["rule"], "status": g["status"]} for g in rd["gate"]]
        prods[p]["conflicts"] = rd["conflicts"]
    inds = []
    for i in latest["indicators"]:
        hist = [v for _, v in i["history"]]
        scored = i["group"] in groups
        inds.append({"name": i["name"], "products": i["products"], "counts_toward_score": scored,
                     "group": groups.get(i["group"], "context only"), "latest": i["latest"], "unit": i["unit"],
                     "as_of": i.get("as_of_label") or i["as_of"], "display": fmt_value(i["latest"], i["unit"]) if i["latest"] is not None else None,
                     "z_vs_trailing_8": i["z"], "vote": i["vote"], "rule": i.get("rule"), "band": i.get("band"),
                     "change_vs_4_readings_ago": round(hist[-1] - hist[-5], 2) if len(hist) >= 5 else None})
    names = {"dram_spot": "TrendForce DRAM price board", "dram_contract": "TrendForce DRAM contract board",
             "wafer_spot": "TrendForce NAND price board", "taiwan_2408": "Nanya monthly revenue",
             "taiwan_8299": "Phison monthly revenue", "official_2408": "Nanya revenue cross-check (TWSE)",
             "official_8299": "Phison revenue cross-check (TPEx)", "equity_MU": "Micron share price",
             "equity_000660.KS": "SK hynix share price", "equity_^SOX": "chip share index", "equity_BZ=F": "Brent crude price",
             "taiwan_2382": "Quanta monthly revenue", "taiwan_2324": "Compal monthly revenue", "taiwan_3231": "Wistron monthly revenue",
             "taiwan_2356": "Inventec monthly revenue", "official_2382": "Quanta revenue cross-check (TWSE)",
             "official_2324": "Compal revenue cross-check (TWSE)", "official_3231": "Wistron revenue cross-check (TWSE)",
             "official_2356": "Inventec revenue cross-check (TWSE)"}
    raw = [k for k, v in latest.get("fetch", {}).items() if isinstance(v, dict) and not v.get("ok")]
    sec = [k[6:] for k in raw if k.startswith("edgar_")]
    failed = [names.get(k, k) for k in raw if not k.startswith("edgar_")] + (["SEC filings for " + ", ".join(sec)] if sec else [])
    pcl = latest.get("pc") or {}
    pc_cost = []
    for c in pcl.get("configs", []):
        if c.get("now"):
            nxt = (c.get("plan") or [{}])[0]
            pc_cost.append({"configuration": c["name"] + " (" + c["spec"] + ")", "memory_and_storage_usd": c["now"]["total"],
                            "change_vs_12_months_pct": c.get("vs_12m"), "next_quarter_planning_middle_usd": nxt.get("mid"),
                            "next_quarter_planning_high_usd": nxt.get("high")})
    return {"run_date": latest["run_date"], "products": prods, "indicators": inds,
            "pc_cost_per_notebook_public_prices": pc_cost,
            "alerts_this_week": [t["title"] for t in latest.get("triggers", []) if t.get("fired")],
            "state_changes_since_last_week": latest.get("changes", []),
            "data_this_pipeline_could_not_fetch_this_week": failed,
            "older_prices_in_use": older_prices(latest),
            "method": "Price signals vote on fixed bands, slower signals against their own last 8 quarters; groups vote by "
                      "majority; next 1-2 quarters from market tightness and supplier inventory, held at Amber when company "
                      "revenue and margins point the other way; quarters 3-4 add AI demand; Red above 0.4, Green below -0.1, "
                      "Amber between (mixed); replayed at every quarter end since 2016 with data published by then, scored "
                      "on realized quarters against the persistence rule."}


PROMPT = """You write the weekly note for a public memory-price early-warning dashboard read by PC and notebook procurement and finance teams.

DATA (the only facts you may use) is below. It was computed by fixed rules from public data.
The page already shows each product's colour state, its meaning, whether that horizon was validated in the replay, and a rule-based decision gate. Your job is the analysis around them.
Rules:
- Use only DATA. Do not add events, causes, company news, forecasts or numbers that are not in DATA.
- Every number you write must appear in DATA (you may round it to one decimal place). Write every percentage with a % sign.
- Never write the words Red, Amber or Green. Describe direction with each horizon's meaning, word for word, and name the horizon.
- If validated_in_replay is false for a horizon, say the call for that horizon is not validated and treat it as a planning scenario.
- Never advise buying, delaying, stockpiling or using spot. Do not restate the decision gate.
- Keep price level, momentum and supply separate: cooling momentum is not cheap or available supply.
- If held_at_amber_by_confirmation is set for a horizon, say the leading signals read one way but company revenue and margins point the other way, so that horizon shows mixed signals.
- In summary, give the mainstream notebook's memory and storage cost from pc_cost_per_notebook_public_prices once, called a public-price benchmark, not a quote.
- Do not say anything shifted or changed from earlier weeks unless state_changes_since_last_week in DATA shows it.
- summary: two or three sentences on what drives this week's reading, by signal group.
- dram and nand: two or three sentences each on price level, momentum and supply, and the published forecast.
- likely_scenario: for each product, where contract prices stood at the end of the horizon after past quarters with the same readings, against the level they started from (median, middle half, number of quarters), said plainly to be history, not a promise; say the evidence is thin if fewer than 5 quarters.
- watch: the 3 indicators (counts_toward_score true) whose change would most likely flip a state, each written as "<indicator name>: <latest value> <unit> (<as_of>), <why it matters in a few words>".
- caveats: one or two sentences on validation, pending state changes, data gaps and the dates in older_prices_in_use. Data this pipeline could not fetch is a gap in this dashboard's inputs, never news about a company.
- headline: what this week's signals show, in at most 14 words, like a news headline.
Return one JSON object with string fields headline, summary, dram, nand, likely_scenario, caveats, and the list-of-strings field watch.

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


def states_line(latest):
    """The colour states in fixed words, so the note can never misstate them."""
    def one(x, label):
        if not x["state"]:
            return f"no call for {label}"
        return f"{x['state']} for {label} ({MEANING[x['state']]}{'' if x['validated'] else '; not validated'})"
    return " ".join(f"{p}: {one(r['near'], HZ['near'])}; {one(r['far'], HZ['far'])}." for p, r in latest["products"].items())


def colour_words(reply):
    text = " ".join(" ".join(map(str, v)) if isinstance(v, list) else str(v) for v in reply.values())
    return sorted({m.lower() for m in COLOUR.findall(text)})


def rules_text(latest, data):
    """The full note in fixed words."""
    rn = rule_note(latest["readings"])
    def likely(p, hz):
        x = latest["products"][p][hz]
        if not x["state"]:
            return f"{p}, {HZ[hz]}: no call this week."
        l = x["likely"] or {}
        tag = "" if x["validated"] else " Not validated: treat as a planning scenario."
        if not l.get("n"):
            return f"{p}, {HZ[hz]}: no past quarters with these readings to compare with.{tag}"
        thin = " The evidence is thin." if l["n"] < 5 else ""
        return (f"{p}, {HZ[hz]}: after {l['n']} past quarters with the same readings, contract prices ended the period a median "
                f"of {l['median']:+.1f}% from where they started (middle half {l['p25']:+.1f}% to {l['p75']:+.1f}%), as in the "
                f"outlook table for Q{l['quarter'][-1]} {l['quarter'][:4]}.{thin}{tag}")
    def strength(i):
        if i.get("rule") == "band" and i.get("band") and i["latest"] is not None:
            lo, hi = i["band"]
            v = i["latest"]
            return (v - hi) / max(abs(hi), 1) if v >= hi else (lo - v) / max(abs(lo), 1) if v <= lo else 0
        return abs(i["z_vs_trailing_8"] or 0)
    watch = sorted([i for i in data["indicators"] if i["counts_toward_score"] and i["latest"] is not None and i["vote"]],
                   key=lambda i: -strength(i))[:3]
    gaps = data["data_this_pipeline_could_not_fetch_this_week"]
    unvalidated = [f"{p} {HZ[hz]}" for p, r in latest["products"].items() for hz in ("near", "far") if r[hz]["state"] and not r[hz]["validated"]]
    cav = []
    if unvalidated:
        cav.append("Not validated in the replay: " + "; ".join(unvalidated) + ".")
    cav.append("Could not be fetched this week: " + "; ".join(gaps) + "." if gaps else "Every source was read this week.")
    old = older_prices(latest)
    if old:
        cav.append("Some prices are older because the free pages lag: "
                   + "; ".join(f"{o['price']}, last published {o['last_published']} ({o['days_old']} days before this run)" for o in old) + ".")
    names = latest["method"]["group_names"]

    def drivers(p):
        r = latest["products"][p]
        order = r["near"]["groups_used"] + [g for g in r["far"]["groups_used"] if g not in r["near"]["groups_used"]]
        words = []
        for g in order:
            v = r["groups"][g]["vote"]
            nm = names[g].lower().replace("ai ", "AI ")
            words.append(nm + (" has no data" if v is None else " points up" if v > 0 else " points down" if v < 0 else " is neutral"))
        return ", ".join(words)
    d, n = drivers("DRAM"), drivers("NAND")
    summary = (f"For both DRAM and NAND, {d}." if d == n else f"DRAM: {d}. NAND: {n}.")
    if any(r["conflicts"] for r in latest["readings"].values()):
        summary += " Groups pointing in opposite directions make the readings mixed, so this note is written by fixed rules."
    return {"headline": rn["headline"], "summary": summary,
            "dram": rn["lines"].get("DRAM", ""), "nand": rn["lines"].get("NAND", ""),
            "likely_scenario": " ".join(likely(p, hz) for p in latest["products"] for hz in ("near", "far")),
            "watch": [f"{i['name']}: {i['display']} ({i['as_of']})" for i in watch],
            "caveats": " ".join(cav)}


def main():
    latest = read_json(f"{SITE_DATA}/latest.json")
    data = compact(latest)
    write_json(path("history", "ai_input.json"), data)
    allowed = numbers_in(data)
    out = {"generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "run_date": data["run_date"],
           "input_bytes": len(json.dumps(data))}
    conflicts = {p: r["conflicts"] for p, r in latest["readings"].items() if r["conflicts"]}
    reply, note = None, None
    if conflicts:
        note = "The evidence conflicts this week, so the note is written by fixed rules and no AI was used."
    elif os.getenv("GEMINI_API_KEY"):
        prompt = PROMPT + json.dumps(data, ensure_ascii=False)
        models = [os.getenv("GEMINI_MODEL") or "gemini-3.6-flash", "gemini-3.5-flash-lite",
                  os.getenv("GEMINI_BACKUP_MODEL") or "gemini-3.1-flash-lite"]
        for attempt in range(2):
            for model in dict.fromkeys(models):
                try:
                    cand, usage = gemini(prompt, model)
                    missing = [k for k in FIELDS if k not in cand]
                    wrong = bad_numbers({k: cand.get(k, "") for k in FIELDS}, allowed)
                    colours = colour_words({k: cand.get(k, "") for k in FIELDS})
                    out.setdefault("attempts", []).append({"model": model, "tokens": usage.get("totalTokenCount"),
                                                           "missing_fields": missing, "numbers_not_in_data": wrong,
                                                           "colour_words": colours})
                    if not missing and not wrong and not colours:
                        reply, out["model"], out["tokens"] = cand, model, usage.get("totalTokenCount")
                        break
                    prompt += ("\n\nYour previous answer was rejected. " + (f"Missing fields: {missing}. " if missing else "")
                               + (f"These numbers are not in DATA: {wrong}. Remove them or use DATA's figures. " if wrong else "")
                               + ("Do not write the words Red, Amber or Green; use each horizon's meaning instead." if colours else ""))
                except Exception as e:  # noqa: BLE001
                    out.setdefault("attempts", []).append({"model": model, "error": str(e)[:200]})
            if reply:
                break
        if not reply:
            note = "No AI reply passed the checks (numbers from the data only, no colour words), so this week's note is written by fixed rules."
    else:
        note = "No GEMINI_API_KEY secret is set, so this week's note is written by fixed rules."
    out["source"] = "gemini" if reply else "rules"
    out["note"] = note
    out["conflicts"] = conflicts
    out["text"] = {"states": states_line(latest), **{k: (reply or rules_text(latest, data)).get(k) for k in FIELDS}}
    write_json(f"{SITE_DATA}/summary.json", out)
    print(json.dumps({k: v for k, v in out.items() if k != "text"}, indent=1))
    print(out["text"]["headline"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
