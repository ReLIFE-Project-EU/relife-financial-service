"""
The CAPEX catalogue: price records kept in versioned JSON files.

Every record needs a country, a measure and a price in euros. Everything else
is optional: ``None`` means unknown, and an unknown field never excludes a
record. It only decides which pricing rule can return it.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal, Optional, get_args

from fastapi import Depends
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

CATALOGUE_DIR = Path(__file__).parent.parent / "data" / "capex"

COUNTRIES: tuple[str, ...] = (
    "Austria",
    "Belgium",
    "Bulgaria",
    "Croatia",
    "Cyprus",
    "Czech Republic",
    "Denmark",
    "Estonia",
    "Finland",
    "France",
    "Germany",
    "Greece",
    "Hungary",
    "Ireland",
    "Italy",
    "Latvia",
    "Lithuania",
    "Luxembourg",
    "Malta",
    "Netherlands",
    "Poland",
    "Portugal",
    "Romania",
    "Slovakia",
    "Slovenia",
    "Spain",
    "Sweden",
)

InsulationMeasure = Literal[
    "Wall insulation",
    "Roof insulation - Accessible",
    "Roof insulation - Makeover",
    "Floor insulation",
]
WindowMeasure = Literal["Windows"]
EquipmentMeasure = Literal[
    "Air-water Heat Pump",
    "Condensing boiler",
    "PV",
    "Solar thermal panels",
]

INSULATION_MEASURES: tuple[str, ...] = get_args(InsulationMeasure)
WINDOW_MEASURES: tuple[str, ...] = get_args(WindowMeasure)
EQUIPMENT_MEASURES: tuple[str, ...] = get_args(EquipmentMeasure)
MEASURES: tuple[str, ...] = INSULATION_MEASURES + WINDOW_MEASURES + EQUIPMENT_MEASURES

# No insulation layer is thicker than this. It catches centimetres in a record
# and stops extra thickness from being stacked without end.
MAX_LAYER_THICKNESS_M = 1.5


def canonical_country(name: str) -> Optional[str]:
    """The catalogue spelling of a country name, or None if unsupported."""
    key = name.strip().lower()
    if key == "czechia":
        key = "czech republic"
    return next((c for c in COUNTRIES if c.lower() == key), None)


class _Record(BaseModel):
    """Fields shared by every price record."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    id: str = Field(min_length=1)
    country: str
    region: Optional[str] = None
    price_year: Optional[int] = Field(default=None, ge=1990, le=2100)
    includes_vat: Optional[bool] = None
    includes_installation: Optional[bool] = None
    source: Optional[str] = None
    source_link: Optional[str] = None
    source_location: Optional[str] = Field(
        default=None, description="Page, table or cell of the source, where known."
    )

    @field_validator("country")
    @classmethod
    def _known_country(cls, value: str) -> str:
        if value not in COUNTRIES:
            raise ValueError(f"unknown country '{value}'")
        return value


class InsulationRecord(_Record):
    """An installed insulation layer, or the extra thickness added to one."""

    measure: InsulationMeasure
    price_eur_per_m2: float = Field(gt=0)
    material: Optional[str] = None
    # Upper bounds catch centimetres and inverted conductivity units.
    thickness_m: Optional[float] = Field(default=None, gt=0, lt=MAX_LAYER_THICKNESS_M)
    conductivity_w_per_mk: Optional[float] = Field(default=None, gt=0, lt=1)
    base_layer: Optional[str] = Field(
        default=None,
        description=(
            "For an extra-thickness price: the id of the base layer it adds to. "
            "The price is then per increment of `thickness_m`."
        ),
    )


class WindowRecord(_Record):
    """An installed window."""

    measure: WindowMeasure
    price_eur_per_m2: float = Field(gt=0)
    material: Optional[str] = None
    u_value_w_per_m2k: Optional[float] = Field(default=None, gt=0, lt=10)


