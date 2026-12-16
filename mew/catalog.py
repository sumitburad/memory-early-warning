"""The signal catalogue: every indicator from the source framework, what it measures here, and how it reads.

Live indicators are fetched and scored by mew.model. Placeholders are framework signals with no free, machine-readable
feed: they are shown with their source and never scored. Any placeholder can be filled by hand from public sources in
data/manual/<id>.csv (columns date, value, unit, note, source_url); git history records every entry.
"""
import datetime as dt

# Sections follow the framework's lead times. "group" is the model group whose vote the section feeds.
SECTIONS = [
    {"key": "capacity", "title": "Capacity", "lead": "12–30 months ahead", "counts": "quarters 3–4"},
    {"key": "demand", "title": "Demand and input costs", "lead": "6–12 months ahead", "counts": "quarters 3–4"},
    {"key": "tightness", "title": "Market tightness", "lead": "3–6 months ahead", "counts": "both horizons"},
    {"key": "policy", "title": "Policy", "lead": "any time", "counts": None},
    {"key": "corroboration", "title": "Confirmation", "lead": "same quarter", "counts": "the next 1–2 quarters"},
    {"key": "outcome", "title": "Outcome", "lead": "what the signals try to anticipate", "counts": None},
]

TF_PRESS = ("TrendForce press center", "https://www.trendforce.com/presscenter/news")
TSMC_IR = ("TSMC investor relations", "https://investor.tsmc.com/english")
DIGITIMES = ("DigiTimes", "https://www.digitimes.com/")

