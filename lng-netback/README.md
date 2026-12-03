# US LNG export netback tool

Where US LNG goes, which terminals it leaves from, what price is reported for each
destination, and what a cargo nets back to the US Gulf against Henry Hub. Built on free
public data only.

```bash
pip install -r requirements.txt
python -m lng_netback            # downloads data, writes CSVs and charts to outputs/
python -m lng_netback --refresh  # re-download the latest month
pytest                           # 19 tests, no network needed
```

## What is data

| Series | Source | Notes |
|---|---|---|
| LNG export volume and price by destination country, monthly | US DOE, *Natural Gas Imports and Exports Monthly*, summary spreadsheet | Published as Excel as well as PDF. Vessel exports of US-produced LNG only. |
| LNG export volume and price by terminal, monthly | Same spreadsheet | |
| Cargo-level volume by terminal and destination | DOE LNG export details spreadsheet | No prices at cargo level. |
| Henry Hub spot, monthly | US EIA API v2, series `RNGWHHD` | Set `EIA_API_KEY` for your own free key; otherwise EIA's public demo key is used. |
| Europe gas (TTF) and Japan LNG import price, monthly | World Bank Pink Sheet | See limits below. |

The DOE annual totals reproduce EIA's published figures (5,508 Bcf in 2025).

## What is assumption

All of it sits in [`config.yaml`](config.yaml), each with a comment on its origin:
liquefaction fee ($2.50/MMBtu), feedgas at 115% of Henry Hub, boil-off (0.10% of cargo
per day), and shipping cost and voyage days per region (Europe $0.80 and 12 days, Asia
$1.90 and 23 days). The fee and the 115% come from Cheniere's publicly filed contracts.
The shipping costs are my own estimates, not a published freight assessment. The
country-to-region mapping is also there.

## Method

Two things about the data shape the method:

1. **The DOE price is FOB, not delivered.** It is the price at the US terminal for
   cargoes that went to each country, and it already includes liquefaction and excludes
   freight. Subtracting shipping from it would double count. So the DOE view is
   `FOB price - (1.15 x Henry Hub + liquefaction fee)`.
2. **TTF is free; JKM is not.** JKM is a licensed S&P Global Platts assessment. The free
   Asian series is Japan's average LNG import price, used here as the Asian benchmark.

The benchmark view is the classic netback:
`benchmark x (1 - boil-off)^days - shipping`, compared with the same cost stack.

## What it shows (data through September 2026)

- Exports grew from 184 Bcf in 2016 to 5,508 Bcf in 2025. Europe's share went from
  34% in 2021 to 69% in 2022 and was 55% in the first nine months of 2026.
- DOE FOB prices stay near the Henry Hub cost stack. In 2022 the TTF netback averaged
  $29/MMBtu above the cost stack, while the reported FOB price to Europe averaged
  $2.29 above it. The destination premium is earned by whoever holds the cargo after
  loading, and it does not appear in the DOE price.
- Europe minus Asia, benchmark netback: about -$4/MMBtu in 2019-20 (Asia better),
  +$23 in 2022, close to zero in 2023-24, +$4.8 in 2026 to date and $10 in September.
  The DOE FOB spread stayed within about a dollar of zero in every year.

![spread](outputs/europe_asia_spread.png)
![netback](outputs/netback_vs_cost.png)

Other charts in `outputs/`: volumes by region, volumes by terminal, top destinations,
DOE FOB price against Henry Hub. `netback_monthly.csv` has every number behind them.

## Limits

- The Japan import price is mostly oil-indexed contract LNG and lags the spot market,
  so the benchmark spread overstates Europe's premium in a spike like 2022, when JKM
  also rose sharply. With a JKM licence, add the series as a column and change one line
  under `benchmarks:` in the config.
- One flat shipping cost per region for ten years. Freight rates moved by an order of
  magnitude over the period. "Asia" uses a Japan route for all Asian destinations.
- TTF is a hub price; a delivered cargo into Europe is worth less by regasification
  and access costs, which are not deducted.
- Benchmarks are matched to the loading month, with no lag for the voyage.
- DOE revises prior months; rerun with `--refresh`.
