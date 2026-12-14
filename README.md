# Memory price early-warning (DRAM and NAND)

A weekly early-warning model for DRAM and NAND contract prices, for PC and notebook buyers.
Public data, plain Python, one small AI call a week for the written note, and a public page anyone can open.

## How it works

Every Monday at 06:53 IST a GitHub Actions job runs four steps:

| Step | What it does | AI tokens |
|---|---|---|
| `python -m mew.fetch` | Reads public sources and stores them under `data/` | 0 |
| `python -m mew.model` | Scores every indicator, combines them, replays the rules on past quarters, writes `site/data/latest.json` | 0 |
| `python -m mew.summarize` | Sends only the aggregated numbers (about 7 KB) to Google Gemini for the weekly note; rejects any reply that uses a number not in those figures | about 3,000 |
| deploy | Commits the data and publishes `site/` to GitHub Pages | 0 |

Every stored data point is in this repository, and git history keeps every week's version.

## Signals

| Group | Indicators | Source |
|---|---|---|
| Market tightness | DDR5 16Gb and DDR4 8Gb spot, DDR4 spot premium over the month's contract price, 512Gb TLC wafer spot, Micron inventory days | TrendForce price boards, SEC filings |
| Demand pull | Hyperscaler capex growth (Microsoft, Alphabet, Amazon, Meta, Oracle) | SEC filings |
| Capacity cycle | Micron capex growth, chip-equipment makers' revenue growth (Applied Materials, Lam Research, KLA) | SEC filings |
| Corroboration | Nanya and Phison monthly revenue, Micron gross margin, Micron and SK hynix share prices | TWSE/TPEx via FinMind, SEC, Yahoo Finance |

Signals with no free data (HBM allocation, fab utilisation, TLC NAND contract prices, paid PC trackers) and anything judgement-based are left out.

## Method

1. Each indicator's latest reading is compared with its own last eight readings. z of +0.5 or more is an up vote, -0.5 or less a down vote. The vote is flipped where a rise points to lower prices later (inventory days, capex, equipment revenue).
2. Each group takes the vote of its strongest member, so one underlying move is not counted several times.
3. Next 1-2 quarters = average of market tightness and corroboration. Quarters 3-4 = average of market tightness, demand pull and capacity.
4. Above +0.4 is Red (strong upward cost pressure), below -0.1 Green, between Amber. A reading older than about two of its own periods does not vote, and with fewer than two groups holding current data there is no call. A move between colours shows only after two weekly runs agree.
5. The same calculation is replayed at every quarter end since 2016, using only data published by then. The "likely range" is what contract prices did after past quarters in the same state.

The outcome series is TrendForce's published quarterly contract price changes (midpoint of each published range; quarters without a published figure are left blank), in `data/seed/contract_quarterly.csv`. For some past quarters TrendForce only ever published its forecast; those rows say `forecast`, and the backtest reports its hit rate with and without them.

Once a quarter, when TrendForce publishes the next quarter's figures, add one row per product to that file with the source link. That is the only manual step, and git history records it.

## Setup (once)

1. Make the repository public (Settings > General > Danger zone > Change visibility). It holds only code and public data. GitHub Pages needs a public repository on the free plan.
2. Turn on Pages: Settings > Pages > Source: GitHub Actions.
3. Add the Gemini key: Settings > Secrets and variables > Actions > New repository secret, name `GEMINI_API_KEY`.
4. Add the SEC contact: Settings > Secrets and variables > Actions > Variables > New repository variable, name `SEC_USER_AGENT`, value your name and a real contact email, such as `Sumit Burad you@example.com`. The SEC refuses automated requests without one (a GitHub no-reply address is refused too), and the five filing-based indicators (Micron inventory days, capex and gross margin, hyperscaler capex, equipment makers' revenue) stay empty until it is set.
   Optional variables: `GEMINI_MODEL` (default `gemini-3.6-flash`) and `GEMINI_BACKUP_MODEL` (default `gemini-3.1-flash-lite`).
5. Run it once: Actions > Weekly memory price update > Run workflow.

Without the Gemini key everything still runs; the note is then a plain template.

## Run locally

```
pip install -r requirements.txt
python -m mew.fetch && python -m mew.model && python -m mew.summarize
```

Offline test with synthetic inputs: `MEW_DATA=tests/out/data MEW_SITE_DATA=tests/out/site python -m tests.fixtures && python -m mew.model`.

## Caveats

Direction and pressure, not point prices. Spot and contract-board signals only have data from October 2025, so the backtest rests on the other signals. Public data only; not investment advice and not the view of any company.

Weekly spot history before this repository started comes from [nwfella/memory-price-index](https://github.com/nwfella/memory-price-index) (MIT), which compiles TrendForce's weekly spot updates.
