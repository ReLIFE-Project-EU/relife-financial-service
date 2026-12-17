"""Client-visible cost behavior of POST /risk-assessment."""

from http import HTTPStatus
from statistics import mean

import pytest
from fastapi.testclient import TestClient

from relife_financial.app import app
from relife_financial.data.dataset_io import load_costs
from relife_financial.data.enums import AREA_ACTIONS, Action, Country, PriceUnit
from relife_financial.models.risk_assessment import EquitySchemeInput, OutputLevel

client = TestClient(app)
COUNTRY = Country.SLOVAKIA
PROJECT = {
    "annual_energy_savings": 1000,
    "project_lifetime": 10,
    "output_level": OutputLevel.private,
    "schemes": [EquitySchemeInput().model_dump()],
}
PV = {"action": Action.PV, "capacity_kw": 4}
BOILER = {"action": Action.CONDENSING_BOILER, "capacity_kw": 14}
WALL = {"action": Action.WALL_INSULATION, "area_m2": 10}
MEASURES = [PV, BOILER, WALL]


@pytest.fixture(scope="module")
def reference_costs():
    return load_costs()


@pytest.fixture(scope="module")
def assessment():
    response = client.post(
        "/risk-assessment",
        json={**PROJECT, "country": COUNTRY, "renovation_actions": MEASURES},
    )
    assert response.status_code == HTTPStatus.OK, response.text
    return response.json()


def test_breakdown_preserves_request_order_and_accounts_for_total_capex(assessment):
    metadata = assessment["metadata"]
    breakdown = metadata["capex_breakdown"]

    assert [row["action"] for row in breakdown] == [item["action"] for item in MEASURES]
    assert sum(row["cost"] for row in breakdown) == pytest.approx(metadata["capex"])


def test_breakdown_uses_reference_prices_for_the_requested_country(
    assessment, reference_costs
):
    quotes = reference_costs[COUNTRY].capex
    for row in assessment["metadata"]["capex_breakdown"]:
        rates = [
            quote.unit_price
            for quote in quotes
            if quote.action == row["action"] and quote.unit_price is not None
        ]
        assert row["unit_price"] == pytest.approx(mean(rates))


def test_only_area_and_capacity_prices_scale_with_quantity(assessment):
    pv, boiler, wall = assessment["metadata"]["capex_breakdown"]

    assert (pv["unit"], pv["quantity"]) == (PriceUnit.PER_KW, PV["capacity_kw"])
    assert pv["cost"] == pytest.approx(pv["unit_price"] * PV["capacity_kw"])
    assert (wall["unit"], wall["quantity"]) == (PriceUnit.PER_M2, WALL["area_m2"])
    assert wall["cost"] == pytest.approx(wall["unit_price"] * WALL["area_m2"])
    assert boiler["unit"] == PriceUnit.FIXED
    assert boiler["quantity"] is None
    assert boiler["cost"] == boiler["unit_price"]


def test_annual_maintenance_includes_each_equipment_charge_once(
    assessment, reference_costs
):
    costs = reference_costs[COUNTRY].annual_cost_eur
    expected = costs[Action.PV] + costs[Action.CONDENSING_BOILER]

    assert assessment["metadata"]["annual_maintenance_cost"] == pytest.approx(expected)


def test_using_the_reported_costs_explicitly_reproduces_the_assessment(assessment):
    """The simulation uses the same costs that the client sees in metadata."""
    costs = assessment["metadata"]
    response = client.post(
        "/risk-assessment",
        json={
            **PROJECT,
            "capex": costs["capex"],
            "annual_maintenance_cost": costs["annual_maintenance_cost"],
        },
    )

    assert response.status_code == HTTPStatus.OK, response.text
    explicit = response.json()
    assert costs["capex_from_lookup"] and costs["opex_from_lookup"]
    assert not explicit["metadata"]["capex_from_lookup"]
    assert not explicit["metadata"]["opex_from_lookup"]
    assert assessment["results"]
    assert explicit["results"] == assessment["results"]


def _missing_price_reason(country: Country, action: Action) -> str:
    quantity = "area_m2" if action in AREA_ACTIONS else "capacity_kw"
    response = client.post(
        "/risk-assessment",
        json={
            **PROJECT,
            "country": country,
            "renovation_actions": [{"action": action, quantity: 10}],
        },
    )

    assert response.status_code == HTTPStatus.BAD_REQUEST, response.text
    detail = response.json()["detail"]
    assert country in detail
    assert action in detail
    # Compare the reasons independently of the two measures' names.
    return detail.replace(country, "").replace(action, "")


def test_clients_can_distinguish_an_unpriced_measure_from_an_absent_one(
    reference_costs,
):
    unpriced_country, unpriced_action = next(
        (country, entry.action)
        for country, costs in reference_costs.items()
        for entry in costs.capex
        if entry.unit_price is None
    )
    absent_country, absent_action = next(
        (country, action)
        for country, costs in reference_costs.items()
        for action in costs.absent
    )

    unpriced_reason = _missing_price_reason(unpriced_country, unpriced_action)
    absent_reason = _missing_price_reason(absent_country, absent_action)
    assert unpriced_reason != absent_reason
