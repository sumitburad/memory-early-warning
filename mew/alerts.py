"""Weekly alerts on the document's monitoring triggers. Plain Python, no AI.

Triggers (each checked on public data only):
- DRAM spot premium over contract widened two weekly readings running
- DDR5 or DDR4 chips trade above the module they go into (inversion), or the inversion widened two weeks running
- NAND wafer spot fell two months running (monthly averages)
- a colour change confirmed this week (two runs agree)

Fired triggers are written to site/data/latest.json (shown on the page) and, when the workflow passes GITHUB_TOKEN,
opened as one GitHub issue per trigger per week (GitHub then notifies the repository's watchers).
"""
import datetime as dt
import json
import os
import sys

import requests

from .common import SITE_DATA, read_json, write_json

LABEL = "alert"


def _fmt(v, unit=""):
    return f"{v:,.1f}{unit}" if isinstance(v, (int, float)) else str(v)


def evaluate(latest):
    """Read the fired triggers from the model output (mew.model puts the series behind them in latest['triggers'])."""
    return [t for t in (latest.get("triggers") or []) if t.get("fired")]


def _gh(method, url, token, **kw):
    h = {"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json",
         "X-GitHub-Api-Version": "2022-11-28"}
    return requests.request(method, "https://api.github.com" + url, headers=h, timeout=30, **kw)


def open_issues(fired, run_date, repo, token, page_url):
    """One issue per trigger per ISO week; skips a trigger that already has an open issue this week."""
    week = dt.date.fromisoformat(run_date).isocalendar()
    tag = f"{week[0]}-W{week[1]:02d}"
    _gh("POST", f"/repos/{repo}/labels", token, json={"name": LABEL, "color": "d93f0b",
                                                       "description": "Early-warning trigger fired"})
    existing = _gh("GET", f"/repos/{repo}/issues", token, params={"labels": LABEL, "state": "open", "per_page": 100})
    titles = {i["title"] for i in (existing.json() if existing.ok else [])}
    made = []
    for t in fired:
        title = f"[{tag}] {t['title']}"
        if title in titles:
            continue
        body = "\n".join([
            t["detail"], "",
            "**Readings**", *[f"- {line}" for line in t.get("lines", [])], "",
            f"Why it matters: {t['why']}", "",
            f"Page: {page_url}", f"Source: {t.get('source_url', '')}", "",
            "_Opened automatically by the weekly run from public data. No AI involved in the trigger._",
        ])
        r = _gh("POST", f"/repos/{repo}/issues", token, json={"title": title, "body": body, "labels": [LABEL]})
        made.append({"title": title, "ok": r.ok, "status": r.status_code})
    return made


def main():
    p = os.path.join(SITE_DATA, "latest.json")
    latest = read_json(p, {})
    fired = evaluate(latest)
    repo, token = os.getenv("GITHUB_REPOSITORY"), os.getenv("GITHUB_TOKEN")
    page = os.getenv("PAGE_URL") or "https://sumitburad.github.io/memory-early-warning/"
    result = {"checked": latest.get("run_date"), "fired": [t["key"] for t in fired], "issues": []}
    if fired and repo and token:
        try:
            result["issues"] = open_issues(fired, latest.get("run_date") or dt.date.today().isoformat(), repo, token, page)
        except Exception as e:  # noqa: BLE001 - an alert failure must not stop the page from publishing
            result["error"] = str(e)[:300]
    latest["alerts"] = result
    write_json(p, latest)
    print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
