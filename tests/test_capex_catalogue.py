"""The JSON catalogue is validated before any price is served."""

import json

import pytest
from pydantic import ValidationError
from relife_financial.pricing.catalogue import CATALOGUE_DIR, Catalogue, load_catalogue

EXTRA_THICKNESS = "Wall insulation - additional"


def catalogue_of(**records) -> dict:
    index = json.loads((CATALOGUE_DIR / "price_level_index.json").read_text())
    return {
        "capex_dataset_version": "test",
        "insulation": [],
        "windows": [],
        "equipment": [],
        "price_level_index": index,
        **records,
    }


WALL = {
    "id": "wall",
    "country": "Germany",
    "measure": "Wall insulation",
    "price_eur_per_m2": 100,
}
PV_5_KW = {
    "country": "Germany",
    "measure": "PV",
    "capacity_kw": 5,
    "installed_total_eur": 5000,
    "series": "s",
}


def test_a_record_needs_only_a_country_a_measure_and_a_price():
    Catalogue.model_validate(catalogue_of(insulation=[WALL]))


@pytest.mark.parametrize(
    "records",
    [
        pytest.param(
            {
                "insulation": [
                    {k: v for k, v in WALL.items() if k != "price_eur_per_m2"}
                ]
            },
            id="no price",
        ),
        pytest.param(
            {"insulation": [{**WALL, "country": "Narnia"}]}, id="unknown country"
        ),
        pytest.param(
            {"insulation": [{**WALL, "measure": EXTRA_THICKNESS}]},
            id="extra thickness as a measure",
        ),
        pytest.param(
            {"insulation": [{**WALL, "price_eur_per_m2": float("inf")}]},
            id="infinite price",
        ),
        pytest.param(
            {"insulation": [{**WALL, "thickness_m": 10}]}, id="thickness in centimetres"
        ),
        pytest.param(
            {"insulation": [{**WALL, "conductivity_w_per_mk": 26}]},
            id="inverted conductivity",
        ),
        pytest.param(
            {"insulation": [{**WALL, "base_layer": "missing"}]},
            id="base layer does not exist",
        ),
        pytest.param({"insulation": [WALL, WALL]}, id="duplicate id"),
        pytest.param(
            {"equipment": [{"id": "e", "country": "Germany", "measure": "PV"}]},
            id="equipment without a price",
        ),
        pytest.param(
            {"equipment": [{**PV_5_KW, "id": "a"}, {**PV_5_KW, "id": "b"}]},
            id="series prices one capacity twice",
        ),
    ],
)
def test_invalid_records_are_rejected(records):
    with pytest.raises(ValidationError):
        Catalogue.model_validate(catalogue_of(**records))


def test_non_finite_numbers_in_a_file_are_rejected(tmp_path):
    for source in CATALOGUE_DIR.glob("*.json"):
        (tmp_path / source.name).write_text(
            source.read_text(encoding="utf-8"), encoding="utf-8"
        )
    windows = tmp_path / "windows.json"
    windows.write_text(windows.read_text().replace("505.77", "NaN", 1))

    with pytest.raises(ValueError, match="non-finite"):
        load_catalogue(tmp_path)