# Framework fields for the live indicators: framework row, component, type, lead, reliability, false-signal risk,
# what is measured here, and what a reading above (up) or below (down) its recent range tends to do.
META = {
    "spot_ddr5": dict(framework="Spot price", component="DRAM", type="Leading", lead="3–6 months", reliability="High",
                      risk="Thin and volatile; can whipsaw", measure="TrendForce DDR5 16Gb (2Gx8) 4800/5600 session average",
                      up="tends to pull contract prices up within 3–6 months",
                      down="tends to pull contract prices down within 3–6 months"),
    "spot_ddr4": dict(framework="Spot price", component="DRAM", type="Leading", lead="3–6 months", reliability="High",
                      risk="Thin and volatile; can whipsaw", measure="TrendForce DDR4 8Gb (1Gx8) 3200 session average",
                      up="tends to pull contract prices up within 3–6 months",
                      down="tends to pull contract prices down within 3–6 months"),
    "spot_wafer": dict(framework="Spot price", component="NAND", type="Leading", lead="3–6 months", reliability="High",
                       risk="Thin and volatile; can whipsaw", measure="TrendForce 512Gb TLC wafer spot, weekly",
                       up="tends to pull NAND contract prices up within 3–6 months",
                       down="tends to pull NAND contract prices down within 3–6 months"),
    "spread_ddr4": dict(framework="Spot-to-contract spread", component="DRAM", type="Leading", lead="3–6 months",
                        reliability="High", risk="Rare; small sample",
                        measure="DDR4 8Gb spot near each month-end contract print, over that contract price",
                        up="tends to lift contract prices within 3–6 months",
                        down="leaves contract prices less room to rise"),
    "mu_dio": dict(framework="Supplier inventory weeks", component="DRAM + NAND", type="Leading", lead="3–6 months",
                   reliability="High", risk="Disclosure lag",
                   measure="Proxy: Micron inventory days (all inventory, including work in progress), from its filings",
                   up="tends to soften prices within 3–6 months",
                   down="tends to firm prices within 3–6 months"),
    "hyper_capex": dict(framework="Hyperscaler capex", component="All", type="Leading", lead="6–12 months",
                        reliability="Med-High", risk="Cost-driven vs demand-driven raises",
                        measure="Microsoft, Alphabet, Amazon, Meta and Oracle capex, trailing four quarters vs a year earlier (reported, not guidance)",
                        up="adds memory demand over the next 6–12 months",
                        down="means less new memory demand over the next 6–12 months"),
    "mu_capex": dict(framework="Memory supplier capex and bit supply", component="DRAM + NAND", type="Leading",
                     lead="12–18 months", reliability="Med-High", risk="Node migration dilutes added capacity",
                     measure="Micron capex, trailing four quarters vs a year earlier (Samsung and SK hynix do not file with the SEC)",
                     up="adds supply in 12–18 months and tends to ease prices then",
                     down="limits supply in 12–18 months and tends to firm prices then"),
    "equip_rev": dict(framework="Equipment billings", component="Wafers (all chips)", type="Leading", lead="12–18 months",
                      reliability="Med-High", risk="Capacity is not the same as qualified parts",
                      measure="Proxy: Applied Materials, Lam Research and KLA revenue, trailing four quarters vs a year earlier",
                      up="adds chip capacity in 12–18 months and tends to ease prices then",
                      down="means less new capacity in 12–18 months"),
    "nanya_rev": dict(framework="Vendor revenue / ASP", component="DRAM", type="Coincident", lead="same quarter",
                      reliability="High", risk="Price vs bit mix", measure="Nanya Technology monthly revenue, as reported; scored on the 3-month average level",
                      up="confirms DRAM prices are still rising",
                      down="suggests DRAM prices have started to slip"),
    "phison_rev": dict(framework="Vendor revenue / ASP", component="NAND", type="Coincident", lead="same quarter",
                       reliability="High", risk="Price vs bit mix", measure="Phison monthly revenue, as reported; scored on the 3-month average level",
                       up="confirms NAND demand is still firm",
                       down="suggests NAND demand is cooling"),
    "mu_gm": dict(framework="Vendor revenue / ASP", component="DRAM + NAND", type="Coincident", lead="same quarter",
                  reliability="High", risk="Price vs bit mix", measure="Micron gross margin per quarter, from its filings",
                  up="confirms suppliers' pricing power",
                  down="suggests suppliers' pricing power is fading"),
    "eq_mu": dict(framework="Market view (added; not in the framework)", component="DRAM + NAND", type="Leading",
                  lead="0–6 months", reliability="Not rated", risk="Moves with the wider stock market", measure="Micron weekly closing share price",
                  up="suggests investors expect firmer memory prices",
                  down="suggests investors expect softer memory prices"),
    "eq_skh": dict(framework="Market view (added; not in the framework)", component="DRAM", type="Leading",
                   lead="0–6 months", reliability="Not rated", risk="Moves with the wider stock market", measure="SK hynix weekly closing share price",
                   up="suggests investors expect firmer memory prices",
                   down="suggests investors expect softer memory prices"),
    "energy": dict(framework="Energy / materials costs", component="Wafers (all chips)", type="Leading / coincident",
                   lead="6–12 months", reliability="Low-Med", risk="A small share of wafer cost",
                   measure="Energy only: Brent crude futures, weekly close (no free series for wafer materials)",
                       up="raises wafer costs, a small share of the total",
                       down="trims wafer costs, a small share of the total"),
}

