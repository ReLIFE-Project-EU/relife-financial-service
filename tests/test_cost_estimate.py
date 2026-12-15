"""
HTTP contract of POST /cost-estimate, and of the prices /risk-assessment uses.

Part 1 isolates each pricing rule on a small catalogue written in the test.
Part 2 runs on the bundled catalogue: the worked examples of the pricing spec
(issue #20) and the prices the service gave before it. Its expected amounts
are workbook prices, so a test there changes only when that record changes.
"""

import httpx
import pytest
from relife_financial.app import app
from relife_financial.pricing.catalogue import (
    COUNTRIES,
    EQUIPMENT_MEASURES,
    MEASURES,
    Catalogue,
    get_catalogue,
)
from relife_financial.services import risk_assessment as risk_service


async def post(path: str, payload: dict) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post(path, json=payload)


async def estimate(country: str, *actions: dict, **totals) -> dict:
    """The cost estimate of a package."""
    response = await post(
        "/cost-estimate",
        {"country": country, "renovation_actions": list(actions), **totals},
    )
    assert response.status_code == 200, response.text
    return response.json()


async def price(country: str, action: dict) -> dict:
    """The breakdown row of a single measure."""
    return (await estimate(country, action))["capex_breakdown"][0]


# ===========================================================================
# Part 1: each rule on a small catalogue
# ===========================================================================


@pytest.fixture
def catalogue_with():
    """Serve only the given records. The price level index stays the real one."""

    def install(*, windows=(), equipment=()):
        catalogue = Catalogue.model_validate(
            {
                "capex_dataset_version": "test",
                "insulation": [],
                "windows": list(windows),
                "equipment": list(equipment),
                "price_level_index": get_catalogue().price_level_index.model_dump(),
            }
        )
        app.dependency_overrides[get_catalogue] = lambda: catalogue

    yield install
    app.dependency_overrides.clear()


def boiler(id, country, capacity, total, **extra):
    return {
        "id": id,
        "country": country,
        "measure": "Condensing boiler",
        "capacity_kw": capacity,
        "installed_total_eur": total,
        **extra,
    }


def window(id, country, price, u_value=None, **extra):
    return {
        "id": id,
        "country": country,
        "measure": "Windows",
        "price_eur_per_m2": price,
        "u_value_w_per_m2k": u_value,
        **extra,
    }


async def test_windows_price_the_cheapest_one_that_meets_the_target(catalogue_with):
    catalogue_with(
        windows=[
            window("cheap-but-leaky", "Spain", 100, 2.0),
            window("just-short", "Spain", 300, 1.5),  # within 10% of 1.4
            window("better", "Spain", 500, 1.0),
            window("unknown", "Spain", 50),
        ]
    )

    row = await price(
        "Spain", {"action": "Windows", "area_m2": 10, "target_u_value": 1.4}
    )

    assert row["method"] == "local_price"
    assert row["cost"] == pytest.approx(3000)
    assert row["priced_specification"]["achieved_u_value"] == 1.5


async def test_requested_material_restricts_the_options(catalogue_with):
    catalogue_with(
        windows=[
            window("pvc", "Spain", 300, 1.2, material="PVC"),
            window("wood", "Spain", 500, 1.2, material="Wood"),
        ]
    )

    row = await price(
        "Spain",
        {
            "action": "Windows",
            "area_m2": 1,
            "target_u_value": 1.4,
            "material": "wood",
        },
    )

    assert row["unit_price"] == 500
    assert row["priced_specification"]["material"] == "Wood"


