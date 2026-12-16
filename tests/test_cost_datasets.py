"""Each invalid example changes one rule in an otherwise valid dataset."""

import json
from itertools import product

import pytest
from pydantic import ValidationError

from relife_financial.data.datasets import (
    CAPEX_FILE,
    OPEX_FILE,
    CapexDataset,
    CapexEntry,
    OpexDataset,
)
from relife_financial.data.enums import CAPACITY_ACTIONS, Action, Country, PriceUnit


def test_bundled_files_account_for_every_country_and_measure():
    capex = CapexDataset.load(CAPEX_FILE)
    opex = OpexDataset.load(OPEX_FILE)

    recorded = {entry.key for entry in capex.entries}
    absent = {entry.key for entry in capex.absent}
    assert recorded.isdisjoint(absent)
    assert recorded | absent == set(product(Country, Action))

    assert {row.country for row in opex.entries} == set(Country)
    for row in opex.entries:
        assert row.annual_cost_eur.keys() == CAPACITY_ACTIONS, row.country


@pytest.fixture
def capex():
    return json.loads(CAPEX_FILE.read_bytes())


@pytest.fixture
def opex():
    return json.loads(OPEX_FILE.read_bytes())


@pytest.fixture
def direct_quote(capex):
    # An independent rate avoids failing the listed-price check for unrelated reasons.
    return next(
        row
        for row in capex["entries"]
        if row["unit"] == PriceUnit.PER_KW and row.get("listed_price_eur") is None
    )


@pytest.mark.parametrize(
    "change",
    [
        pytest.param({"country": "Czechia"}, id="request-alias-in-reference-data"),
        pytest.param({"action": "Heat pump"}, id="unknown-action"),
        pytest.param({"unit": "kWh"}, id="unknown-unit"),
        pytest.param({"unit": PriceUnit.PER_M2}, id="area-unit-on-equipment"),
        pytest.param({"unit_price": None}, id="missing-equipment-rate"),
        pytest.param({"unit_price": "100"}, id="string-instead-of-number"),
        pytest.param({"unit_price": -1}, id="negative-price"),
        pytest.param({"source": None}, id="price-without-a-source"),
        pytest.param({"price_typo": 123}, id="misspelled-field"),
    ],
)
def test_invalid_equipment_quote_is_rejected(direct_quote, change):
    with pytest.raises(ValidationError):
        CapexEntry.model_validate({**direct_quote, **change})


@pytest.fixture
def listed_quote(capex):
    return next(row for row in capex["entries"] if row.get("listed_price_eur"))


def test_listed_price_must_agree_with_the_rate_and_reference_power(listed_quote):
    listed_quote["listed_price_eur"] *= 2
    with pytest.raises(ValidationError):
        CapexEntry.model_validate(listed_quote)


@pytest.mark.parametrize("missing", ["power_kw", "listed_price_eur"])
def test_incomplete_equipment_specification_is_rejected(listed_quote, missing):
    del listed_quote[missing]
    with pytest.raises(ValidationError):
        CapexEntry.model_validate(listed_quote)


def test_zero_reference_power_is_rejected_before_price_conversion(listed_quote):
    listed_quote["power_kw"] = 0
    with pytest.raises(ValidationError):
        CapexEntry.model_validate(listed_quote)


def test_an_explicit_price_gap_preserves_the_source_and_specifications(capex):
    quote = next(
        entry
        for entry in capex["entries"]
        if entry["unit"] == PriceUnit.PER_M2
        and entry.get("material")
        and entry.get("thickness_cm")
        and entry.get("source_link")
    )
    quote["unit_price"] = None

    record = CapexEntry.model_validate(quote)

    assert record.unit_price is None
    assert record.material == quote["material"]
    assert record.thickness_cm == quote["thickness_cm"]
    assert record.source == quote["source"]
    assert record.source_link == quote["source_link"]


def test_accidentally_deleting_the_price_field_is_not_a_valid_gap(capex):
    quote = next(
        entry for entry in capex["entries"] if entry["unit"] == PriceUnit.PER_M2
    )
    del quote["unit_price"]

    with pytest.raises(ValidationError):
        CapexEntry.model_validate(quote)


