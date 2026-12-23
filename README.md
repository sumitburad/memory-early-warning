# Memory price early-warning (DRAM and NAND)

A weekly early-warning model for DRAM and NAND contract prices, for PC and notebook buyers.
Public data, plain Python, one small AI call a week for the written note, and a public page anyone can open.

## How it works

Every Monday at 06:53 IST a GitHub Actions job runs four steps:

| Step | What it does | AI tokens |
|---|---|---|
| `python -m mew.fetch` | Reads public sources and stores them under `data/` | 0 |
| `python -m mew.model` | Scores every indicator, combines them, replays the rules on past quarters, writes `site/data/latest.json` | 0 |
| `python -m mew.summarize` | Writes the weekly note by fixed rules whenever the evidence conflicts (no AI); otherwise sends only the aggregated numbers to Google Gemini and rejects any reply with a number not in them, a colour name or buying advice | 0 when the evidence conflicts, otherwise a few thousand |
| `python -m mew.alerts` | Checks the document's monitoring triggers and opens a GitHub issue for each one that fired (GitHub notifies the repository's watchers) | 0 |
| deploy | Commits the data and publishes `site/` to GitHub Pages | 0 |

Every stored data point is in this repository, and git history keeps every week's version.

## Signals

Signals follow the design note's tiers. Tier 1 sets the direction, Tier 2 confirms, Tier 3 sizes and times a move but
never votes. Signals without a free feed are shown as placeholders with their source.

| Tier | Signal | How it votes | Data |
|---|---|---|---|
| 1 | Spot momentum: DDR4 8Gb, DDR5 16Gb, NAND wafer (512Gb TLC; 256Gb TLC and 64Gb MLC earlier) | Last 13 weeks' average against the 13 before: up at +5% or more, down at -5% or less | TrendForce price boards; archived copies back to 2015 |
| 1 | Chips against modules (inversion): DDR5 and DDR4 | 8 chips' spot over the module's spot: up at 1.1x or more, down at 0.9x or less | TrendForce module spot table; archived copies from 2022 |
| 1 | Spot over contract: DDR4 8Gb | Up at +10% or more, down at -10% or less | TrendForce contract table (live and archived) |
| 1 | Supplier inventory: Micron inventory days | Against its own last 8 quarters, inverted | SEC filings |
| 1 | AI demand: hyperscaler capex per quarter (level), capex guidance raises and cuts, HBM's share of DRAM wafers | Capex against its last 8 quarters; guidance: two or more net raises (cuts) in six months; HBM: an expected rise of 3 points or more | SEC filings; public reports entered by hand with their links (`data/manual/capex_guidance.csv`, `hbm_shift.csv`) |
| 2 | Confirmation: Nanya and Phison monthly revenue, Micron gross margin, Compal monthly revenue (notebook builds), HP Inc. and Dell inventory days | Against their own last 8 quarters (24 months for monthly series); revenue on its 3-month average level | TWSE/TPEx via FinMind, checked against the exchange; SEC filings |
| 3 | Capacity: Micron capex growth, chip-equipment makers' revenue, SEMI billings, new-fab dates | Never votes: size and timing only | SEC filings; SEMI; company and press reports (`data/manual/new_fabs.csv`) |
| — | Context: spot price levels, Micron and SK hynix share prices, Brent crude, Quanta/Wistron/Inventec revenue (mostly AI servers now) | Shown, not counted | Various |
| — | Placeholders: NAND spot-to-contract spread, bit supply, fab utilization, book-to-bill, PC shipments, foundry, CoWoS, ABF, trade policy | Not counted | Paid or event-based |

Each signal shows its latest and previous reading, its push on costs, and a sentence built by fixed rules from those
numbers. Placeholders can be filled by hand from public sources: see `data/manual/README.md`.

## Price history (2015 on)

`data/history/archive_prices.csv` holds price tables read from archived copies of DRAMeXchange's home page and
TrendForce's price pages on the Internet Archive: chip spot from 2015, NAND wafer spot from about 2020, module spot from
2022, and the contract table (SO-DIMM modules and chips) and PC-client OEM SSD contract prices where captures exist (sparse
before 2025). Each row keeps its capture's address, so every historical point can be opened and checked. DRAMeXchange's
home page carried no price dates, so from October 2025, when dated weekly readings start, an undated NAND wafer capture
counts only where no dated reading exists in the 21 days before it. The backfill
is a one-off job (Actions > Backfill price history > Run workflow, mode `run`; `probe` lists what the archive holds)
and can be rerun to add captures; the weekly job then adds the live boards.

## Spot and contract prices in the same units

The page shows contract prices in dollars next to spot, in the spot chart's units, and the weekly spot-to-contract
spread for the three spot items. These are shown for context; they do not change the scored signals.

| Item | Spot | Contract | Spread |
|---|---|---|---|
| DDR4 8Gb chip, $ per chip | TrendForce DRAM spot board, DDR4 8Gb (1Gx8) 3200 | TrendForce DRAM contract board, DDR4 8Gb 1Gx8 (twice a month; the free board can lag) | Each spot week over the latest contract price from the two months before it |
| DDR5 16Gb chip, $ per chip | TrendForce DRAM spot board, DDR5 16Gb (2Gx8) 4800/5600 | Not on the free board. Shown: the DDR5 8GB SO-DIMM contract price ÷ 4 (four 16Gb chips per module); it includes the module's own cost, so it reads a little high | Same rule |
| 512Gb TLC NAND wafer, $ per 512Gb | TrendForce wafer spot board, 512Gb TLC | Members only (paid) on TrendForce. Public figures can be entered by hand in `data/manual/contract_nand_512gb_tlc.csv` | Same rule, once there is a contract figure |

