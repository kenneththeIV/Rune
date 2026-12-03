"""Load and validate config.yaml (the single home of every assumption)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

DEFAULT_CONFIG = Path(__file__).resolve().parent.parent / "config.yaml"


@dataclass(frozen=True)
class Route:
    shipping_usd_mmbtu: float
    voyage_days: float


@dataclass(frozen=True)
class Config:
    liquefaction_fee: float
    hh_multiplier: float
    boil_off_rate: float
    routes: dict[str, Route]
    benchmarks: dict[str, str]
    regions: dict[str, list[str]]
    start_month: str
    top_terminals: int
    sources: dict[str, str]

    def region_of(self, country: str) -> str:
        for region, countries in self.regions.items():
            if country in countries:
                return region
        return "Other"


def load_config(path: str | Path = DEFAULT_CONFIG) -> Config:
    raw = yaml.safe_load(Path(path).read_text())
    a = raw["assumptions"]
    cfg = Config(
        liquefaction_fee=float(a["liquefaction_fee_usd_mmbtu"]),
        hh_multiplier=float(a["henry_hub_multiplier"]),
        boil_off_rate=float(a["boil_off_rate_per_day"]),
        routes={k: Route(float(v["shipping_usd_mmbtu"]), float(v["voyage_days"]))
                for k, v in a["shipping"].items()},
        benchmarks=dict(raw["benchmarks"]),
        regions={k: list(v) for k, v in raw["regions"].items()},
        start_month=str(raw["analysis"]["start_month"]),
        top_terminals=int(raw["analysis"]["top_terminals"]),
        sources=dict(raw["sources"]),
    )
    if not 0 <= cfg.boil_off_rate < 0.01:
        raise ValueError("boil_off_rate_per_day is a fraction per day, e.g. 0.001 for 0.10%")
    if cfg.hh_multiplier < 1:
        raise ValueError("henry_hub_multiplier should be >= 1 (e.g. 1.15)")
    if cfg.liquefaction_fee < 0:
        raise ValueError("liquefaction_fee_usd_mmbtu cannot be negative")
    for region in cfg.benchmarks:
        if region not in cfg.routes:
            raise ValueError(f"benchmark region {region!r} has no shipping assumption")
    return cfg
