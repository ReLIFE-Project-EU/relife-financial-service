"""Each invalid example changes one rule in an otherwise valid dataset."""

import json
import shutil

import pytest
from pydantic import ValidationError

from relife_financial.data.dataset_io import COUNTRIES_DIR, load_costs
from relife_financial.data.datasets import CapexEntry, CountryCosts
from relife_financial.data.enums import CAPACITY_ACTIONS, Action, Country, PriceUnit

CROATIA_FILE = f"{Country.CROATIA.iso_code}.json"
ITALY_FILE = f"{Country.ITALY.iso_code}.json"


def test_bundled_files_account_for_every_country_and_measure():
    countries = load_costs()

    assert countries.keys() == set(Country)
    for country, costs in countries.items():
        assert costs.country == country
        recorded = {entry.action for entry in costs.capex}
        assert recorded.isdisjoint(costs.absent), country
        assert recorded | set(costs.absent) == set(Action), country
        assert costs.annual_cost_eur.keys() == CAPACITY_ACTIONS, country


@pytest.fixture
def country_data():
    """Croatia has material variants, direct rates and equipment with power ratings."""
    return json.loads((COUNTRIES_DIR / CROATIA_FILE).read_bytes())


@pytest.mark.parametrize("name", ["Czechia", Country.CROATIA.iso_code])
def test_reference_data_requires_a_canonical_country_name(country_data, name):
    country_data["country"] = name
    with pytest.raises(ValidationError):
        CountryCosts.model_validate(country_data)


@pytest.fixture
def direct_quote(country_data):
    # An independent rate avoids failing the listed-price check for unrelated reasons.
    return next(
        row
        for row in country_data["capex"]
        if row["unit"] == PriceUnit.PER_KW and row.get("listed_price_eur") is None
    )


