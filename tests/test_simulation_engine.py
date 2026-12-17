"""Tests for the Monte Carlo KPI engine in simulation_engine.py."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "src" / "relife_financial" / "Indicator Modules"))

from simulation_engine import (
    PBP,
    SchemeConfigurationError,
    create_scheme_definitions,
    get_kpi_results,
    prepare_cashflow_inputs,
)


def _p50(capex, scheme):
    results = get_kpi_results(
        capex=capex,
        annual_energy_savings=27400,
        annual_maintenace_cost=2000,
        project_lifetime=20,
        schemes=[scheme],
        n_sims=200,
    )
    return {kpi: values["P50"] for kpi, values in results[scheme[0]]["summary"]["percentiles"].items()}


@pytest.mark.parametrize(
    "scheme",
    [
        ("bank_loan", {"loan_amount": 8500, "term_years": 10}),
        ("green_bond_loan", {"gb_proceeds": 8500, "term_years": 10, "fixed_interest": 0.03, "OM_green": 0}),
    ],
)
def test_full_loan_rounded_to_whole_euros_has_no_roi_or_irr(scheme):
    """#13: a 100% loan rounded to whole euros, with savings above every loan payment."""
    p50 = _p50(8500.40, scheme)
    assert p50["PBP"] == 0
    assert p50["ROI"] is None
    assert p50["IRR"] is None


def test_payback_is_when_cumulative_cash_flow_stays_positive():
    """#13: nothing paid upfront, two years out of pocket, then recovery."""
    assert PBP([0, -30, -30, 40, 40]) == pytest.approx(3.5)


def test_loan_payback_is_not_floored_at_term():
    """#15: an 80% loan pays back in about 8.5 years, inside its 20-year term."""
    assert _p50(60000, ("bank_loan", {"loan_amount": 48000, "term_years": 20}))["PBP"] < 20


@pytest.mark.parametrize(
    "scheme_type, details, principal",
    [
        ("bank_loan", {"loan_amount": 30000, "term_years": 30}, 30000),
        ("green_bond_loan", {"gb_proceeds": 30000, "term_years": 30, "fixed_interest": 0, "OM_green": 0}, 30000),
        ("green_bond_bullet", {"gb_proceeds": 30000, "term_years": 30, "fixed_interest": 0, "OM_green": 0}, 30000),
        ("on_bill", {"term_years": 30, "fixed_interest": 0}, 60000),
        ("epc_guaranteed_savings", {"term_years": 30, "gs": 0}, 60000),
        ("lending_crowdfunding", {"loan_crowd": 30000, "fixed_interest": 0, "term_years": 30, "fee_plat": 0}, 30000),
    ],
)
def test_loan_longer_than_simulation_is_fully_repaid(scheme_type, details, principal):
    """#14: a 30-year loan in a 20-year simulation, with zero rates, prices and O&M."""
    lifetime = 20
    (scheme,) = create_scheme_definitions(
        capex=60000,
        annual_energy_savings=1,
        annual_maintenace_cost=0,
        project_lifetime=lifetime,
        schemes=[(scheme_type, details)],
    )
    zeros = [0.0] * lifetime
    inputs = prepare_cashflow_inputs(scheme["base_inputs"], zeros, zeros, loan_interest_rate=zeros)
    _, _, outflows = scheme["cashflow_function"](**inputs)
    assert sum(outflows[1:]) == pytest.approx(principal)


@pytest.mark.parametrize(
    "scheme_type, details",
    [
        ("bank_loan", {"loan_amount": 55_810.23}),
        ("green_bond_loan", {"gb_proceeds": 55_810.23, "fixed_interest": 0, "OM_green": 0}),
        ("green_bond_bullet", {"gb_proceeds": 55_810.23, "fixed_interest": 0, "OM_green": 0}),
        ("lending_crowdfunding", {"loan_crowd": 60_011, "fee_plat": 0.07, "fixed_interest": 0}),
        ("royalty_crowdfunding", {"loan_crowd": 60_011, "fee_plat": 0.07, "royalty_rate": 0.1}),
    ],
)
def test_financing_one_euro_above_capex_is_rejected(scheme_type, details):
    # €60,011 less 7% is exactly €55,810.23. Float arithmetic can put the excess just below €1.
    with pytest.raises(SchemeConfigurationError, match="cannot exceed capex"):
        create_scheme_definitions(
            capex=55_809.23, annual_energy_savings=1, annual_maintenace_cost=0,
            project_lifetime=10, schemes=[(scheme_type, {**details, "term_years": 10})],
        )


@pytest.mark.parametrize(
    "scheme_type, terms",
    [
        ("lending_crowdfunding", {"fixed_interest": 0}),
        ("royalty_crowdfunding", {"royalty_rate": 0.1}),
    ],
)
@pytest.mark.parametrize(
    "raised, upfront",
    [(60_000, 2400), (62_500, 0), (62_499, 0), (62_501, 0)],
)
def test_crowdfunding_applies_the_capex_limit_after_fees(scheme_type, terms, raised, upfront):
    """€62,500 less 4% covers the project. A €1 change in funding changes the proceeds by €0.96."""
    details = {**terms, "loan_crowd": raised, "fee_plat": 0.04, "term_years": 1}
    (scheme,) = create_scheme_definitions(
        capex=60_000, annual_energy_savings=1, annual_maintenace_cost=0,
        project_lifetime=1, schemes=[(scheme_type, details)],
    )
    inputs = prepare_cashflow_inputs(scheme["base_inputs"], [0], [0])
    flows, inflows, outflows = scheme["cashflow_function"](**inputs)
    assert flows[0] == -upfront
    assert inflows[0] == raised
    assert outflows[0] == raised + upfront
    if scheme_type == "lending_crowdfunding":
        assert outflows[1] == raised


def test_tariff_scales_inflow_percentiles_without_changing_other_market_inputs():
    project = {
        "capex": 60000, "annual_energy_savings": 27400, "annual_maintenace_cost": 2000,
        "project_lifetime": 30, "schemes": [("equity", {})], "n_sims": 64,
    }
    legacy = get_kpi_results(**project)["equity"]["cashflow_distributions"]
    override = get_kpi_results(**project, electricity_tariff_eur_per_kwh=0.30)["equity"]["cashflow_distributions"]

    # All years (including padding after year 18) and risk bands scale together.
    for percentile, inflows in legacy["inflows"].items():
        assert override["inflows"][percentile] == pytest.approx(
            [value * 0.30 / 0.246 for value in inflows], rel=1e-12,
        )
    assert override["outflows"] == legacy["outflows"]