async def test_comparable_countries_give_the_median_adjusted_price(catalogue_with):
    """Spec example: €8,650 in Germany (index 150.0) is €4,856 in Spain (84.2)."""
    catalogue_with(
        equipment=[
            boiler("es", "Spain", 20, 3375),
            boiler(
                "de-30", "Germany", 30, 7400, series="de", source="A German catalogue"
            ),
            boiler(
                "de-60", "Germany", 60, 9900, series="de", source="A German catalogue"
            ),
            boiler("fr", "France", 45, 5000),  # 5000 × 84.2 / 100.3 = 4197
            boiler("it", "Italy", 45, 6000),  # 6000 × 84.2 / 78.4 = 6444
        ]
    )

    body = await estimate("Spain", {"action": "Condensing boiler", "capacity_kw": 45})
    row = body["capex_breakdown"][0]

    assert row["method"] == "comparable_countries"
    assert row["cost"] == pytest.approx(8650 * 84.2 / 150.0)
    assert "3 other countries" in row["reason"]
    assert "The median is the price of Germany." in row["reason"]
    assert row["source"] == "A German catalogue"
    assert (
        "Spain's published sizes do not cover the requested capacity" in row["reason"]
    )
    assert body["includes_comparable_countries"] is True


async def test_prices_without_installation_are_not_comparable(catalogue_with):
    catalogue_with(
        equipment=[
            boiler("es", "Spain", 20, 3375),
            boiler("de", "Germany", 45, 8650),
            boiler("fr", "France", 45, 5000),
            boiler("it", "Italy", 45, 6000, includes_installation=False),
        ]
    )

    row = await price("Spain", {"action": "Condensing boiler", "capacity_kw": 45})

    # Two countries are left, so Spain's own rate applies: 3375 / 20 per kW.
    assert row["method"] == "rough_estimate"
    assert row["cost"] == pytest.approx(45 * 168.75)
    assert "fewer than 3 other countries" in row["reason"]


async def test_price_that_does_not_say_what_it_covers_stays_a_rough_local_estimate(
    catalogue_with,
):
    """Spain's own price is kept even though three countries could lend theirs."""
    catalogue_with(
        windows=[
            window("es", "Spain", 300),
            window("de", "Germany", 600, 1.0),
            window("fr", "France", 500, 1.3),
            window("it", "Italy", 400, 1.1),
        ]
    )

    row = await price(
        "Spain", {"action": "Windows", "area_m2": 10, "target_u_value": 1.4}
    )

    assert row["method"] == "rough_estimate"
    assert row["cost"] == pytest.approx(3000)
    assert "Spain's price does not state the U-value of its window" in row["reason"]


# ===========================================================================
# Part 2: the bundled catalogue
# ===========================================================================

GERMAN_WALL = {
    "action": "Wall insulation",
    "area_m2": 100,
    "baseline_u_value": 2.0,
    "target_u_value": 0.25,
}  # €204.12/m², see below


# --- Insulation ------------------------------------------------------------


async def test_wall_gets_extra_thickness_when_the_base_layer_falls_short():
    """Spec example: a German wall from 2.00 to 0.25 needs 12 cm, at €204.12/m²."""
    row = await price("Germany", GERMAN_WALL)

    assert row["method"] == "local_estimate"
    assert (row["unit_price"], row["unit"]) == (pytest.approx(204.12), "EUR/m2")
    assert row["cost"] == pytest.approx(20412.0)
    assert row["priced_specification"]["thickness_m"] == pytest.approx(0.12)
    assert row["priced_specification"]["achieved_u_value"] == pytest.approx(
        0.24, abs=0.005
    )
    assert "Koch" in row["source"]


async def test_wall_uses_the_base_layer_alone_when_it_reaches_the_target():
    """Germany's 10 cm of λ 0.033 adds R 3.03: enough from 1.0 to a target of 0.30."""
    row = await price(
        "Germany",
        {
            "action": "Wall insulation",
            "area_m2": 10,
            "baseline_u_value": 1.0,
            "target_u_value": 0.30,
        },
    )

    assert row["method"] == "local_price"
    assert row["unit_price"] == pytest.approx(195.34)
    assert row["priced_specification"]["thickness_m"] == pytest.approx(0.10)