# Framework signals with no free, machine-readable feed. Never scored.
PLACEHOLDERS = [
    dict(id="new_fabs", section="capacity", name="New-fab timelines", component="DRAM / wafers", type="Leading",
         lead="18–30 months", frequency="event", reliability="Med", risk="Ramp and qualification slips",
         status="event-based (company announcements)", rule="A new fab coming online adds supply and eases prices later; delays keep supply tight.",
         sources=[("Micron investor news", "https://investors.micron.com/"), ("SK hynix newsroom", "https://news.skhynix.com/"),
                  ("Samsung newsroom", "https://news.samsung.com/global/")]),
    dict(id="wwsems_billings", section="capacity", name="Equipment billings, worldwide (SEMI WWSEMS)", component="Wafers (all chips)",
         type="Leading", lead="12–18 months", frequency="quarterly", reliability="Med-High", risk="Capacity is not the same as qualified parts",
         status="free quarterly headline only, entered by hand", rule="Rising equipment billings mean more chip capacity in 12–18 months.",
         sources=[("SEMI WWSEMS press releases", "https://www.semi.org/en/semi-press-release/global-semiconductor-equipment-billings-increased-45-percent-year-over-year-in-q3-2026-semi-reports")]),
    dict(id="sme_book_to_bill", section="capacity", name="Equipment book-to-bill", component="Wafers (all chips)", type="Leading",
         lead="9–15 months", frequency="monthly", reliability="Med", risk="Noisy month to month",
         status="discontinued (SEMI stopped publishing book-to-bill in 2017)", rule="Above 1 means equipment orders exceed shipments, so more capacity is coming.",
         sources=[("SEMI billings report notice", "https://www.semi.org/en/MarketInfo/billings")]),
    dict(id="bit_supply", section="capacity", name="Memory bit-supply growth", component="DRAM + NAND", type="Leading",
         lead="12–18 months", frequency="quarterly", reliability="Med-High", risk="Node migration dilutes added capacity",
         status="paid data (TrendForce)", rule="Slower bit-supply growth tightens supply later and lifts prices.", sources=[TF_PRESS]),
    dict(id="hbm_share", section="demand", name="HBM bit share / allocation", component="DRAM", type="Leading", lead="6–12 months",
         frequency="quarterly", reliability="High", risk="HBM yield swings", status="paid data (TrendForce, TechInsights)",
         rule="More wafers moved to HBM leave less for standard DRAM (an HBM bit takes about three times the wafer area), lifting DDR5 prices.",
         sources=[TF_PRESS, ("TechInsights", "https://www.techinsights.com/")]),
    dict(id="foundry_price", section="demand", name="Foundry price guidance", component="CPU / GPU / wafers", type="Leading",
         lead="6–12 months", frequency="event", reliability="High", risk="Customer- and volume-specific",
         status="event-based (earnings calls and trade press)", rule="Higher foundry prices raise CPU and GPU costs.", sources=[TSMC_IR, DIGITIMES]),
    dict(id="cowos", section="demand", name="CoWoS / advanced-packaging capacity", component="GPU, shared capacity", type="Leading",
         lead="6–12 months", frequency="quarterly", reliability="Med-High", risk="Mostly AI; indirect for PC supply",
         status="paid data or press estimates", rule="Tighter advanced-packaging capacity raises AI chip costs and can pull shared supply from PCs.",
         sources=[TF_PRESS, TSMC_IR]),
    dict(id="abf_lead_times", section="demand", name="ABF substrate lead times", component="CPU / GPU", type="Leading", lead="6–12 months",
         frequency="quarterly", reliability="Med", risk="Supplier-specific", status="event-based (trade press)",
         rule="Longer substrate lead times point to rising CPU and GPU costs.", sources=[DIGITIMES]),
    dict(id="spread_nand", section="tightness", name="NAND spot-to-contract spread", component="NAND", type="Leading", lead="3–6 months",
         frequency="weekly", reliability="High", risk="Rare; small sample", status="paid data (the free price board has no TLC contract price)",
         rule="A wide or inverted spot-to-contract gap points to contract price moves within 3–6 months.",
         sources=[("TrendForce NAND contract prices", "https://www.trendforce.com/price/flash/flash_contract")]),
    dict(id="fab_utilization", section="tightness", name="Fab utilization (advanced and 8-inch)", component="CPU / wafers", type="Leading",
         lead="3–6 months", frequency="quarterly", reliability="High", risk="Mix-dependent", status="paid data (TrendForce); partly in earnings calls",
         rule="Utilization above 85–90% points to price increases.", sources=[TF_PRESS, TSMC_IR]),
    dict(id="pc_shipments", section="tightness", name="PC shipments / channel inventory", component="CPU / SoC", type="Leading",
         lead="3–6 months", frequency="quarterly", reliability="Med", risk="Pull-in distortion", status="paid data; free quarterly headlines only",
         rule="Pulled-forward PC shipments (channel stocking) tend to be followed by weaker demand later.",
         sources=[("IDC", "https://www.idc.com/"), ("Gartner newsroom", "https://www.gartner.com/en/newsroom")]),
    dict(id="trade_policy", section="policy", name="Trade policy / export controls", component="All", type="Leading / coincident",
         lead="variable", frequency="event", reliability="Med", risk="Hard to quantify", status="event-based (government notices)",
         rule="New restrictions tend to raise prices or limit supply.",
         sources=[("US Federal Register: Bureau of Industry and Security", "https://www.federalregister.gov/agencies/industry-and-security-bureau")]),
]

