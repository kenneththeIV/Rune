import datetime as dt

import openpyxl
import pandas as pd
import pytest

from lng_netback import loader

D = dt.datetime


def _workbook(path, sheets):
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    wb.save(path)
    return path


@pytest.fixture
def summary_xlsx(tmp_path):
    c_head = ["Transaction Month", "Activity", "Mode of Transport", "Gas Type", "Country",
              "Volume (MMCF)", "Price ($/MMBTU)", "U.S. Contiguous"]
    p_head = c_head[:4] + ["Point of Entry or Exit"] + c_head[5:]
    return _workbook(tmp_path / "s.xlsx", {
        "By Country Summary": [
            c_head,
            [D(2024, 1, 1), "Exports", "Vessel", "LNG", "Spain", 100.0, 8.0, "Yes"],
            [D(2024, 1, 1), "Exports", "Vessel", "LNG", "Spain", 300.0, 4.0, "No"],
            [D(2024, 1, 1), "Exports", "Vessel", "LNG", "Japan", 200.0, "W", "Yes"],
            [D(2024, 1, 1), "Re-Exports", "Vessel", "LNG", "Brazil", 50.0, 9.0, "Yes"],
            [D(2024, 1, 1), "Exports", "ISO Container", "LNG", "Bahamas", 1.0, 10.0, "Yes"],
            [D(2024, 1, 1), "Exports", "Pipeline", "NG", "Mexico", 9999.0, 2.0, "Yes"],
            [D(2024, 1, 1), "Imports", "Vessel", "LNG", "Trinidad and Tobago", 70.0, 12.0, "Yes"],
        ],
        "By POEE Summary": [
            p_head,
            [D(2024, 1, 1), "Exports", "Vessel", "LNG", "Sabine Pass, LA", 600.0, 6.5, "Yes"],
            [D(2024, 1, 1), "Exports", "Pipeline", "NG", "Hidalgo, TX", 500.0, 2.0, "Yes"],
        ],
    })


def test_summary_keeps_only_lng_vessel_exports(summary_xlsx):
    by_country, by_terminal = loader.parse_doe_summary(summary_xlsx)
    assert sorted(by_country["country"]) == ["Japan", "Spain"]
    assert list(by_terminal["terminal"]) == ["Sabine Pass, LA"]
    assert by_terminal["price_usd_mmbtu"].iloc[0] == 6.5


def test_summary_merges_duplicate_rows_by_volume_weight(summary_xlsx):
    by_country, _ = loader.parse_doe_summary(summary_xlsx)
    spain = by_country.set_index("country").loc["Spain"]
    assert spain["volume_mmcf"] == 400.0
    assert spain["price_usd_mmbtu"] == pytest.approx(5.0)
    assert spain["month"] == pd.Timestamp("2024-01-01")


def test_withheld_price_becomes_nan_but_volume_is_kept(summary_xlsx):
    by_country, _ = loader.parse_doe_summary(summary_xlsx)
    japan = by_country.set_index("country").loc["Japan"]
    assert japan["volume_mmcf"] == 200.0
    assert pd.isna(japan["price_usd_mmbtu"])


def test_cargo_file_aggregates_to_month_terminal_country(tmp_path):
    head = ["Arrival/Departure Date", "Companies", "Docket Number", "Docket Term", "Activity",
            "Gas Type", "Supplier", "Mode of Transport", "Tanker", "Point of Entry or Exit",
            "Country", "Volume (MMCF)", "U.S. Contiguous"]
    row = lambda d, act, mode, term, ctry, vol: [d, "Co", "x", "Long-Term", act, "LNG", None,
                                                 mode, "Ship", term, ctry, vol, "Yes"]
    path = _workbook(tmp_path / "c.xlsx", {"By Vessel and ISO Container": [
        head,
        row(D(2024, 1, 3), "Exports", "Vessel", "Sabine Pass, LA", "Spain", 3000.0),
        row(D(2024, 1, 28), "Exports", "Vessel", "Sabine Pass, LA", "Spain", 3500.0),
        row(D(2024, 2, 1), "Exports", "Vessel", "Sabine Pass, LA", "Spain", 3100.0),
        row(D(2024, 1, 5), "Exports", "Vessel", "Freeport, TX", "Japan", 3400.0),
        row(D(2024, 1, 5), "Re-Exports", "Vessel", "Freeport, TX", "Japan", 999.0),
        row(D(2024, 1, 5), "Exports", "ISO Container", "Miami, FL", "Barbados", 1.0),
    ]})
    out = loader.parse_doe_cargoes(path).set_index(["month", "terminal", "country"])["volume_mmcf"]
    assert len(out) == 3
    assert out[(pd.Timestamp("2024-01-01"), "Sabine Pass, LA", "Spain")] == 6500.0
    assert out[(pd.Timestamp("2024-01-01"), "Freeport, TX", "Japan")] == 3400.0


def test_worldbank_parser_finds_header_and_handles_placeholders(tmp_path):
    path = _workbook(tmp_path / "w.xlsx", {"Monthly Prices": [
        ["World Bank Commodity Price Data (The Pink Sheet)"],
        ["Updated on ..."],
        [None, "Crude oil, Brent", "Natural gas, US", "Natural gas, Europe", "Liquefied natural gas, Japan"],
        [None, "($/bbl)", "($/mmbtu)", "($/mmbtu)", "($/mmbtu)"],
        ["1960M01", 1.6, 0.14, 0.4, "…"],
        ["2024M01", 80.0, 3.18, 9.6, 13.4],
    ]})
    out = loader.parse_worldbank(path)
    assert list(out["month"]) == [pd.Timestamp("1960-01-01"), pd.Timestamp("2024-01-01")]
    assert out["ttf"].iloc[1] == 9.6 and out["henry_hub_wb"].iloc[1] == 3.18
    assert pd.isna(out["japan_lng"].iloc[0]) and out["japan_lng"].iloc[1] == 13.4


def test_henry_hub_parser_sorts_and_converts():
    rows = [{"period": "2024-02", "value": "1.72"}, {"period": "2024-01", "value": "3.18"},
            {"period": "2024-03", "value": None}]
    out = loader.parse_henry_hub(rows)
    assert list(out["henry_hub"]) == [3.18, 1.72]
    assert out["month"].iloc[0] == pd.Timestamp("2024-01-01")


def test_find_link_matches_url_encoded_doe_filename():
    html = ('<a href="/sites/default/files/2026-11/Natural%20Gas%20Monthly%20September.pdf">pdf</a>'
            '<a href="/sites/default/files/2026-11/3.%20U.S.%20LNG%20Exports%20and%20Re-Exports'
            '%20Details%20%28Jan%202016%20-%20Sep%202026%29.xlsx">x</a>')
    url = loader.find_link(html, "https://www.energy.gov/page", loader.DOE_CARGO_PATTERN)
    assert url.startswith("https://www.energy.gov/sites/default/files/2026-11/3.%20U.S.%20LNG")
    assert loader.find_link(html, "https://www.energy.gov/page", loader.DOE_SUMMARY_PATTERN) is None