async def test_extra_thickness_is_never_stacked_beyond_a_real_layer():
    """A target no layer can reach falls through to the rough estimate."""
    row = await price(
        "Germany",
        {
            "action": "Wall insulation",
            "area_m2": 10,
            "baseline_u_value": 1.0,
            "target_u_value": 0.001,
        },
    )

    assert row["method"] == "rough_estimate"
    assert row["cost"] == pytest.approx(1953.4)
    assert "does not reach the target U-value" in row["reason"]


async def test_surface_already_within_10_percent_of_its_target_costs_nothing():
    row = await price(
        "Germany",
        {
            "action": "Roof insulation - Accessible",
            "area_m2": 80,
            "baseline_u_value": 0.22,
            "target_u_value": 0.20,
        },
    )

    assert (row["method"], row["cost"]) == ("no_work_needed", 0.0)


async def test_request_without_u_values_gets_a_marked_rough_estimate():
    """Austria's wall price is €154.31/m²: the amount the service gave before."""
    body = await estimate("Austria", {"action": "Wall insulation", "area_m2": 120})
    row = body["capex_breakdown"][0]

    assert row["method"] == "rough_estimate"
    assert row["rough_estimate"] is True
    assert row["cost"] == pytest.approx(154.31 * 120)
    assert "does not give the U-values" in row["reason"]
    assert body["includes_rough_estimate"] is True


@pytest.mark.parametrize(
    "material, per_m2",
    [
        ("EPS", 34.60),  # Croatia's EPS wall
        ("XYZ", 32.19),  # unknown: the average of its EPS, MW and GW walls
    ],
)
async def test_rough_estimate_uses_the_material_or_the_average_of_all(material, per_m2):
    row = await price(
        "Croatia", {"action": "Wall insulation", "area_m2": 1, "material": material}
    )

    assert row["cost"] == pytest.approx(per_m2)


# --- Equipment -------------------------------------------------------------


async def test_capacity_between_two_sizes_is_interpolated_on_installed_totals():
    """Spec example: German boilers cost €7,400 at 30 kW and €9,900 at 60 kW."""
    row = await price("Germany", {"action": "Condensing boiler", "capacity_kw": 45})

    assert row["method"] == "local_estimate"
    assert (row["cost"], row["unit"]) == (pytest.approx(8650), "EUR")
    assert (row["price_year"], row["includes_vat"], row["includes_installation"]) == (
        2023,
        False,
        True,
    )


async def test_capacity_below_the_smallest_size_gets_that_size_total():
    """Spec example: an 8 kW German boiler is estimated at the 10 kW price."""
    row = await price("Germany", {"action": "Condensing boiler", "capacity_kw": 8})

    assert row["method"] == "local_estimate"
    assert row["cost"] == pytest.approx(7100)


async def test_capacity_above_a_series_is_never_extrapolated():
    """Above 110 kW, Germany falls back to the largest size's rate: 17,800 / 110."""
    row = await price("Germany", {"action": "Condensing boiler", "capacity_kw": 220})

    assert row["method"] == "rough_estimate"
    assert row["cost"] == pytest.approx(35600)
    assert "do not cover the requested capacity" in row["reason"]


async def test_capacity_within_10_percent_of_a_published_size_gets_its_total():
    """Austria publishes a 7 kW heat pump at €12,193.37."""
    row = await price("Austria", {"action": "Air-water Heat Pump", "capacity_kw": 7.5})

    assert row["method"] == "local_price"
    assert row["cost"] == pytest.approx(12193.37)


async def test_fixed_price_without_a_capacity_is_never_returned():
    """Slovakia's boiler is a fixed €1,725: it cannot be matched or scaled to 14 kW."""
    row = await price("Slovakia", {"action": "Condensing boiler", "capacity_kw": 14})

    assert (row["method"], row["cost"]) == ("unavailable", None)
    assert "fixed amount with no capacity" in row["reason"]


# --- User prices and totals ------------------------------------------------


