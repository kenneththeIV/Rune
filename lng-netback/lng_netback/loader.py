"""Download and parse the public data. Everything here is DATA, not assumption.

Sources (all free, no login):
  * US DOE "Natural Gas Imports and Exports Monthly" spreadsheets
      - Summary workbook: monthly LNG export volume and FOB price by destination
        country and by point of exit (terminal).
      - LNG details workbook: one row per cargo (terminal x destination), volume only.
  * US EIA API v2: Henry Hub monthly spot price.
  * World Bank Pink Sheet: Europe gas (TTF) and Japan LNG import price.

Downloads are cached in data/raw/. Use refresh=True to fetch again.
"""
from __future__ import annotations

import datetime as dt
import os
import re
from pathlib import Path
from urllib.parse import unquote, urljoin

import pandas as pd
import requests

from .config import Config

RAW_DIR = Path(__file__).resolve().parent.parent / "data" / "raw"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; lng-netback/1.0)"}
TIMEOUT = 120

DOE_SUMMARY_PATTERN = r"Imports Exports and Re-Exports Summary.*\.xlsx"
DOE_CARGO_PATTERN = r"LNG Exports and Re-Exports Details.*\.xlsx"
WORLDBANK_PATTERN = r"CMO-Historical-Data-Monthly\.xlsx"


# --------------------------------------------------------------------------- download

def find_link(html: str, base_url: str, pattern: str) -> str | None:
    """First href on the page whose (URL-decoded) target matches `pattern`."""
    for href in re.findall(r'href="([^"]+)"', html):
        if re.search(pattern, unquote(href)):
            return urljoin(base_url, href)
    return None


def _get(url: str, **kw) -> requests.Response:
    r = requests.get(url, headers=HEADERS, timeout=TIMEOUT, **kw)
    r.raise_for_status()
    return r


def _download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(_get(url).content)
    dest.with_suffix(dest.suffix + ".source.txt").write_text(
        f"{url}\ndownloaded {dt.datetime.now(dt.timezone.utc):%Y-%m-%d %H:%M} UTC\n")


def fetch_doe(cfg: Config, refresh: bool = False, raw_dir: Path = RAW_DIR) -> tuple[Path, Path]:
    """Return local paths of the DOE summary and LNG cargo workbooks."""
    summary, cargo = raw_dir / "doe_summary.xlsx", raw_dir / "doe_lng_cargoes.xlsx"
    if summary.exists() and cargo.exists() and not refresh:
        return summary, cargo
    year = dt.date.today().year
    for y in (year, year - 1):  # January: the new year's page may not exist yet
        page = cfg.sources["doe_listing_page"].format(year=y)
        try:
            html = _get(page).text
        except requests.RequestException:
            continue
        s_url = find_link(html, page, DOE_SUMMARY_PATTERN)
        c_url = find_link(html, page, DOE_CARGO_PATTERN)
        if s_url and c_url:
            _download(s_url, summary)
            _download(c_url, cargo)
            return summary, cargo
    raise RuntimeError("Could not find the DOE spreadsheets. Check sources.doe_listing_page "
                       "in config.yaml, or save the two workbooks into data/raw/ by hand.")


def fetch_worldbank(cfg: Config, refresh: bool = False, raw_dir: Path = RAW_DIR) -> Path:
    dest = raw_dir / "worldbank_pink_sheet.xlsx"
    if dest.exists() and not refresh:
        return dest
    page = cfg.sources["worldbank_listing_page"]
    url = find_link(_get(page).text, page, WORLDBANK_PATTERN)
    if not url:
        raise RuntimeError("Could not find the World Bank monthly price workbook link.")
    _download(url, dest)
    return dest


def fetch_henry_hub(cfg: Config, refresh: bool = False, raw_dir: Path = RAW_DIR) -> pd.DataFrame:
    """Henry Hub monthly spot from the EIA API. Columns: month, henry_hub.

    Uses the EIA_API_KEY environment variable (free key: eia.gov/opendata),
    falling back to EIA's public DEMO_KEY, which is rate-limited.
    """
    dest = raw_dir / "eia_henry_hub.csv"
    if not dest.exists() or refresh:
        params = {
            "api_key": os.environ.get("EIA_API_KEY", "DEMO_KEY"),
            "frequency": "monthly", "data[0]": "value",
            "facets[series][]": cfg.sources["eia_series"],
            "sort[0][column]": "period", "sort[0][direction]": "asc", "length": 5000,
        }
        rows = _get(cfg.sources["eia_api_url"], params=params).json()["response"]["data"]
        hh = parse_henry_hub(rows)
        dest.parent.mkdir(parents=True, exist_ok=True)
        hh.to_csv(dest, index=False)
    return pd.read_csv(dest, parse_dates=["month"])


# --------------------------------------------------------------------------- parse