def test_duplicate_materials_that_differ_only_in_case_are_rejected(capex):
    quote = next(row for row in capex["entries"] if row.get("material"))
    capex["entries"].append({**quote, "material": quote["material"].swapcase()})

    with pytest.raises(ValidationError):
        CapexDataset.model_validate(capex)


def test_material_variants_cannot_mix_fixed_and_per_kw_prices(capex, direct_quote):
    alternative = {**direct_quote, "material": "alternative", "unit": PriceUnit.FIXED}
    CapexEntry.model_validate(alternative)
    capex["entries"].append(alternative)

    with pytest.raises(ValidationError):
        CapexDataset.model_validate(capex)


def test_removing_an_action_requires_marking_it_absent(capex):
    country, action = Country.ITALY, Action.PV
    capex["entries"] = [
        row
        for row in capex["entries"]
        if (row["country"], row["action"]) != (country, action)
    ]

    with pytest.raises(ValidationError):
        CapexDataset.model_validate(capex)

    capex["absent"].append({"country": country, "action": action})
    CapexDataset.model_validate(capex)


def test_a_recorded_action_cannot_also_be_absent(capex):
    quote = capex["entries"][0]
    capex["absent"].append({"country": quote["country"], "action": quote["action"]})

    with pytest.raises(ValidationError):
        CapexDataset.model_validate(capex)


@pytest.mark.parametrize(
    "amount",
    [
        pytest.param(-1, id="negative"),
        pytest.param(float("inf"), id="non-finite"),
        pytest.param(False, id="boolean"),
    ],
)
def test_invalid_maintenance_amount_is_rejected(opex, amount):
    opex["entries"][0]["annual_cost_eur"][Action.PV] = amount
    with pytest.raises(ValidationError):
        OpexDataset.model_validate(opex)


def test_area_measures_cannot_have_maintenance_charges(opex):
    costs = opex["entries"][0]["annual_cost_eur"]
    costs[Action.WINDOWS] = costs[Action.PV]
    with pytest.raises(ValidationError):
        OpexDataset.model_validate(opex)


def test_missing_maintenance_charge_cannot_silently_default_to_zero(opex):
    del opex["entries"][0]["annual_cost_eur"][Action.PV]
    with pytest.raises(ValidationError):
        OpexDataset.model_validate(opex)


def test_missing_country_is_rejected(opex):
    opex["entries"].pop()
    with pytest.raises(ValidationError):
        OpexDataset.model_validate(opex)


def test_duplicate_country_cannot_overwrite_maintenance_costs(opex):
    opex["entries"].append(opex["entries"][0])
    with pytest.raises(ValidationError):
        OpexDataset.model_validate(opex)


def test_capex_error_identifies_file_measure_and_invalid_field(tmp_path, capex):
    quote = capex["entries"][0]
    field = "unit_price"
    quote[field] = -1
    path = tmp_path / CAPEX_FILE.name
    path.write_text(json.dumps(capex))

    with pytest.raises(ValueError) as error:
        CapexDataset.load(path)
    for identifier in (path.name, quote["country"], quote["action"], field):
        assert identifier in str(error.value)


def test_opex_error_identifies_file_country_and_missing_action(tmp_path, opex):
    row = opex["entries"][0]
    missing = Action.CONDENSING_BOILER
    del row["annual_cost_eur"][missing]
    path = tmp_path / OPEX_FILE.name
    path.write_text(json.dumps(opex))

    with pytest.raises(ValueError) as error:
        OpexDataset.load(path)
    for identifier in (path.name, row["country"], missing):
        assert identifier in str(error.value)


def test_a_repeated_json_key_cannot_silently_overwrite_a_cost(tmp_path, opex):
    # A dict would discard the duplicate before it reached the JSON loader.
    key = json.dumps(Action.PV)
    raw = json.dumps(opex).replace(f"{key}:", f"{key}: 0, {key}:", 1)
    path = tmp_path / OPEX_FILE.name
    path.write_text(raw)

    with pytest.raises(ValueError) as error:
        OpexDataset.load(path)
    assert Action.PV in str(error.value)
