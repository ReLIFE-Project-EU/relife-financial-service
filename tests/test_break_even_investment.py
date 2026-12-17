"""Break-even investment: what a self-funded renovation could cost and still pay for itself."""

import sys
from http import HTTPStatus
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from relife_financial.app import app

sys.path.insert(
    0,
    str(
        Path(__file__).parent.parent / "src" / "relife_financial" / "Indicator Modules"
    ),
)

from simulation_engine import get_kpi_results

client = TestClient(app)
PROJECT = {
    "annual_energy_savings": 2500,
    "annual_maintenance_cost": 100,
    "project_lifetime": 5,
    "electricity_tariff_eur_per_kwh": 0.25,
}


def test_break_even_investment_is_the_investment_plus_its_npv():
    """Paying exactly the break-even investment leaves a net present value of zero."""
    capex = 6000
    summary = get_kpi_results(
        capex=capex,
        annual_energy_savings=PROJECT["annual_energy_savings"],
        annual_maintenace_cost=PROJECT["annual_maintenance_cost"],
        project_lifetime=PROJECT["project_lifetime"],
        schemes=[("equity", {})],
        n_sims=200,
    )["equity"]["summary"]

    for percentile, npv in summary["percentiles"]["NPV"].items():
        assert summary["break_even_investment"][percentile] == pytest.approx(
            capex + npv
        )


def test_endpoint_matches_the_self_funded_assessment():
    """Asking without an investment gives the figures an assessment reports for own funds."""
    estimate = client.post("/break-even-investment", json=PROJECT)
    assessment = client.post(
        "/risk-assessment",
        json={
            **PROJECT,
            "capex": 6000,
            "output_level": "private",
            "schemes": [{"scheme_type": "equity"}],
        },
    )

    assert estimate.status_code == HTTPStatus.OK, estimate.text
    assert assessment.status_code == HTTPStatus.OK, assessment.text
    assessed = assessment.json()["results"]["equity"]["summary"][
        "break_even_investment"
    ]
    assert estimate.json()["break_even_investment"] == pytest.approx(assessed)
