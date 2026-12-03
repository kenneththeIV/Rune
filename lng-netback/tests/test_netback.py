import math

import pandas as pd
import pytest

from lng_netback import netback as nb
from lng_netback.config import Config, Route, load_config


@pytest.fixture
def cfg():
    return Config(
        liquefaction_fee=2.5, hh_multiplier=1.15, boil_off_rate=0.001,
        routes={"Europe": Route(1.0, 10), "Asia": Route(2.0, 20)},
        benchmarks={"Europe": "ttf", "Asia": "japan_lng"},
        regions={"Europe": ["Spain", "France"], "Asia": ["Japan"]},
        start_month="2016-02", top_terminals=7, sources={},
    )


def month(s):
    return pd.Timestamp(s)


def test_delivered_fraction_compounds_daily():
    assert nb.delivered_fraction(0.001, 0) == 1.0
    assert nb.delivered_fraction(0.001, 20) == pytest.approx(0.999 ** 20)
    assert nb.delivered_fraction(0.0, 30) == 1.0


def test_netback_fob_hand_calc():
    # $10 delivered, 2% lost in total, $1 freight -> 10 * 0.98 - 1 = 8.80
    days = math.log(0.98) / math.log(0.999)
    assert nb.netback_fob(10.0, 1.0, 0.001, days) == pytest.approx(8.80)


def test_netback_with_no_costs_equals_destination_price():
    assert nb.netback_fob(12.34, 0.0, 0.0, 15) == pytest.approx(12.34)


def test_forward_and_backward_walks_are_inverse():
    fob = nb.netback_fob(11.0, 1.3, 0.0012, 18)
    assert nb.implied_delivered_cost(fob, 1.3, 0.0012, 18) == pytest.approx(11.0)


def test_cost_stack():
    assert nb.cost_stack(3.0, 1.15, 2.5) == pytest.approx(5.95)


def test_weighted_price_weights_by_volume_and_skips_missing_prices():
    df = pd.DataFrame({
        "month": [month("2024-01")] * 3, "region": ["Europe"] * 3,
        "volume_mmcf": [100.0, 300.0, 1000.0], "price_usd_mmbtu": [8.0, 4.0, float("nan")],
    })
    out = nb.weighted_price(df, ["month", "region"])
    assert out["price_usd_mmbtu"].iloc[0] == pytest.approx(5.0)  # (800 + 1200) / 400
    assert out["volume_mmcf"].iloc[0] == 400.0  # unpriced volume is not in the weight


def test_region_mapping_and_unknown_country(cfg):
    assert cfg.region_of("Spain") == "Europe"
    assert cfg.region_of("Atlantis") == "Other"


def test_build_netback_table(cfg):
    by_country = pd.DataFrame({
        "month": [month("2024-01")] * 4,
        "country": ["Spain", "France", "Japan", "Atlantis"],
        "volume_mmcf": [100.0, 300.0, 200.0, 50.0],
        "price_usd_mmbtu": [8.0, 4.0, 7.0, 99.0],
    })
    prices = pd.DataFrame({"month": [month("2024-01")], "henry_hub": [2.0],
                           "ttf": [10.0], "japan_lng": [12.0]})
    t = nb.build_netback_table(by_country, prices, cfg).set_index("region")

    assert set(t.index) == {"Europe", "Asia"}  # unmapped country is excluded, not misfiled
    assert t.loc["Europe", "cost_stack"] == pytest.approx(2.0 * 1.15 + 2.5)
    assert t.loc["Europe", "doe_fob_price"] == pytest.approx(5.0)
    assert t.loc["Europe", "doe_fob_margin"] == pytest.approx(5.0 - 4.8)
    assert t.loc["Europe", "benchmark_netback_fob"] == pytest.approx(10.0 * 0.999 ** 10 - 1.0)
    assert t.loc["Asia", "benchmark_netback_fob"] == pytest.approx(12.0 * 0.999 ** 20 - 2.0)
    assert t.loc["Asia", "benchmark_netback_margin"] == pytest.approx(12.0 * 0.999 ** 20 - 2.0 - 4.8)
    assert t.loc["Asia", "doe_implied_delivered_cost"] == pytest.approx((7.0 + 2.0) / 0.999 ** 20)


def test_month_without_cargoes_still_has_benchmark_netback(cfg):
    by_country = pd.DataFrame({"month": [month("2024-01")], "country": ["Japan"],
                               "volume_mmcf": [200.0], "price_usd_mmbtu": [7.0]})
    prices = pd.DataFrame({"month": [month("2024-01")], "henry_hub": [2.0],
                           "ttf": [10.0], "japan_lng": [12.0]})
    t = nb.build_netback_table(by_country, prices, cfg).set_index("region")
    assert pd.isna(t.loc["Europe", "doe_fob_price"])
    assert t.loc["Europe", "volume_mmcf"] == 0.0
    assert t.loc["Europe", "benchmark_netback_fob"] == pytest.approx(10.0 * 0.999 ** 10 - 1.0)


def test_spread_is_europe_minus_asia(cfg):
    by_country = pd.DataFrame({
        "month": [month("2024-01")] * 2, "country": ["Spain", "Japan"],
        "volume_mmcf": [100.0, 100.0], "price_usd_mmbtu": [9.0, 7.5],
    })
    prices = pd.DataFrame({"month": [month("2024-01")], "henry_hub": [2.0],
                           "ttf": [10.0], "japan_lng": [12.0]})
    s = nb.europe_asia_spread(nb.build_netback_table(by_country, prices, cfg)).iloc[0]
    assert s["doe_fob_spread"] == pytest.approx(1.5)
    expected = (10.0 * 0.999 ** 10 - 1.0) - (12.0 * 0.999 ** 20 - 2.0)
    assert s["benchmark_netback_spread"] == pytest.approx(expected)
    assert s["benchmark_netback_spread"] < 0  # Asia pays more in this example


def test_shipped_config_loads_and_is_sane():
    c = load_config()
    assert set(c.benchmarks) <= set(c.routes)
    assert c.routes["Asia"].voyage_days > c.routes["Europe"].voyage_days
    assert c.region_of("Netherlands") == "Europe" and c.region_of("Japan") == "Asia"


def test_config_rejects_boil_off_entered_as_percent(tmp_path):
    import yaml
    from lng_netback.config import DEFAULT_CONFIG
    raw = yaml.safe_load(DEFAULT_CONFIG.read_text())
    raw["assumptions"]["boil_off_rate_per_day"] = 0.10  # meant 0.10%, typed 0.10
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump(raw))
    with pytest.raises(ValueError):
        load_config(p)