def parse_henry_hub(rows: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    out = pd.DataFrame({
        "month": pd.to_datetime(df["period"], format="%Y-%m"),
        "henry_hub": pd.to_numeric(df["value"], errors="coerce"),
    })
    return out.dropna().sort_values("month").reset_index(drop=True)


def _lng_vessel_exports(df: pd.DataFrame) -> pd.DataFrame:
    """US-produced LNG leaving by ship. Drops re-exports, ISO containers, trucks."""
    return df[(df["Activity"].str.strip() == "Exports")
              & (df["Gas Type"].str.strip() == "LNG")
              & (df["Mode of Transport"].str.strip() == "Vessel")]


def _tidy_summary(df: pd.DataFrame, key_col: str, key_name: str) -> pd.DataFrame:
    df = _lng_vessel_exports(df)
    out = pd.DataFrame({
        "month": pd.to_datetime(df["Transaction Month"]).dt.to_period("M").dt.to_timestamp(),
        key_name: df[key_col].str.strip(),
        "volume_mmcf": pd.to_numeric(df["Volume (MMCF)"], errors="coerce"),
        # Withheld or missing prices become NaN and are skipped in averages.
        "price_usd_mmbtu": pd.to_numeric(df["Price ($/MMBTU)"], errors="coerce"),
    })
    # A country can appear twice in a month (contiguous / non-contiguous US).
    out["_pv"] = out["price_usd_mmbtu"] * out["volume_mmcf"]
    g = out.groupby(["month", key_name], as_index=False).agg(
        volume_mmcf=("volume_mmcf", "sum"), _pv=("_pv", "sum"),
        _priced=("price_usd_mmbtu", "count"))
    g["price_usd_mmbtu"] = (g["_pv"] / g["volume_mmcf"]).where(g["_priced"] > 0)
    return g.drop(columns=["_pv", "_priced"])


def parse_doe_summary(path: str | Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (by_country, by_terminal), each: month, key, volume_mmcf, price_usd_mmbtu.

    Prices are FOB at the US terminal (DOE definition): commodity plus
    liquefaction, before shipping.
    """
    sheets = pd.read_excel(path, sheet_name=["By Country Summary", "By POEE Summary"])
    by_country = _tidy_summary(sheets["By Country Summary"], "Country", "country")
    by_terminal = _tidy_summary(sheets["By POEE Summary"], "Point of Entry or Exit", "terminal")
    return by_country, by_terminal


def parse_doe_cargoes(path: str | Path) -> pd.DataFrame:
    """Cargo-level file -> monthly volume by terminal and destination country."""
    df = pd.read_excel(path, sheet_name="By Vessel and ISO Container")
    df = _lng_vessel_exports(df)
    out = pd.DataFrame({
        "month": pd.to_datetime(df["Arrival/Departure Date"]).dt.to_period("M").dt.to_timestamp(),
        "terminal": df["Point of Entry or Exit"].str.strip(),
        "country": df["Country"].str.strip(),
        "volume_mmcf": pd.to_numeric(df["Volume (MMCF)"], errors="coerce"),
    })
    return out.groupby(["month", "terminal", "country"], as_index=False)["volume_mmcf"].sum()


WORLDBANK_COLUMNS = {
    "Natural gas, US": "henry_hub_wb",
    "Natural gas, Europe": "ttf",
    "Liquefied natural gas, Japan": "japan_lng",
}


def parse_worldbank(path: str | Path) -> pd.DataFrame:
    """Pink Sheet monthly prices. Columns: month, ttf, japan_lng, henry_hub_wb ($/MMBtu)."""
    raw = pd.read_excel(path, sheet_name="Monthly Prices", header=None)
    header_row = next(i for i in range(len(raw))
                      if "Natural gas, Europe" in [str(v).strip() for v in raw.iloc[i]])
    names = [str(v).strip() for v in raw.iloc[header_row]]
    body = raw.iloc[header_row + 1:]
    period = body.iloc[:, 0].astype(str)
    body = body[period.str.fullmatch(r"\d{4}M\d{2}")]
    out = pd.DataFrame({"month": pd.to_datetime(body.iloc[:, 0].astype(str), format="%YM%m")})
    for wb_name, col in WORLDBANK_COLUMNS.items():
        out[col] = pd.to_numeric(body.iloc[:, names.index(wb_name)], errors="coerce").values
    return out.reset_index(drop=True)


# --------------------------------------------------------------------------- one call

def load_all(cfg: Config, refresh: bool = False) -> dict[str, pd.DataFrame]:
    """Fetch (or reuse cache) and parse everything, trimmed to the analysis window."""
    summary_path, cargo_path = fetch_doe(cfg, refresh)
    by_country, by_terminal = parse_doe_summary(summary_path)
    cargoes = parse_doe_cargoes(cargo_path)
    prices = parse_worldbank(fetch_worldbank(cfg, refresh))
    try:
        prices = prices.merge(fetch_henry_hub(cfg, refresh), on="month", how="left")
        hh_source = "EIA API"
    except (requests.RequestException, KeyError, ValueError) as exc:
        # The Pink Sheet carries the same Henry Hub monthly average.
        print(f"WARNING: EIA API unavailable ({exc}); using World Bank Henry Hub column.")
        prices["henry_hub"] = prices["henry_hub_wb"]
        hh_source = "World Bank Pink Sheet (EIA API unavailable)"

    start = pd.Timestamp(cfg.start_month)
    trim = lambda d: d[d["month"] >= start].reset_index(drop=True)
    data = {"by_country": trim(by_country), "by_terminal": trim(by_terminal),
            "cargoes": trim(cargoes), "prices": trim(prices)}
    data["hh_source"] = hh_source
    return data
