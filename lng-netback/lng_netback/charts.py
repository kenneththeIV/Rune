"""Charts. One y-axis per chart; region colours are fixed across every figure."""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd

from .config import Config
from .netback import add_region

INK, MUTED, GRID, AXIS, SURFACE = "#191919", "#666666", "#e7e7e7", "#c2c2c2", "#ffffff"
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
NEUTRAL = "#9c9c9c"
REGION_COLORS = {"Europe": SERIES[0], "Asia": SERIES[1], "Latin America & Caribbean": SERIES[2],
                 "Middle East & Africa": SERIES[3], "Other": NEUTRAL}

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 10, "text.color": INK,
    "axes.edgecolor": AXIS, "axes.labelcolor": MUTED, "axes.spines.top": False,
    "axes.spines.right": False, "axes.spines.left": False, "axes.grid": True,
    "axes.grid.axis": "y", "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True,
    "xtick.color": MUTED, "ytick.color": MUTED, "ytick.left": False,
    "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
    "legend.frameon": False, "legend.labelcolor": MUTED, "figure.dpi": 200,
})


def _finish(fig, ax, title: str, subtitle: str, source: str, path: Path, ylabel: str = "") -> Path:
    axes = ax if isinstance(ax, (list, tuple)) else [ax]
    fig.suptitle(title, x=0.01, y=0.99, ha="left", fontsize=13, fontweight="bold")
    fig.text(0.01, 0.925, subtitle, ha="left", va="top", fontsize=9.5, color=MUTED)
    fig.text(0.01, 0.01, source, ha="left", va="bottom", fontsize=7.5, color=MUTED)
    axes[0].set_ylabel(ylabel)
    fig.tight_layout(rect=(0, 0.035, 1, 0.9))
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path)
    plt.close(fig)
    return path


def _years(ax) -> None:
    ax.xaxis.set_major_locator(mdates.YearLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))


def _stacked(wide: pd.DataFrame, colors: list[str], title, subtitle, source, path) -> Path:
    fig, ax = plt.subplots(figsize=(10, 5.2))
    ax.stackplot(wide.index, [wide[c] / 1000 for c in wide.columns], labels=list(wide.columns),
                 colors=colors, edgecolor=SURFACE, linewidth=0.8)
    _years(ax)
    ax.margins(x=0)
    handles, labels = ax.get_legend_handles_labels()
    ax.legend(handles[::-1], labels[::-1], loc="upper left", fontsize=8.5)  # top of stack first
    return _finish(fig, ax, title, subtitle, source, path, "Bcf per month")


def volumes_by_region(by_country: pd.DataFrame, cfg: Config, out: Path, source: str) -> Path:
    d = add_region(by_country, cfg)
    wide = d.pivot_table(index="month", columns="region", values="volume_mmcf", aggfunc="sum").fillna(0)
    order = [r for r in REGION_COLORS if r in wide.columns]
    return _stacked(wide[order], [REGION_COLORS[r] for r in order],
                    "US LNG exports by destination region",
                    "Monthly volume by vessel, gas-equivalent.",
                    source, out / "volumes_by_region.png")


def volumes_by_terminal(by_terminal: pd.DataFrame, cfg: Config, out: Path, source: str) -> Path:
    wide = by_terminal.pivot_table(index="month", columns="terminal", values="volume_mmcf",
                                   aggfunc="sum").fillna(0)
    ranked = wide.sum().sort_values(ascending=False).index
    top = list(ranked[:cfg.top_terminals])
    # Order the stack by start-up date so each new terminal sits on top of the older ones.
    top.sort(key=lambda t: wide.index[(wide[t] > 0).argmax()])
    stack = wide[top].copy()
    colors = SERIES[:len(top)]
    if len(ranked) > len(top):
        stack["Other terminals"] = wide[ranked[len(top):]].sum(axis=1)
        colors = colors + [NEUTRAL]
    return _stacked(stack, colors, "US LNG exports by export terminal",
                    "Monthly volume by vessel, by point of exit. Stacked in order of start-up.",
                    source, out / "volumes_by_terminal.png")


def top_destinations(by_country: pd.DataFrame, cfg: Config, out: Path, source: str, n: int = 15) -> Path:
    last = by_country["month"].max()
    window = by_country[by_country["month"] > last - pd.DateOffset(months=12)]
    tot = add_region(window, cfg).groupby(["country", "region"], as_index=False)["volume_mmcf"].sum()
    tot = tot.nlargest(n, "volume_mmcf").iloc[::-1]
    fig, ax = plt.subplots(figsize=(10, 5.6))
    ax.barh(tot["country"], tot["volume_mmcf"] / 1000, height=0.62,
            color=[REGION_COLORS[r] for r in tot["region"]])
    for y, v in enumerate(tot["volume_mmcf"] / 1000):
        ax.text(v, y, f" {v:,.0f}", va="center", fontsize=8.5, color=INK)
    ax.grid(False)
    ax.set_xticks([])
    ax.spines["bottom"].set_visible(False)
    ax.tick_params(axis="y", labelcolor=INK)
    used = [r for r in REGION_COLORS if r in set(tot["region"])]
    ax.legend([plt.Rectangle((0, 0), 1, 1, color=REGION_COLORS[r]) for r in used], used,
              loc="lower right", fontsize=8.5)
    return _finish(fig, ax, f"Top {n} destinations for US LNG",
                   f"Bcf over the 12 months to {last:%b %Y}", source, out / "top_destinations.png")