Contract prices can also be added by hand in `data/manual/contract_ddr4_8gb.csv` and
`data/manual/contract_ddr5_16gb.csv` (same columns); a board figure wins on the same date.

## Method

1. Price signals vote on fixed bands (above). Slower signals compare their latest reading with their own last 8 quarters (the design note's look-back): z of +0.5 or more is an up vote, -0.5 or less a down vote, flipped where a rise points to lower prices later (inventory days). Monthly revenue is scored on its 3-month average level; the latest month is checked against the exchange's own release (a mismatch quarantines it).
2. Each group votes by majority, so one outlier cannot override the rest.
3. Next 1-2 quarters = weighted average of market tightness and supplier inventory (Tier 1). Quarters 3-4 add AI demand. The confirmation group (Tier 2) is shown beside the near-term call as a check. Above +0.4 is Red (upward cost pressure), below -0.1 Green (easing), between Amber (mixed signals). A filing counts from the day it was published, even when its calendar quarter has not closed yet. A reading older than about two of its own periods does not vote, and with fewer than two groups holding current data there is no call. A move between colours shows only after two weekly runs agree; the confirmation history resets when the method changes (`METHOD_VERSION`).
4. Weights and the confirmation hold were chosen by the replay, with the rule fixed before looking (highest pooled hit rate on realized windows among the four combinations, with at least 80% of the most calls). The design note's weights (spot and spread 0.20, inventory 0.18, HBM 0.15 plus hyperscaler capex 0.12, rescaled per product) without the hold won: 59% (23 of 39 calls) against 55-57% for equal weights or with the hold. On the 30 of those quarters where persistence can be scored too, both were right 18 times. Holding a call at amber when confirmation disagreed delayed turn calls (2018), because company revenue turns after prices do. All four combinations are re-scored every week and shown on the page (`WEIGHTING`, `USE_GATE` in `mew/model.py`).
5. The rules are replayed at every quarter end since 2016 with only the data published by then (`mew/replay.py`), against TrendForce's published DRAM and NAND figures and against PC DRAM (SO-DIMM contract) and client SSD (PC-client OEM contract) prices measured from TrendForce's own prints. Each call answers "will prices rise 3% or more over the window?": Red yes, Green no, Amber no call. Headline scores use realized quarters only, against the persistence rule and a spot-only rule on the same dates. A horizon is marked validated only if it was right more often than persistence on the very same quarters, with at least eight of them; on 23 Dec 2026 none was. Every call is in `data/history/ledger.csv`.
6. The outlook is a historical simulation: the paths contract prices took after past quarter ends whose states matched today's, for eight quarters, beside published forecasts (`data/seed/published_forecasts.csv`).
7. The executive summary at the top puts the four calls on a quarter timeline (the current quarter with TrendForce's published figure, then the next four quarters), with four lines built by fixed rules: each product's call and its evidence, the notebook cost and budget range, and this week's alerts.
8. The PC maker view prices two notebook configurations (16GB DDR5 + 512GB SSD; 32GB + 1TB) at public prices: SO-DIMM contract per GB and PC-client OEM SSD contract prices (value grade, once a quarter). Its planning range applies the outlook's middle half to today's cost and is drawn as a band after the cost history. Company mixes, quotes and allocations never enter the page.
9. Alerts (`mew/alerts.py`): spot premium over contract widening two weeks running, chips above modules (opening or widening), NAND wafer spot down two months running, and a confirmed colour change each open a GitHub issue.

The published outcome series is in `data/seed/contract_quarterly.csv` (midpoint of each published range). Quarters for which only a forecast was ever published say `forecast` and are left out of headline scores; where a realized figure was later published (by TrendForce or, for 3Q26 NAND, Counterpoint), the row says `actual` with its link.

Once a quarter, add the new quarter's published figures to that file and the coming quarters' forecasts to `data/seed/published_forecasts.csv`; add hyperscaler guidance changes, HBM estimates and fab dates to `data/manual/` as they are reported. Those are the only manual steps, and git history records them.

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

Direction and pressure, not point prices. Archived captures are uneven (thin in 2019), module spot starts in 2022 and contract prints are sparse before 2025, so the chips-against-modules and spot-over-contract signals have short tested histories, and the PC DRAM and client SSD outcomes reach back only to 2025. Hand-entered demand facts (guidance, HBM) start in 2026 and are not yet tested. SSD contract prices are market averages, published once a quarter. Public data only; quotes, allocations and build plans stay out of this page. Not investment advice and not the view of any company.

The page has a "Plain-English explanations" switch (on by default, remembered by the browser) that shows or hides short explanations of each section.

Weekly spot updates from October 2025 come from [nwfella/memory-price-index](https://github.com/nwfella/memory-price-index) (MIT), which compiles TrendForce's weekly spot posts; earlier history comes from the Internet Archive's copies of the public price pages.
