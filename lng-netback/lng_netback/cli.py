"""Command line entry point: python -m lng_netback [--refresh] [--config PATH]."""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from . import charts
from .config import DEFAULT_CONFIG, load_config
from .loader import load_all
from .netback import add_region, build_netback_table, europe_asia_spread

OUT_DIR = Path(__file__).resolve().parent.parent / "outputs"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="US LNG export volumes, prices and netbacks.")
    ap.add_argument("--config", default=str(DEFAULT_CONFIG), help="path to config.yaml")
    ap.add_argument("--refresh", action="store_true", help="re-download all source data")
    ap.add_argument("--out", default=str(OUT_DIR), help="output folder for CSVs and charts")
    args = ap.parse_args(argv)

    cfg = load_config(args.config)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    data = load_all(cfg, refresh=args.refresh)

    unmapped = sorted(c for c in data["by_country"]["country"].unique() if cfg.region_of(c) == "Other")
    if unmapped:
        print(f"NOTE: countries not in any region in config.yaml (shown as Other): {', '.join(unmapped)}")

    netback = build_netback_table(data["by_country"], data["prices"], cfg)
    spread = europe_asia_spread(netback)

    add_region(data["by_country"], cfg).to_csv(out / "exports_by_country.csv", index=False)
    data["by_terminal"].to_csv(out / "exports_by_terminal.csv", index=False)
    add_region(data["cargoes"], cfg).to_csv(out / "exports_by_terminal_and_country.csv", index=False)
    netback.to_csv(out / "netback_monthly.csv", index=False, float_format="%.3f")
    spread.to_csv(out / "europe_asia_spread.csv", index=False, float_format="%.3f")
    paths = charts.make_all(data, netback, spread, cfg, out)

    last = netback["month"].max()
    print(f"\nData through {last:%b %Y}. Henry Hub source: {data['hh_source']}.")
    print(f"Assumptions: liquefaction ${cfg.liquefaction_fee:.2f}, HH x{cfg.hh_multiplier:.2f}, "
          f"boil-off {cfg.boil_off_rate:.2%}/day, shipping "
          + ", ".join(f"{k} ${v.shipping_usd_mmbtu:.2f}/{v.voyage_days:g}d" for k, v in cfg.routes.items()))
    cols = ["region", "volume_mmcf", "henry_hub", "cost_stack", "doe_fob_price", "doe_fob_margin",
            "benchmark_price", "benchmark_netback_fob", "benchmark_netback_margin"]
    with pd.option_context("display.width", 200, "display.float_format", "{:,.2f}".format):
        print(netback[netback["month"] == last][cols].to_string(index=False))
        yearly = spread.assign(year=spread["month"].dt.year).groupby("year")[
            ["doe_fob_spread", "benchmark_netback_spread"]].mean()
        print("\nEurope minus Asia, annual average $/MMBtu:")
        print(yearly.to_string())
    print(f"\nWrote {len(paths)} charts and 5 CSVs to {out}")
    return 0