def _end_label(ax, x, y, text) -> None:
    ax.annotate(text, (x, y), xytext=(5, 0), textcoords="offset points", va="center",
                fontsize=8.5, color=INK, annotation_clip=False)


def fob_prices(netback: pd.DataFrame, out: Path, source: str) -> Path:
    fig, ax = plt.subplots(figsize=(10, 5.2))
    for region in ("Europe", "Asia"):
        d = netback[netback["region"] == region]
        ax.plot(d["month"], d["doe_fob_price"], color=REGION_COLORS[region], lw=1.8,
                label=f"DOE FOB price, cargoes to {region}")
    d = netback[netback["region"] == "Europe"]
    ax.plot(d["month"], d["cost_stack"], color=INK, lw=1.4, ls="--",
            label="Cost stack (Henry Hub x multiplier + liquefaction fee)")
    ax.plot(d["month"], d["henry_hub"], color=NEUTRAL, lw=1.4, label="Henry Hub spot")
    _years(ax)
    ax.set_ylim(bottom=0)
    ax.legend(loc="upper left", fontsize=8.5)
    return _finish(fig, ax, "DOE-reported export price by destination vs Henry Hub",
                   "Volume-weighted FOB price at the US terminal. It stays close to the Henry Hub-based "
                   "cost stack even when destination prices spike.", source, out / "doe_fob_price_vs_henry_hub.png", "\\$/MMBtu")


def netback_panels(netback: pd.DataFrame, cfg: Config, out: Path, source: str) -> Path:
    labels = {"ttf": "TTF", "japan_lng": "Japan LNG import price"}
    fig, axes = plt.subplots(1, 2, figsize=(11, 5.2), sharey=True)
    for ax, region in zip(axes, ("Europe", "Asia")):
        d = netback[netback["region"] == region]
        bench = labels.get(cfg.benchmarks[region], cfg.benchmarks[region])
        ax.plot(d["month"], d["benchmark_netback_fob"], color=REGION_COLORS[region], lw=1.8,
                label=f"Netback to US Gulf from {bench}")
        ax.plot(d["month"], d["doe_fob_price"], color=SERIES[6], lw=1.4, label="DOE FOB price actually reported")
        ax.plot(d["month"], d["cost_stack"], color=INK, lw=1.4, ls="--", label="Cost stack")
        ax.fill_between(d["month"], d["cost_stack"], d["benchmark_netback_fob"],
                        where=d["benchmark_netback_fob"] >= d["cost_stack"],
                        color=REGION_COLORS[region], alpha=0.12, lw=0)
        ax.set_title(region, loc="left", fontsize=10.5, color=INK)
        ax.xaxis.set_major_locator(mdates.YearLocator(2))
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
        ax.legend(loc="upper left", fontsize=8)
    r = cfg.routes
    sub = (f"Benchmark less boil-off and shipping (Europe \\${r['Europe'].shipping_usd_mmbtu:.2f}, "
           f"Asia \\${r['Asia'].shipping_usd_mmbtu:.2f}/MMBtu). Shaded = margin over the cost stack. "
           "Shipping, boil-off and fee are assumptions.")
    return _finish(fig, list(axes), "Estimated netback at the US Gulf vs cost of supply", sub, source,
                   out / "netback_vs_cost.png", "\\$/MMBtu")


def spread(spread_df: pd.DataFrame, out: Path, source: str) -> Path:
    fig, ax = plt.subplots(figsize=(10, 5.2))
    ax.axhline(0, color=AXIS, lw=1)
    ax.plot(spread_df["month"], spread_df["benchmark_netback_spread"], color=SERIES[0], lw=1.8,
            label="Benchmark netback spread (TTF netback minus Japan LNG netback)")
    ax.plot(spread_df["month"], spread_df["doe_fob_spread"], color=SERIES[1], lw=1.8,
            label="DOE FOB price spread (cargoes to Europe minus cargoes to Asia)")
    _years(ax)
    ax.legend(loc="upper left", fontsize=8.5)
    return _finish(fig, ax, "Europe minus Asia: how the spread has moved",
                   "Above zero, Europe is the better outlet for a US Gulf cargo; below zero, Asia. "
                   "The Asian benchmark is Japan's average import price, which lags spot (JKM is not free).",
                   source, out / "europe_asia_spread.png", "\\$/MMBtu")


def make_all(data: dict, netback: pd.DataFrame, spread_df: pd.DataFrame, cfg: Config, out: Path) -> list[Path]:
    doe = "Source: US DOE, Natural Gas Imports and Exports Monthly."
    px = f"Sources: US DOE; Henry Hub from {data['hh_source']}; TTF and Japan LNG from World Bank Pink Sheet."
    return [
        volumes_by_region(data["by_country"], cfg, out, doe),
        volumes_by_terminal(data["by_terminal"], cfg, out, doe),
        top_destinations(data["by_country"], cfg, out, doe),
        fob_prices(netback, out, px),
        netback_panels(netback, cfg, out, px),
        spread(spread_df, out, px),
    ]