async def test_user_price_replaces_the_estimate_of_its_measure():
    pump = {"action": "Air-water Heat Pump", "capacity_kw": 12, "user_price_eur": 12000}

    body = await estimate("Germany", GERMAN_WALL, pump)

    assert body["capex_breakdown"][1]["method"] == "user_price"
    assert body["capex"] == pytest.approx(20412 + 12000)


async def test_user_price_clears_the_rough_estimate_flag():
    pump = {"action": "Air-water Heat Pump", "capacity_kw": 12}  # rough in Austria

    estimated = await estimate("Austria", pump)
    quoted = await estimate("Austria", {**pump, "user_price_eur": 12000})

    assert estimated["includes_rough_estimate"] is True
    assert quoted["includes_rough_estimate"] is False


async def test_package_quote_replaces_the_totals():
    body = await estimate(
        "Germany", GERMAN_WALL, capex=9000, annual_maintenance_cost=120
    )

    assert (body["capex"], body["annual_maintenance_cost"]) == (9000, 120)


async def test_missing_price_makes_the_total_null_and_never_counts_as_zero():
    body = await estimate(
        "Slovakia",
        {"action": "Wall insulation", "area_m2": 50},  # €77.31/m²
        {"action": "Condensing boiler", "capacity_kw": 14},  # no price
    )

    assert body["capex_breakdown"][0]["cost"] == pytest.approx(50 * 77.31)
    assert body["capex_breakdown"][1]["cost"] is None
    assert body["capex"] is None
    assert "Condensing boiler" in body["capex_reason"]


async def test_missing_quantity_leaves_the_price_blank():
    row = await price("Italy", {"action": "PV"})

    assert (row["method"], row["cost"]) == ("unavailable", None)
    assert "capacity_kw is required" in row["reason"]


async def test_maintenance_is_the_yearly_cost_of_the_equipment():
    """Austria: €331.63 for a heat pump, €95.62 for PV, nothing for insulation."""
    body = await estimate(
        "Austria",
        {"action": "Air-water Heat Pump", "capacity_kw": 7},
        {"action": "PV", "capacity_kw": 5},
        {"action": "Wall insulation", "area_m2": 10},
    )

    assert body["annual_maintenance_cost"] == pytest.approx(331.63 + 95.62, abs=0.01)


async def test_every_estimate_carries_the_dataset_version():
    body = await estimate("Austria", {"action": "PV", "capacity_kw": 5})

    assert body["capex_dataset_version"] == get_catalogue().capex_dataset_version


# --- Requests --------------------------------------------------------------


@pytest.mark.parametrize(
    "sent, country", [("czechia", "Czech Republic"), ("AUSTRIA", "Austria")]
)
async def test_country_names_ignore_case_and_accept_czechia(sent, country):
    assert (await estimate(sent, {"action": "PV", "capacity_kw": 5}))[
        "country"
    ] == country


@pytest.mark.parametrize(
    "country, action",
    [
        pytest.param(
            "Narnia", {"action": "PV", "capacity_kw": 5}, id="unknown country"
        ),
        pytest.param(
            "Italy", {"action": "Magic insulation", "area_m2": 1}, id="unknown measure"
        ),
        pytest.param(
            "Italy",
            {"action": "Wall insulation - additional", "area_m2": 1},
            id="extra thickness as a measure",
        ),
        pytest.param(
            "Italy", {"action": "PV", "capacity_kw": 1e308}, id="absurd capacity"
        ),
        pytest.param("Italy", None, id="no measures"),
    ],
)
async def test_invalid_requests_are_rejected(country, action):
    payload = {"country": country, "renovation_actions": [action] if action else []}

    assert (await post("/cost-estimate", payload)).status_code == 422


# --- Nothing priced before loses its price ---------------------------------

