"""Client-visible behavior of POST /renovation-costs."""

from http import HTTPStatus

import pytest
from fastapi.testclient import TestClient

from relife_financial.app import app
from relife_financial.data.dataset_io import load_costs
from relife_financial.data.enums import AREA_ACTIONS, Action, Country
from relife_financial.models.risk_assessment import EquitySchemeInput, OutputLevel

client = TestClient(app)
PV = {"action": Action.PV, "capacity_kw": 4}
# The shortest assessment that still reports the looked-up costs.
ASSESSMENT = {
    "annual_energy_savings": 1,
    "project_lifetime": 1,
    "output_level": OutputLevel.private,
    "schemes": [EquitySchemeInput().model_dump()],
}


@pytest.fixture(scope="module")
def reference_costs():
    return load_costs()


def _measure(action: Action) -> dict:
    quantity = "area_m2" if action in AREA_ACTIONS else "capacity_kw"
    return {"action": action, quantity: 10}


def _renovation_costs(**request) -> dict:
    response = client.post("/renovation-costs", json=request)
    assert response.status_code == HTTPStatus.OK, response.text
    return response.json()


def _has_price(costs, action: Action) -> bool:
    return any(
        entry.unit_price is not None for entry in costs.capex_by_action.get(action, [])
    )


def _unpriced_measure(reference_costs) -> tuple[Country, Action]:
    return next(
        (country, action)
        for country, costs in reference_costs.items()
        for action in Action
        if not _has_price(costs, action)
    )


@pytest.mark.parametrize("country", Country)
def test_costs_match_what_the_risk_assessment_looks_up(country, reference_costs):
    """Clients moving off /risk-assessment must see the same costs."""
    measures = [
        _measure(action)
        for action in Action
        if _has_price(reference_costs[country], action)
    ]
    response = client.post(
        "/risk-assessment",
        json={**ASSESSMENT, "country": country, "renovation_actions": measures},
    )
    assert response.status_code == HTTPStatus.OK, response.text
    assessed = response.json()["metadata"]

    costs = _renovation_costs(
        investment_country=country,
        maintenance_country=country,
        renovation_actions=measures,
    )

    investments = [
        {"action": row["action"], **row["investment"]}
        for row in costs["renovation_actions"]
    ]
    assert investments == assessed["capex_breakdown"]
    assert costs["investment_total"] == pytest.approx(assessed["capex"])
    assert costs["annual_maintenance_total"] == pytest.approx(
        assessed["annual_maintenance_cost"]
    )


def test_a_missing_price_leaves_the_total_empty_and_keeps_the_other_costs(
    reference_costs,
):
    """One gap in the dataset must not hide the prices we do have."""
    country, unpriced_action = _unpriced_measure(reference_costs)

    costs = _renovation_costs(
        investment_country=country,
        maintenance_country=country,
        renovation_actions=[PV, _measure(unpriced_action)],
    )

    pv, unpriced = costs["renovation_actions"]
    assert pv["investment"]["cost"] > 0
    assert "investment_unavailable" not in pv
    assert unpriced["investment"] is None
    assert unpriced["investment_unavailable"] == "no_price"
    assert costs["investment_total"] is None
    assert costs["annual_maintenance_total"] >= pv["annual_maintenance_cost"] > 0


def test_each_part_is_optional_and_comes_from_its_own_country(reference_costs):
    """A home can use another country's prices and keep its own maintenance."""
    priced_in, maintained_in = Country.SLOVENIA, Country.CROATIA
    pv_without_capacity = {"action": Action.PV}

    investment = _renovation_costs(
        investment_country=priced_in, renovation_actions=[PV]
    )
    maintenance = _renovation_costs(
        maintenance_country=maintained_in, renovation_actions=[pv_without_capacity]
    )
    both = _renovation_costs(
        investment_country=priced_in.iso_code,
        maintenance_country=maintained_in.iso_code,
        renovation_actions=[PV],
    )

    assert "annual_maintenance_total" not in investment
    assert "investment_total" not in maintenance
    assert both["investment_country"] == priced_in.iso_code
    assert both["maintenance_country"] == maintained_in.iso_code
    assert both["investment_total"] == investment["investment_total"]
    assert (
        both["annual_maintenance_total"]
        == maintenance["annual_maintenance_total"]
        == reference_costs[maintained_in].annual_cost_eur[Action.PV]
    )