# Row order inside each section, following the framework table. "outcome_DRAM"/"outcome_NAND" are the contract prints.
ORDER = {
    "capacity": ["new_fabs", "wwsems_billings", "equip_rev", "sme_book_to_bill", "mu_capex", "bit_supply"],
    "demand": ["hbm_share", "hyper_capex", "foundry_price", "cowos", "abf_lead_times", "energy"],
    "tightness": ["spot_ddr5", "spot_ddr4", "spot_wafer", "spread_ddr4", "spread_nand", "mu_dio", "fab_utilization", "pc_shipments"],
    "policy": ["trade_policy"],
    "corroboration": ["nanya_rev", "phison_rev", "mu_gm", "eq_mu", "eq_skh"],
    "outcome": ["outcome_DRAM", "outcome_NAND"],
}

# Shown in the reply, not on the public page: company-internal measures stay off it.
EXCLUDED = ["PC BOM cost / ASP (lagging outcome; internal company data)"]


# ---------------------------------------------------------------- display helpers
def fmt_value(v, unit):
    if v is None:
        return "—"
    if unit == "$ per chip":
        return f"${v:,.2f} per chip"
    if unit == "$ per 512Gb":
        return f"${v:,.2f} per 512Gb"
    if unit == "$ per barrel":
        return f"${v:,.2f} per barrel"
    if unit == "$":
        return f"${v:,.2f}"
    if unit == "$bn":
        return f"${v:,.2f}bn"
    if unit == "NT$bn":
        return f"NT${v:,.2f}bn"
    if unit == "KRW":
        return f"₩{v:,.0f}"
    if unit in ("% YoY", "% QoQ"):
        return f"{v:+.1f}% {unit.split()[1]}"
    if unit == "%":
        return f"{v:.1f}%"
    if unit == "days":
        return f"{v:.0f} days"
    return f"{v:,.2f} {unit}".strip()


def fmt_date(d, frequency):
    if not d:
        return "—"
    d = d if isinstance(d, dt.date) else dt.date.fromisoformat(str(d)[:10])
    if frequency == "quarterly":
        return f"Q{(d.month - 1) // 3 + 1} {d.year}"
    if frequency == "monthly":
        return d.strftime("%b %Y")
    return f"{d.day} {d.strftime('%b %Y')}"


def change_words(latest, previous, unit):
    if latest is None or previous is None:
        return "First reading"
    if unit in ("%", "% YoY", "% QoQ"):
        diff = latest - previous
        return "Unchanged" if round(diff, 1) == 0 else f"{'Up' if diff > 0 else 'Down'} {abs(diff):.1f} pts"
    if unit == "days":
        diff = latest - previous
        return "Unchanged" if round(diff) == 0 else f"{'Up' if diff > 0 else 'Down'} {abs(diff):.0f} days"
    if not previous:
        return "—"
    pct = (latest / previous - 1) * 100
    return "Unchanged" if round(pct, 1) == 0 else f"{'Up' if pct > 0 else 'Down'} {abs(pct):.1f}%"


def position_words(z):
    if z is None:
        return None
    if z >= 1.5:
        return "far above its last 8 readings"
    if z >= 0.5:
        return "above its last 8 readings"
    if z > -0.5:
        return "within the range of its last 8 readings"
    if z > -1.5:
        return "below its last 8 readings"
    return "far below its last 8 readings"