@pytest.mark.parametrize(
    "change",
    [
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
def listed_quote(country_data):
    return next(row for row in country_data["capex"] if row.get("listed_price_eur"))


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


def _material_quote(country_data):
    """Return a row from the document so edits are included in file-level tests."""
    for quote in country_data["capex"]:
        if quote["unit"] == PriceUnit.PER_M2 and quote.get("material"):
            return quote
    raise AssertionError("The sample needs an area quote with a named material.")


def test_an_explicit_price_gap_preserves_the_source_and_specifications(country_data):
    quote = next(
        entry
        for entry in country_data["capex"]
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


def test_accidentally_deleting_the_price_field_is_not_a_valid_gap(country_data):
    quote = _material_quote(country_data)
    del quote["unit_price"]

    with pytest.raises(ValidationError):
        CapexEntry.model_validate(quote)


def test_duplicate_materials_that_differ_only_in_case_are_rejected(country_data):
    quote = _material_quote(country_data)
    duplicate = {**quote, "material": quote["material"].swapcase()}
    country_data["capex"].append(duplicate)

    with pytest.raises(ValidationError):
        CountryCosts.model_validate(country_data)


def test_material_variants_cannot_mix_fixed_and_per_kw_prices(
    country_data, direct_quote
):
    alternative = {**direct_quote, "material": "alternative", "unit": PriceUnit.FIXED}
    CapexEntry.model_validate(alternative)
    country_data["capex"].append(alternative)

    with pytest.raises(ValidationError):
        CountryCosts.model_validate(country_data)


@pytest.fixture
def country_without_pv(country_data):
    country_data["capex"] = [
        row for row in country_data["capex"] if row["action"] != Action.PV
    ]
    return country_data


def test_removing_an_action_requires_marking_it_absent(country_without_pv):
    with pytest.raises(ValidationError):
        CountryCosts.model_validate(country_without_pv)

    country_without_pv["absent"].append(Action.PV)
    CountryCosts.model_validate(country_without_pv)


def test_a_recorded_action_cannot_also_be_absent(country_data):
    recorded_action = country_data["capex"][0]["action"]
    country_data["absent"].append(recorded_action)

    with pytest.raises(ValidationError):
        CountryCosts.model_validate(country_data)


def test_an_action_cannot_be_marked_absent_twice(country_without_pv):
    country_without_pv["absent"].extend([Action.PV, Action.PV])

    with pytest.raises(ValidationError):
        CountryCosts.model_validate(country_without_pv)


@pytest.mark.parametrize(
    "amount",
    [
        pytest.param(-1, id="negative"),
        pytest.param(float("inf"), id="non-finite"),
        pytest.param(False, id="boolean"),
    ],
)
def test_invalid_maintenance_amount_is_rejected(country_data, amount):
    country_data["annual_cost_eur"][Action.PV] = amount
    with pytest.raises(ValidationError):
        CountryCosts.model_validate(country_data)


def test_area_measures_cannot_have_maintenance_charges(country_data):
    costs = country_data["annual_cost_eur"]
    costs[Action.WINDOWS] = costs[Action.PV]
    with pytest.raises(ValidationError):
        CountryCosts.model_validate(country_data)


def test_missing_maintenance_charge_cannot_silently_default_to_zero(country_data):
    del country_data["annual_cost_eur"][Action.PV]
    with pytest.raises(ValidationError):
        CountryCosts.model_validate(country_data)


@pytest.fixture
def country_dir(tmp_path):
    """Keep the other countries valid when exercising file-level checks."""
    return shutil.copytree(COUNTRIES_DIR, tmp_path / "countries")


def test_missing_country_file_is_reported(country_dir):
    (country_dir / CROATIA_FILE).unlink()

    with pytest.raises(ValueError) as error:
        load_costs(country_dir)
    assert CROATIA_FILE in str(error.value)


def test_country_codes_in_filenames_must_be_uppercase(country_dir):
    (country_dir / CROATIA_FILE).rename(country_dir / CROATIA_FILE.lower())

    with pytest.raises(ValueError) as error:
        load_costs(country_dir)
    assert CROATIA_FILE in str(error.value)


def test_unexpected_country_file_cannot_be_silently_ignored(country_dir):
    extra = country_dir / "backup.json"
    shutil.copyfile(country_dir / CROATIA_FILE, extra)

    with pytest.raises(ValueError) as error:
        load_costs(country_dir)
    assert extra.name in str(error.value)


def test_replacing_one_country_with_a_duplicate_is_rejected(country_dir):
    shutil.copyfile(country_dir / ITALY_FILE, country_dir / CROATIA_FILE)

    with pytest.raises(ValueError) as error:
        load_costs(country_dir)
    assert CROATIA_FILE in str(error.value)
    assert Country.ITALY in str(error.value)


def test_swapped_files_are_rejected_even_when_all_countries_are_present(country_dir):
    croatia = country_dir / CROATIA_FILE
    italy = country_dir / ITALY_FILE
    croatian_costs = croatia.read_bytes()
    croatia.write_bytes(italy.read_bytes())
    italy.write_bytes(croatian_costs)

    with pytest.raises(ValueError):
        load_costs(country_dir)


def test_capex_error_identifies_the_invalid_material_price(country_dir, country_data):
    quote = _material_quote(country_data)
    price_field = "unit_price"
    quote[price_field] = -1
    path = country_dir / CROATIA_FILE
    path.write_text(json.dumps(country_data))

    with pytest.raises(ValueError) as error:
        load_costs(country_dir)
    message = str(error.value)
    assert path.name in message
    assert country_data["country"] in message
    assert quote["action"] in message
    assert quote["material"] in message
    assert price_field in message


def test_opex_error_identifies_file_country_and_missing_action(
    country_dir, country_data
):
    missing = Action.CONDENSING_BOILER
    del country_data["annual_cost_eur"][missing]
    path = country_dir / CROATIA_FILE
    path.write_text(json.dumps(country_data))

    with pytest.raises(ValueError) as error:
        load_costs(country_dir)
    message = str(error.value)
    assert path.name in message
    assert country_data["country"] in message
    assert missing in message


def test_a_repeated_json_key_cannot_silently_overwrite_a_cost(
    country_dir, country_data
):
    # A dict would discard the duplicate before it reached the JSON loader.
    path = country_dir / CROATIA_FILE
    key = json.dumps(Action.PV)
    raw = json.dumps(country_data).replace(f"{key}:", f"{key}: 0, {key}:", 1)
    path.write_text(raw)

    with pytest.raises(ValueError) as error:
        load_costs(country_dir)
    assert Action.PV in str(error.value)