# Country and measure pairs that had no usable price before this catalogue.
NEVER_PRICED = {
    ("Belgium", "Floor insulation"),
    ("Romania", "Floor insulation"),
    ("Croatia", "Condensing boiler"),
    *(
        (country, "Roof insulation - Makeover")
        for country in (
            "Bulgaria",
            "Czech Republic",
            "Denmark",
            "Estonia",
            "France",
            "Latvia",
            "Poland",
            "Slovakia",
        )
    ),
    # A fixed amount with no capacity: no rule returns it.
    ("Slovakia", "Condensing boiler"),
}


async def test_the_231_combinations_priced_before_still_get_a_price():
    """Requests as the service received them before: a quantity, no U-values."""
    package = [
        {
            "action": m,
            **({"capacity_kw": 10} if m in EQUIPMENT_MEASURES else {"area_m2": 100}),
        }
        for m in MEASURES
    ]
    unpriced = set()
    for country in COUNTRIES:
        for row in (await estimate(country, *package))["capex_breakdown"]:
            if not row["cost"]:
                unpriced.add((country, row["action"]))

    assert len(COUNTRIES) * len(MEASURES) - len(NEVER_PRICED) == 231
    # New data may price more pairs, never fewer.
    assert unpriced <= NEVER_PRICED


# ===========================================================================
# /risk-assessment uses the same prices
# ===========================================================================

RISK = {
    "annual_energy_savings": 27400,
    "project_lifetime": 20,
    "output_level": "private",
    "schemes": [{"scheme_type": "equity"}],
    "indicators": ["NPV"],
}
UNPRICED_PACKAGE = {
    "country": "Slovakia",
    "renovation_actions": [{"action": "Condensing boiler", "capacity_kw": 14}],
}


@pytest.fixture
def small_simulation(monkeypatch):
    """Keep the real HTTP/service/engine path, with fewer Monte Carlo draws."""
    engine = risk_service.get_kpi_results
    monkeypatch.setattr(
        risk_service,
        "get_kpi_results",
        lambda **kwargs: engine(**{**kwargs, "n_sims": 64}),
    )


async def test_risk_assessment_prices_omitted_costs_like_the_cost_estimate(
    small_simulation,
):
    package = {
        "country": "Germany",
        "renovation_actions": [
            GERMAN_WALL,
            {"action": "Condensing boiler", "capacity_kw": 45},
            {"action": "PV", "capacity_kw": 5, "user_price_eur": 6000},
        ],
    }

    costs = (await post("/cost-estimate", package)).json()
    risk = await post("/risk-assessment", {**RISK, **package})

    assert risk.status_code == 200, risk.text
    metadata = risk.json()["metadata"]
    assert metadata["capex"] == costs["capex"] == pytest.approx(20412 + 8650 + 6000)
    assert metadata["annual_maintenance_cost"] == costs["annual_maintenance_cost"]
    assert metadata["capex_breakdown"] == costs["capex_breakdown"]
    assert metadata["capex_dataset_version"] == costs["capex_dataset_version"]
    assert (metadata["capex_from_lookup"], metadata["opex_from_lookup"]) == (True, True)


async def test_risk_assessment_rejects_an_unknown_capex_before_simulating(monkeypatch):
    monkeypatch.setattr(
        risk_service,
        "get_kpi_results",
        lambda **kwargs: pytest.fail("An unknown CAPEX reached the simulation engine"),
    )

    response = await post("/risk-assessment", {**RISK, **UNPRICED_PACKAGE})

    assert response.status_code == 400
    assert "CAPEX is unknown" in response.json()["detail"]


async def test_risk_assessment_keeps_a_supplied_capex(small_simulation):
    response = await post(
        "/risk-assessment", {**RISK, **UNPRICED_PACKAGE, "capex": 60000}
    )

    assert response.status_code == 200, response.text
    metadata = response.json()["metadata"]
    assert (metadata["capex"], metadata["capex_from_lookup"]) == (60000, False)
    assert "capex_breakdown" not in metadata
