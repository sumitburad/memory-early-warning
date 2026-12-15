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

Every signal from the source framework is on the page, in its lead-time section. Only signals with enough free
history to backtest count toward the DRAM and NAND states; the others are shown for context, or as placeholders with
their source.

| Framework signal | Lead | On the page | Data |
|---|---|---|---|
| New-fab timelines | 18–30 months | Placeholder | Company press releases (events) |
| Equipment billings | 12–18 months | Scored by proxy: Applied Materials, Lam Research and KLA revenue growth. SEMI's quarterly WWSEMS headline shown for context, entered by hand | SEC filings; SEMI |
| Memory supplier capex and bit supply | 12–18 months | Scored: Micron capex growth. Bit supply is a placeholder | SEC filings; TrendForce (paid) |
| Equipment book-to-bill | 9–15 months | Placeholder: SEMI stopped publishing it in 2017 | SEMI |
| HBM bit share / allocation | 6–12 months | Placeholder | TrendForce, TechInsights (paid) |
| Hyperscaler capex | 6–12 months | Scored: reported capex of Microsoft, Alphabet, Amazon, Meta and Oracle (not guidance) | SEC filings |
| Foundry price guidance | 6–12 months | Placeholder | TSMC, DigiTimes |
| CoWoS / advanced-packaging capacity | 6–12 months | Placeholder | TrendForce, TSMC |
| ABF substrate lead times | 6–12 months | Placeholder | Trade press |
| Energy / materials costs | 6–12 months | Context: Brent crude price (energy only; no free materials series) | Yahoo Finance (EIA publishes the spot series) |
| Spot price | 3–6 months | Scored: DDR5 16Gb, DDR4 8Gb, 512Gb TLC wafer | TrendForce price boards |
| Spot-to-contract spread | 3–6 months | Scored for DDR4; NAND is a placeholder (no free TLC contract price). The page also charts the weekly spread for DDR4, DDR5 and NAND for context (see below) | TrendForce price boards |
| Supplier inventory | 3–6 months | Scored by proxy: Micron inventory days | SEC filings |
| Fab utilization | 3–6 months | Placeholder | TrendForce (paid) |
| PC shipments / channel inventory | 3–6 months | Placeholder | IDC, Gartner (paid) |
| Trade policy / export controls | any time | Placeholder | US Federal Register (BIS) |
| Vendor revenue / ASP | same quarter | Scored: Nanya and Phison revenue growth, Micron gross margin | TWSE/TPEx via FinMind; SEC filings |
| Contract price print | same quarter | The outcome the signals try to anticipate, not an input | TrendForce, as published |
| PC BOM cost / ASP | lagging | Left out: internal company data | — |
| Market view (added) | 0–6 months | Scored: Micron and SK hynix share prices | Yahoo Finance |

Each signal shows its latest and previous reading, its push on costs, and a sentence built by fixed rules from those
numbers. Placeholders can be filled by hand from public sources: see `data/manual/README.md`.

## Spot and contract prices in the same units

The page shows contract prices in dollars next to spot, in the spot chart's units, and the weekly spot-to-contract
spread for the three spot items. These are shown for context; they do not change the scored signals.

| Item | Spot | Contract | Spread |
|---|---|---|---|
| DDR4 8Gb chip, $ per chip | TrendForce DRAM spot board, DDR4 8Gb (1Gx8) 3200 | TrendForce DRAM contract board, DDR4 8Gb 1Gx8 (twice a month; the free board can lag) | Each spot week over the latest contract price from the two months before it |
| DDR5 16Gb chip, $ per chip | TrendForce DRAM spot board, DDR5 16Gb (2Gx8) 4800/5600 | Not on the free board. Shown: the DDR5 8GB SO-DIMM contract price ÷ 4 (four 16Gb chips per module); it includes the module's own cost, so it reads a little high | Same rule |
| 512Gb TLC NAND wafer, $ per 512Gb | TrendForce wafer spot board, 512Gb TLC | Members only (paid) on TrendForce. Public figures can be entered by hand in `data/manual/contract_nand_512gb_tlc.csv` | Same rule, once there is a contract figure |

The DDR5 16Gb spot line starts on 14 December 2026: the free board shows only today's price, and TrendForce's weekly
spot articles (the source of the earlier DDR4 and NAND history) do not quote a DDR5 chip price. It grows by one point
each Monday. Contract prices can also be added by hand in `data/manual/contract_ddr4_8gb.csv` and
`data/manual/contract_ddr5_16gb.csv` (same columns); a board figure wins on the same date.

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

To refresh before Monday, use the **Refresh now** button at the top of the page. It opens this workflow on GitHub,
where the repository owner taps Run workflow; the page updates in about 5 minutes. A public page cannot run the
workflow by itself without exposing a GitHub key, so the run stays on GitHub, where only people with write access can
start it.

## Run locally

```
pip install -r requirements.txt
python -m mew.fetch && python -m mew.model && python -m mew.summarize
```

Offline test with synthetic inputs: `MEW_DATA=tests/out/data MEW_SITE_DATA=tests/out/site python -m tests.fixtures && python -m mew.model`.

## Caveats

Direction and pressure, not point prices. Spot and contract-board signals only have data from October 2025, so the backtest rests on the other signals. Public data only; not investment advice and not the view of any company.

Weekly spot history before this repository started comes from [nwfella/memory-price-index](https://github.com/nwfella/memory-price-index) (MIT), which compiles TrendForce's weekly spot updates.
