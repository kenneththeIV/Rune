"""Netback arithmetic. Pure functions: no I/O, no downloads.

All prices are $/MMBtu. Two views are produced:

1. DOE view (data-led). DOE export prices are FOB at the US terminal, sorted
   by where the cargo went. They already include the liquefaction fee and
   exclude shipping, so the margin over Henry Hub needs no freight:
       fob_margin = FOB price - (multiplier x Henry Hub + liquefaction fee)

2. Benchmark view (the classic netback). Start from a delivered price at the
   destination, walk back to the US Gulf:
       netback_fob = benchmark x delivered_fraction - shipping
       netback_margin = netback_fob - (multiplier x Henry Hub + liquefaction fee)
"""
from __future__ import annotations

import pandas as pd

from .config import Config


def delivered_fraction(boil_off_rate_per_day: float, voyage_days: float) -> float:
    """Share of the loaded cargo that arrives after boil-off."""
    return (1.0 - boil_off_rate_per_day) ** voyage_days


def netback_fob(delivered_price, shipping, boil_off_rate_per_day, voyage_days):
    """Destination price walked back to the loading port, per MMBtu loaded."""
    return delivered_price * delivered_fraction(boil_off_rate_per_day, voyage_days) - shipping


def implied_delivered_cost(fob_price, shipping, boil_off_rate_per_day, voyage_days):
    """FOB price walked forward to the destination, per MMBtu delivered."""
    return (fob_price + shipping) / delivered_fraction(boil_off_rate_per_day, voyage_days)


def cost_stack(henry_hub, multiplier: float, liquefaction_fee: float):
    """Cost of putting one MMBtu of LNG on the ship at the US Gulf."""
    return henry_hub * multiplier + liquefaction_fee


def weighted_price(df: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    """Volume-weighted price and total volume for each group in `by`."""
    d = df.dropna(subset=["price_usd_mmbtu"])
    d = d[d["volume_mmcf"] > 0].assign(_pv=lambda x: x["price_usd_mmbtu"] * x["volume_mmcf"])
    g = d.groupby(by, as_index=False)[["_pv", "volume_mmcf"]].sum()
    g["price_usd_mmbtu"] = g["_pv"] / g["volume_mmcf"]
    return g.drop(columns="_pv")


def add_region(df: pd.DataFrame, cfg: Config) -> pd.DataFrame:
    return df.assign(region=df["country"].map(cfg.region_of))


def build_netback_table(by_country: pd.DataFrame, prices: pd.DataFrame, cfg: Config) -> pd.DataFrame:
    """One row per month and benchmark region (Europe, Asia) with both views.

    by_country: month, country, volume_mmcf, price_usd_mmbtu (DOE)
    prices:     month, henry_hub, plus one column per benchmark named in config
    """
    regional = weighted_price(add_region(by_country, cfg), ["month", "region"])
    # Full month x region grid, so the benchmark netback exists even in months
    # with no cargoes to a region (DOE columns are then empty).
    grid = pd.MultiIndex.from_product(
        [sorted(by_country["month"].unique()), list(cfg.benchmarks)], names=["month", "region"]
    ).to_frame(index=False)
    out = grid.merge(regional.rename(columns={"price_usd_mmbtu": "doe_fob_price"}),
                     on=["month", "region"], how="left")
    out["volume_mmcf"] = out["volume_mmcf"].fillna(0.0)
    out = out.merge(prices, on="month", how="left")

    out["cost_stack"] = cost_stack(out["henry_hub"], cfg.hh_multiplier, cfg.liquefaction_fee)
    out["doe_fob_margin"] = out["doe_fob_price"] - out["cost_stack"]

    for col in ("shipping", "benchmark_price", "benchmark_netback_fob", "doe_implied_delivered_cost"):
        out[col] = float("nan")
    for region, bench_col in cfg.benchmarks.items():
        m = out["region"] == region
        r = cfg.routes[region]
        out.loc[m, "shipping"] = r.shipping_usd_mmbtu
        out.loc[m, "benchmark_price"] = out.loc[m, bench_col]
        out.loc[m, "benchmark_netback_fob"] = netback_fob(
            out.loc[m, bench_col], r.shipping_usd_mmbtu, cfg.boil_off_rate, r.voyage_days)
        out.loc[m, "doe_implied_delivered_cost"] = implied_delivered_cost(
            out.loc[m, "doe_fob_price"], r.shipping_usd_mmbtu, cfg.boil_off_rate, r.voyage_days)
    out["benchmark_netback_margin"] = out["benchmark_netback_fob"] - out["cost_stack"]

    cols = ["month", "region", "volume_mmcf", "henry_hub", "cost_stack", "doe_fob_price",
            "doe_fob_margin", "doe_implied_delivered_cost", "benchmark_price", "shipping",
            "benchmark_netback_fob", "benchmark_netback_margin"]
    return out[cols].sort_values(["month", "region"]).reset_index(drop=True)


def europe_asia_spread(netback: pd.DataFrame) -> pd.DataFrame:
    """Europe minus Asia, per month, for the DOE FOB price and the benchmark netback.

    Positive = Europe is the better outlet. Months with cargoes to only one
    region have no DOE spread.
    """
    wide = netback.pivot(index="month", columns="region",
                         values=["doe_fob_price", "benchmark_netback_fob"])
    out = pd.DataFrame({
        "doe_fob_spread": wide[("doe_fob_price", "Europe")] - wide[("doe_fob_price", "Asia")],
        "benchmark_netback_spread": wide[("benchmark_netback_fob", "Europe")]
                                    - wide[("benchmark_netback_fob", "Asia")],
    })
    return out.reset_index()
