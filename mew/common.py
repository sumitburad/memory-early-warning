"""Shared paths and helpers. No AI anywhere in fetch, store, score or forecast."""
import csv
import datetime as dt
import re
import json
import os
import time

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.getenv("MEW_DATA") or os.path.join(ROOT, "data")          # overridable for tests
SITE_DATA = os.getenv("MEW_SITE_DATA") or os.path.join(ROOT, "site", "data")
BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")


def path(*parts):
    p = os.path.join(DATA, *parts)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    return p


def get(url, headers=None, tries=3, timeout=60, params=None):
    """GET with retries for the brief network blips a weekly job can hit."""
    last = None
    for i in range(tries):
        try:
            r = requests.get(url, headers=headers or {"User-Agent": BROWSER_UA}, timeout=timeout, params=params)
            if r.status_code in (429, 500, 502, 503, 504):
                raise requests.HTTPError(f"HTTP {r.status_code}")
            r.raise_for_status()
            return r
        except Exception as e:  # noqa: BLE001 - report the last error after the retries
            last = e
            time.sleep(3 + 7 * i)
    raise last


def read_csv(p):
    if not os.path.exists(p):
        return []
    with open(p, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_csv(p, rows, fields):
    tmp = p + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, p)


def write_json(p, obj):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1, default=str)
    os.replace(tmp, p)


def read_json(p, default=None):
    if not os.path.exists(p):
        return default
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def today():
    return dt.datetime.now(dt.timezone.utc).date()


def num(x):
    """Parse a number from a cell such as '▲ 24.06 %', '▼ 0.70 %', '-▼ -1.52 %', '1,234.5' or '-'. None if there is none."""
    if x is None:
        return None
    if isinstance(x, (int, float)):
        return float(x)
    s = str(x).replace(",", "").replace("%", "").replace("—", "").replace("−", "-")
    down = "▼" in s
    s = "".join(s.replace("▼", "").replace("▲", "").split())
    s = re.sub(r"^[-+]{2,}", lambda m: "-" if "-" in m.group(0) else "", s)
    try:
        v = float(s)
    except ValueError:
        return None
    return -abs(v) if down else v


def quarter_of(d):
    """Calendar quarter label such as 2026Q4 for a date."""
    return f"{d.year}Q{(d.month - 1) // 3 + 1}"


def quarter_end(q):
    y, n = int(q[:4]), int(q[5])
    m = n * 3
    nxt = dt.date(y + (m == 12), m % 12 + 1, 1)
    return nxt - dt.timedelta(days=1)


def add_quarters(q, k):
    y, n = int(q[:4]), int(q[5]) - 1
    t = y * 4 + n + k
    return f"{t // 4}Q{t % 4 + 1}"
