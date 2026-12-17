"""
Unit tests for src/relife_financial/data/lookup.py

Covers: known prices, material averaging, Czechia alias, OPEX zero for
insulation, mixed renovation packages, and error paths.
"""

from dataclasses import dataclass

import pytest
from relife_financial.data.enums import AREA_ACTIONS, Action, Country, PriceUnit
from relife_financial.data.lookup import (
    ALL_ACTIONS,
    compute_capex,
    compute_capex_breakdown,
    compute_opex,
    supported_actions,
    supported_countries,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


@dataclass
class Measure:
    """Minimal action for testing lookup independently of request validation."""

    action: str
    area_m2: float | None = None
    capacity_kw: float | None = None
    material: str | None = None


# ---------------------------------------------------------------------------
# supported_countries / supported_actions
# ---------------------------------------------------------------------------


def test_supported_countries_count():
    assert len(supported_countries()) == 27


def test_supported_countries_match_enum():
    assert supported_countries() == sorted(country.value for country in Country)


def test_supported_actions_count():
    assert len(supported_actions()) == 10


def test_supported_actions_matches_all_actions():
    assert (
        supported_actions() == ALL_ACTIONS == sorted(action.value for action in Action)
    )


# ---------------------------------------------------------------------------
# CAPEX — area-based actions
# ---------------------------------------------------------------------------


def test_capex_wall_insulation_austria():
    """Known price: Austria wall insulation = 154.31 €/m²."""
    result = compute_capex(
        Country.AUSTRIA, [Measure(Action.WALL_INSULATION, area_m2=1.0)]
    )
    assert pytest.approx(result, rel=1e-3) == 154.31


def test_capex_wall_insulation_scales_with_area():
    result_10 = compute_capex(
        Country.AUSTRIA, [Measure(Action.WALL_INSULATION, area_m2=10.0)]
    )
    result_20 = compute_capex(
        Country.AUSTRIA, [Measure(Action.WALL_INSULATION, area_m2=20.0)]
    )
    assert pytest.approx(result_20, rel=1e-9) == result_10 * 2


def test_capex_roof_insulation_accessible_austria():
    result = compute_capex(
        Country.AUSTRIA, [Measure(Action.ACCESSIBLE_ROOF_INSULATION, area_m2=1.0)]
    )
    assert result > 0


def test_capex_floor_insulation_austria():
    result = compute_capex(
        Country.AUSTRIA, [Measure(Action.FLOOR_INSULATION, area_m2=1.0)]
    )
    assert result > 0


def test_capex_windows_austria():
    result = compute_capex(Country.AUSTRIA, [Measure(Action.WINDOWS, area_m2=1.0)])
    assert result > 0


# ---------------------------------------------------------------------------
# CAPEX — capacity-based actions
# ---------------------------------------------------------------------------


def test_capex_heat_pump_austria_7kw():
    """The listed 7 kW unit costs €1,741.91/kW."""
    result = compute_capex(
        Country.AUSTRIA, [Measure(Action.AIR_WATER_HEAT_PUMP, capacity_kw=7.0)]
    )
    assert pytest.approx(result, rel=1e-3) == 12193.37


def test_capex_heat_pump_scales_with_capacity():
    result_5 = compute_capex(
        Country.AUSTRIA, [Measure(Action.AIR_WATER_HEAT_PUMP, capacity_kw=5.0)]
    )
    result_10 = compute_capex(
        Country.AUSTRIA, [Measure(Action.AIR_WATER_HEAT_PUMP, capacity_kw=10.0)]
    )
    assert result_10 > result_5


def test_capex_pv_austria():
    """Austria PV has only a €/kW price (no fixed cost)."""
    result_5 = compute_capex(Country.AUSTRIA, [Measure(Action.PV, capacity_kw=5.0)])
    result_10 = compute_capex(Country.AUSTRIA, [Measure(Action.PV, capacity_kw=10.0)])
    assert pytest.approx(result_10, rel=1e-9) == result_5 * 2


def test_capex_condensing_boiler_austria():
    result = compute_capex(
        Country.AUSTRIA, [Measure(Action.CONDENSING_BOILER, capacity_kw=14.0)]
    )
    assert result > 0


def test_capex_slovakia_condensing_boiler_uses_unit_price():
    """Slovakia's row lists only a €1,725 unit price, no €/kW."""
    for kw in (10.0, 30.0):
        assert (
            compute_capex(
                Country.SLOVAKIA, [Measure(Action.CONDENSING_BOILER, capacity_kw=kw)]
            )
            == 1725.0
        )


def test_capex_solar_thermal_austria():
    result = compute_capex(
        Country.AUSTRIA, [Measure(Action.SOLAR_THERMAL_PANELS, capacity_kw=4.2)]
    )
    assert result > 0


# ---------------------------------------------------------------------------
# CAPEX — multi-action package
# ---------------------------------------------------------------------------


def test_capex_multi_action_is_sum_of_parts():
    wall = compute_capex(Country.ITALY, [Measure(Action.WALL_INSULATION, area_m2=50.0)])
    hp = compute_capex(
        Country.ITALY, [Measure(Action.AIR_WATER_HEAT_PUMP, capacity_kw=8.0)]
    )
    combined = compute_capex(
        Country.ITALY,
        [
            Measure(Action.WALL_INSULATION, area_m2=50.0),
            Measure(Action.AIR_WATER_HEAT_PUMP, capacity_kw=8.0),
        ],
    )
    assert pytest.approx(combined, rel=1e-9) == wall + hp


def test_capex_breakdown_rows_account_for_the_total():
    actions = [
        Measure(Action.WALL_INSULATION, area_m2=120.0),
        Measure(Action.PV, capacity_kw=4.0),
        Measure(
            Action.CONDENSING_BOILER, capacity_kw=14.0
        ),  # unit price only in Slovakia
    ]
    rows = compute_capex_breakdown(Country.SLOVAKIA, actions)

    assert [row["action"] for row in rows] == [act.action for act in actions]
    assert sum(row["cost"] for row in rows) == pytest.approx(
        compute_capex(Country.SLOVAKIA, actions)
    )
    for row, act in zip(rows[:2], actions[:2]):
        assert row["quantity"] == (act.area_m2 or act.capacity_kw)
        assert row["cost"] == pytest.approx(row["unit_price"] * row["quantity"])
    fixed = rows[2]
    assert (fixed["unit"], fixed["quantity"]) == (PriceUnit.FIXED, None)
    assert fixed["cost"] == fixed["unit_price"]


# ---------------------------------------------------------------------------
# CAPEX — material filtering
# ---------------------------------------------------------------------------


def test_capex_material_filter_returns_single_variant():
    """When a specific material is provided it should not equal the average of all materials."""
    eps = compute_capex(
        Country.CROATIA, [Measure(Action.WALL_INSULATION, area_m2=1.0, material="EPS")]
    )
    gw = compute_capex(
        Country.CROATIA, [Measure(Action.WALL_INSULATION, area_m2=1.0, material="GW")]
    )
    avg = compute_capex(Country.CROATIA, [Measure(Action.WALL_INSULATION, area_m2=1.0)])
    # All three should be positive
    assert eps > 0 and gw > 0 and avg > 0
    # Average should sit between the two extremes (or at least differ from at least one)
    assert not (eps == gw == avg)


def test_capex_unknown_material_falls_back_to_average():
    """An unrecognised material string should fall back to the average of all variants."""
    avg = compute_capex(Country.CROATIA, [Measure(Action.WALL_INSULATION, area_m2=1.0)])
    fallback = compute_capex(
        Country.CROATIA, [Measure(Action.WALL_INSULATION, area_m2=1.0, material="XYZ")]
    )
    assert pytest.approx(fallback, rel=1e-9) == avg


# ---------------------------------------------------------------------------
# CAPEX — country name normalisation
# ---------------------------------------------------------------------------


def test_capex_czechia_alias():
    c1 = compute_capex("Czechia", [Measure(Action.WALL_INSULATION, area_m2=50.0)])
    c2 = compute_capex(
        Country.CZECH_REPUBLIC, [Measure(Action.WALL_INSULATION, area_m2=50.0)]
    )
    assert pytest.approx(c1, rel=1e-9) == c2


def test_capex_country_name_case_insensitive():
    lower = compute_capex("austria", [Measure(Action.WALL_INSULATION, area_m2=10.0)])
    upper = compute_capex("AUSTRIA", [Measure(Action.WALL_INSULATION, area_m2=10.0)])
    assert pytest.approx(lower, rel=1e-9) == upper


# ---------------------------------------------------------------------------
# OPEX
# ---------------------------------------------------------------------------


def test_opex_heat_pump_austria():
    result = compute_opex(Country.AUSTRIA, [Measure(Action.AIR_WATER_HEAT_PUMP)])
    assert pytest.approx(result, rel=1e-3) == 331.63


def test_opex_insulation_is_zero():
    """Insulation and windows have no OPEX entry — must return 0."""
    actions = [
        Measure(Action.WALL_INSULATION, area_m2=80.0),
        Measure(Action.FLOOR_INSULATION, area_m2=40.0),
        Measure(Action.WINDOWS, area_m2=20.0),
    ]
    assert compute_opex(Country.AUSTRIA, actions) == 0.0


def test_opex_mixed_package_sums_correctly():
    hp = compute_opex(Country.AUSTRIA, [Measure(Action.AIR_WATER_HEAT_PUMP)])
    pv = compute_opex(Country.AUSTRIA, [Measure(Action.PV)])
    combined = compute_opex(
        Country.AUSTRIA, [Measure(Action.AIR_WATER_HEAT_PUMP), Measure(Action.PV)]
    )
    assert pytest.approx(combined, rel=1e-9) == hp + pv


def test_opex_all_actions_no_opex_for_insulation_and_windows():
    """Package with only area-based actions should yield exactly 0 OPEX."""
    actions = [Measure(action, area_m2=1.0) for action in AREA_ACTIONS]
    assert compute_opex(Country.GERMANY, actions) == 0.0


def test_opex_czechia_alias():
    c1 = compute_opex("Czechia", [Measure(Action.PV)])
    c2 = compute_opex(Country.CZECH_REPUBLIC, [Measure(Action.PV)])
    assert pytest.approx(c1, rel=1e-9) == c2


# ---------------------------------------------------------------------------
# Error paths
# ---------------------------------------------------------------------------


def test_capex_unknown_country_raises():
    with pytest.raises(ValueError, match="not supported"):
        compute_capex("Narnia", [Measure(Action.PV, capacity_kw=5.0)])


def test_opex_unknown_country_raises():
    with pytest.raises(ValueError, match="not supported"):
        compute_opex("Westeros", [Measure(Action.AIR_WATER_HEAT_PUMP)])


def test_capex_unknown_action_raises():
    with pytest.raises(ValueError, match="Unknown renovation action"):
        compute_capex(Country.ITALY, [Measure("Magic insulation", area_m2=10.0)])


def test_capex_missing_area_m2_raises():
    with pytest.raises(ValueError, match="area_m2 is required"):
        compute_capex(Country.ITALY, [Measure(Action.WALL_INSULATION)])


def test_capex_missing_capacity_kw_raises():
    with pytest.raises(ValueError, match="capacity_kw is required"):
        compute_capex(Country.ITALY, [Measure(Action.AIR_WATER_HEAT_PUMP)])


def test_capex_empty_actions_returns_zero():
    assert compute_capex(Country.AUSTRIA, []) == 0.0


def test_opex_empty_actions_returns_zero():
    assert compute_opex(Country.AUSTRIA, []) == 0.0