class EquipmentRecord(_Record):
    """Installed equipment: a total for one capacity, or a price per kW."""

    measure: EquipmentMeasure
    installed_total_eur: Optional[float] = Field(default=None, gt=0)
    price_eur_per_kw: Optional[float] = Field(default=None, gt=0)
    capacity_kw: Optional[float] = Field(default=None, gt=0, description="kWp for PV.")
    rating_conditions: Optional[str] = None
    series: Optional[str] = Field(
        default=None,
        description=(
            "The prices one source gives for the same equipment in one "
            "country, one per capacity. Sizes inside a series are interpolated."
        ),
    )

    @model_validator(mode="after")
    def _has_a_price(self) -> EquipmentRecord:
        if self.installed_total_eur is None and self.price_eur_per_kw is None:
            raise ValueError("needs installed_total_eur or price_eur_per_kw")
        if self.series and (
            self.capacity_kw is None or self.installed_total_eur is None
        ):
            raise ValueError(
                "a series record needs capacity_kw and installed_total_eur"
            )
        return self

    @property
    def rate_eur_per_kw(self) -> Optional[float]:
        """Price per kW: the recorded one, else the total over its capacity."""
        if self.price_eur_per_kw is not None:
            return self.price_eur_per_kw
        if self.capacity_kw is not None:
            return self.installed_total_eur / self.capacity_kw
        return None


class PriceLevelIndex(BaseModel):
    """Eurostat's price level index for residential buildings (EU27 = 100)."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    dataset: str
    category: str
    indicator: str
    year: int
    values: dict[str, float]

    @field_validator("values")
    @classmethod
    def _covers_every_country(cls, values: dict[str, float]) -> dict[str, float]:
        if set(values) != set(COUNTRIES):
            raise ValueError("the index must cover exactly the 27 supported countries")
        if any(v <= 0 for v in values.values()):
            raise ValueError("index values must be positive")
        return values


class Catalogue(BaseModel):
    """Every price record, the price level index and the dataset version."""

    model_config = ConfigDict(extra="forbid")

    capex_dataset_version: str = Field(min_length=1)
    insulation: list[InsulationRecord]
    windows: list[WindowRecord]
    equipment: list[EquipmentRecord]
    price_level_index: PriceLevelIndex

    @model_validator(mode="after")
    def _records_are_consistent(self) -> Catalogue:
        ids = [r.id for r in (*self.insulation, *self.windows, *self.equipment)]
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if duplicates:
            raise ValueError(f"duplicate record ids: {duplicates}")

        layers = {r.id: r for r in self.insulation}
        for record in self.insulation:
            if record.base_layer is None:
                continue
            base = layers.get(record.base_layer)
            if base is None:
                raise ValueError(
                    f"{record.id}: base layer '{record.base_layer}' does not exist"
                )
            if base.base_layer is not None:
                raise ValueError(
                    f"{record.id}: its base layer is itself an extra thickness"
                )
            if (base.country, base.measure) != (record.country, record.measure):
                raise ValueError(
                    f"{record.id}: base layer is for another country or measure"
                )

        series: dict[str, list[EquipmentRecord]] = {}
        for record in self.equipment:
            if record.series:
                series.setdefault(record.series, []).append(record)
        for name, members in series.items():
            if len({(m.country, m.measure) for m in members}) > 1:
                raise ValueError(f"series '{name}' mixes countries or measures")
            capacities = [m.capacity_kw for m in members]
            if len(set(capacities)) != len(capacities):
                raise ValueError(f"series '{name}' prices one capacity twice")
        return self

    def insulation_for(self, country: str, measure: str) -> list[InsulationRecord]:
        return [
            r for r in self.insulation if (r.country, r.measure) == (country, measure)
        ]

    def windows_for(self, country: str) -> list[WindowRecord]:
        return [r for r in self.windows if r.country == country]

    def equipment_for(self, country: str, measure: str) -> list[EquipmentRecord]:
        return [
            r for r in self.equipment if (r.country, r.measure) == (country, measure)
        ]


def load_catalogue(directory: Path = CATALOGUE_DIR) -> Catalogue:
    """Read and validate the catalogue files. Raises if any record is invalid."""

    def read(name: str):
        # parse_constant rejects NaN and Infinity, which json accepts by default.
        def reject(token: str):
            raise ValueError(f"{name}: non-finite number {token}")

        with open(directory / name, encoding="utf-8") as handle:
            return json.load(handle, parse_constant=reject)

    return Catalogue.model_validate(
        {
            "capex_dataset_version": read("dataset.json")["capex_dataset_version"],
            "insulation": read("insulation.json"),
            "windows": read("windows.json"),
            "equipment": read("equipment.json"),
            "price_level_index": read("price_level_index.json"),
        }
    )


@lru_cache(maxsize=1)
def get_catalogue() -> Catalogue:
    """The bundled catalogue, validated once."""
    return load_catalogue()


CatalogueDep = Annotated[Catalogue, Depends(get_catalogue)]
