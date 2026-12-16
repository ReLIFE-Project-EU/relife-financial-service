"""Validation rules for the CAPEX and OPEX reference files.

Entry models validate a single record. Dataset models check how the records
fit together, including duplicates and gaps in coverage.
"""

import math
from itertools import product
from pathlib import Path
from typing import Annotated, Self

from pydantic import Field, StrictFloat, field_validator, model_validator

from .dataset_io import DatasetModel, JsonDataset
from .enums import AREA_ACTIONS, CAPACITY_ACTIONS, Action, Country, PriceUnit

CAPEX_FILE = Path(__file__).with_name("capex.json")
OPEX_FILE = Path(__file__).with_name("opex.json")

PositiveNumber = Annotated[StrictFloat, Field(gt=0)]
AnnualCost = Annotated[StrictFloat, Field(ge=0)]
NonBlankText = Annotated[str, Field(pattern=r"\S")]


class CountryAction(DatasetModel):
    """The lookup key shared by all material variants of a measure."""

    country: Country
    action: Action

    @property
    def key(self) -> tuple[Country, Action]:
        return self.country, self.action


class CapexEntry(CountryAction):
    """One renovation price, with the specifications and sources behind it."""

    region: NonBlankText
    material: NonBlankText | None = None

    # Technical details supplied by the source.
    thickness_cm: PositiveNumber | None = None
    lambda_mk_per_w: PositiveNumber | None = None
    uw_w_per_m2k: PositiveNumber | None = None
    power_kw: PositiveNumber | None = None
    collector_area_m2: PositiveNumber | None = None
    capacity_l: PositiveNumber | None = None

    # unit_price is required even when its value is null (a missing area price).
    unit: PriceUnit
    unit_price: PositiveNumber | None
    listed_price_eur: PositiveNumber | None = None

    # A source cell can display several links but point to a single hyperlink.
    source: NonBlankText | None = None
    source_link: NonBlankText | None = None
    source_hyperlink: NonBlankText | None = None
    note: NonBlankText | None = None

    @model_validator(mode="after")
    def check_price(self) -> Self:
        if self.unit_price is not None and self.source is None:
            raise ValueError("Include a source for the price.")

        if self.action in AREA_ACTIONS:
            self._check_area_price()
        else:
            self._check_equipment_price()
        return self

    def _check_area_price(self) -> None:
        if self.unit != PriceUnit.PER_M2:
            raise ValueError("Area measures require EUR/m2.")
        if self.power_kw is not None or self.listed_price_eur is not None:
            raise ValueError("Remove power_kw and listed_price_eur from area measures.")

    def _check_equipment_price(self) -> None:
        equipment_units = (PriceUnit.PER_KW, PriceUnit.FIXED)
        if self.unit_price is None or self.unit not in equipment_units:
            raise ValueError("Equipment requires a unit_price in EUR/kW or EUR.")

        # Some sources quote a rate or a fixed price directly.
        if self.power_kw is None and self.listed_price_eur is None:
            return

        # For a priced example (e.g. a 7 kW heat pump), the listed total
        # lets us check the rate. Only the rate is used during lookup.
        if (
            self.unit != PriceUnit.PER_KW
            or self.power_kw is None
            or self.listed_price_eur is None
        ):
            raise ValueError(
                "Supply power_kw and listed_price_eur together for EUR/kW."
            )

        expected_rate = self.listed_price_eur / self.power_kw
        if not math.isclose(self.unit_price, expected_rate):
            raise ValueError("unit_price must equal listed_price_eur / power_kw.")


class CapexDataset(JsonDataset):
    """Every country and action pair must appear in either entries or absent.

    An entry with a null price still carries its source and specifications.
    The API distinguishes that case from a measure with no record at all.
    """

    entries: list[CapexEntry]
    absent: list[CountryAction]

    @model_validator(mode="after")
    def check_material_variants(self) -> Self:
        """Material names must be distinct and their prices comparable for averaging."""
        seen_variants = set()
        units_by_measure = {}

        for index, entry in enumerate(self.entries):
            material = entry.material.lower() if entry.material else None
            variant = (entry.key, material)
            if variant in seen_variants:
                raise ValueError(
                    f"entries.{index} duplicates {entry.country} / {entry.action}, "
                    f"material {entry.material!r}."
                )
            seen_variants.add(variant)

            previous_unit = units_by_measure.get(entry.key)
            if previous_unit is not None and previous_unit != entry.unit:
                raise ValueError(
                    f"entries.{index} must use the same unit as other variants "
                    f"of {entry.country} / {entry.action}."
                )
            units_by_measure[entry.key] = entry.unit

        return self

    @model_validator(mode="after")
    def check_coverage(self) -> Self:
        covered = {entry.key for entry in self.entries}
        for index, measure in enumerate(self.absent):
            if measure.key in covered:
                raise ValueError(
                    f"absent.{index} duplicates {measure.country} / {measure.action}."
                )
            covered.add(measure.key)

        expected = set(product(Country, Action))
        missing = expected - covered
        if missing:
            pairs = ", ".join(
                f"{country} / {action}" for country, action in sorted(missing)
            )
            raise ValueError(f"Missing CAPEX pairs. Add to entries or absent: {pairs}")
        return self


class OpexEntry(DatasetModel):
    """Annual maintenance costs for one country, in euros per equipment action."""

    country: Country
    annual_cost_eur: dict[Action, AnnualCost]

    @field_validator("annual_cost_eur", mode="before")
    @classmethod
    def check_actions(cls, costs: object) -> object:
        # Check keys before enum conversion so a typo shows both the unexpected
        # name and the missing action. Pydantic handles incorrect value types.
        if not isinstance(costs, dict):
            return costs

        missing = CAPACITY_ACTIONS - costs.keys()
        unexpected = costs.keys() - CAPACITY_ACTIONS

        issues = []
        if missing:
            issues.append(f"Missing actions: {', '.join(sorted(missing))}")
        if unexpected:
            names = sorted(str(action) for action in unexpected)
            issues.append(f"Unexpected actions: {', '.join(names)}")
        if issues:
            raise ValueError(". ".join(issues))
        return costs


class OpexDataset(JsonDataset):
    """Each supported country must have exactly one maintenance record."""

    entries: list[OpexEntry]

    @model_validator(mode="after")
    def check_coverage(self) -> Self:
        seen_countries = set()
        for index, entry in enumerate(self.entries):
            if entry.country in seen_countries:
                raise ValueError(
                    f"entries.{index} duplicates OPEX for {entry.country}."
                )
            seen_countries.add(entry.country)

        missing = set(Country) - seen_countries
        if missing:
            raise ValueError(f"Missing OPEX countries: {', '.join(sorted(missing))}")
        return self
