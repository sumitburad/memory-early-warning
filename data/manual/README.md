# Hand-entered readings

Signals from the framework that have no free, machine-readable feed appear on the page as placeholders. To show
readings for one, add a file here named after its id (for example `hbm_share.csv`) with these columns:

```
date,value,unit,note,source_url
2026-09-30,48.84,$bn,"+45% YoY",https://...
```

- `date`: the date the reading refers to (quarter end, month end or event date), YYYY-MM-DD.
- `unit`: one of `$bn`, `%`, `% YoY`, `% QoQ`, `days`, or any short text.
- `source_url`: a public page anyone can open. Public sources only: nothing internal or confidential.

The page shows the two latest rows as "Latest" and "Previous". Hand-entered readings are shown for context and are
never scored, because they have no tested history. Ids: new_fabs, wwsems_billings, sme_book_to_bill, bit_supply,
hbm_share, foundry_price, cowos, abf_lead_times, spread_nand, fab_utilization, pc_shipments, trade_policy.

Contract prices for the spot-versus-contract comparison use the same columns, in dollars per chip (DRAM) or per
512Gb (NAND wafer): `contract_nand_512gb_tlc.csv`, `contract_ddr4_8gb.csv`, `contract_ddr5_16gb.csv`. They are shown
for context and never scored. A figure from the TrendForce board wins over a hand-entered one on the same date.
