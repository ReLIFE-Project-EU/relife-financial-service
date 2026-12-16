"""Validate renovation prices and annual maintenance costs for one country."""

import math
from functools import cached_property
from typing import Annotated, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    field_validator,
    model_validator,
)

from .enums import AREA_ACTIONS, CAPACITY_ACTIONS, Action, Country, PriceUnit

PositiveNumber = Annotated[StrictFloat, Field(gt=0)]
AnnualCost = Annotated[StrictFloat, Field(ge=0)]
NonBlankText = Annotated[str, Field(pattern=r"\S")]


class _CostModel(BaseModel):
    """Reject misspelled fields and non-finite numbers at every level."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class CapexEntry(_CostModel):
    """One renovation price, with the specifications and sources behind it."""

    action: Action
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


class CountryCosts(_CostModel):
    """One country's investment prices and annual equipment maintenance costs.

    A CAPEX quote with a null price preserves the original specifications.
    Only actions with no quote at all belong in `absent`.
    """

    country: Country
    capex: list[CapexEntry]
    absent: list[Action]
    annual_cost_eur: dict[Action, AnnualCost]

    @cached_property
    def capex_by_action(self) -> dict[Action, list[CapexEntry]]:
        """Group material variants once for validation and subsequent lookups."""
        variants: dict[Action, list[CapexEntry]] = {}
        for entry in self.capex:
            variants.setdefault(entry.action, []).append(entry)
        return variants

    @model_validator(mode="after")
    def check_material_variants(self) -> Self:
        """Lookup matches materials ignoring case and can average their prices."""
        seen_variants = set()
        for index, entry in enumerate(self.capex):
            material = entry.material.lower() if entry.material else None
            variant = (entry.action, material)
            if variant in seen_variants:
                raise ValueError(
                    f"capex.{index} duplicates {entry.action}, material {entry.material!r}."
                )
            seen_variants.add(variant)

            first_variant = self.capex_by_action[entry.action][0]
            if entry.unit != first_variant.unit:
                raise ValueError(
                    f"capex.{index} must use the same unit as other variants "
                    f"of {entry.action}."
                )
        return self

    @model_validator(mode="after")
    def check_capex_coverage(self) -> Self:
        """Account for each action once, either through its quotes or in absent."""
        covered_actions = set(self.capex_by_action)
        for index, action in enumerate(self.absent):
            if action in covered_actions:
                raise ValueError(f"absent.{index} duplicates {action}.")
            covered_actions.add(action)

        missing = set(Action) - covered_actions
        if missing:
            names = ", ".join(sorted(missing))
            raise ValueError(f"Missing actions. Add to capex or absent: {names}")
        return self

    @field_validator("annual_cost_eur", mode="before")
    @classmethod
    def check_maintenance_actions(cls, costs: object) -> object:
        # Check keys before enum conversion so a typo shows both the unexpected
        # name and the missing action. Pydantic handles incorrect value types.
        if not isinstance(costs, dict):
            return costs

        supplied_actions = costs.keys()
        missing = CAPACITY_ACTIONS - supplied_actions
        unexpected = supplied_actions - CAPACITY_ACTIONS

        issues = []
        if missing:
            issues.append(f"Missing actions: {', '.join(sorted(missing))}")
        if unexpected:
            names = sorted(str(action) for action in unexpected)
            issues.append(f"Unexpected actions: {', '.join(names)}")
        if issues:
            raise ValueError(". ".join(issues))
        return costs
