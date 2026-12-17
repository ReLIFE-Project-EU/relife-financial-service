"""Pydantic models for the renovation costs endpoint."""

from enum import StrEnum
from typing import Annotated, Self

from pydantic import BaseModel, BeforeValidator, Field, model_validator

from relife_financial.data.enums import (
    Action,
    Country,
    PriceUnit,
    PricingLimitation,
    PricingMethod,
)
from relife_financial.data.lookup import resolve_country
from relife_financial.models.risk_assessment import RenovationMeasure


def _parse_country(value: object) -> object:
    return resolve_country(value) if isinstance(value, str) else value


CountryInput = Annotated[
    Country,
    BeforeValidator(_parse_country),
    Field(description="Full country name or ISO 3166-1 alpha-2 code."),
]


class RenovationCostsRequest(BaseModel):
    """Each country supplied requests that part of the costs."""

    investment_country: CountryInput | None = None
    maintenance_country: CountryInput | None = None
    renovation_actions: list[RenovationMeasure] = Field(..., min_length=1)

    @model_validator(mode="after")
    def check_request(self) -> Self:
        if self.investment_country is None and self.maintenance_country is None:
            raise ValueError("Supply investment_country, maintenance_country or both.")

        actions = [measure.action for measure in self.renovation_actions]
        if len(set(actions)) != len(actions):
            raise ValueError("List each action once.")

        if self.investment_country is not None:
            for measure in self.renovation_actions:
                measure.require_quantity()
        return self


class InvestmentUnavailable(StrEnum):
    NO_PRICE = "no_price"


class ListedPrice(BaseModel):
    """One reference price behind a unit price, in the unit of its measure."""

    unit_price: float
    material: str | None
    source: str | None
    source_url: str | None = Field(
        default=None, description="Omitted unless the source has a single link."
    )


class PriceDetails(BaseModel):
    """How the unit price was derived and the reference prices it used."""

    method: PricingMethod
    limitations: list[PricingLimitation]
    prices: list[ListedPrice]


class InvestmentCost(BaseModel):
    """A fixed price has no billing quantity."""

    quantity: float | None
    unit: PriceUnit
    unit_price: float
    cost: float
    price_details: PriceDetails


class ActionCosts(BaseModel):
    """Costs of one measure. Parts that were not requested are omitted."""

    action: Action
    investment: InvestmentCost | None = None
    investment_unavailable: InvestmentUnavailable | None = None
    annual_maintenance_cost: float | None = Field(
        default=None, description="Null for measures with no maintenance."
    )


class RenovationCostsResponse(BaseModel):
    """Countries are ISO 3166-1 alpha-2 codes. Unrequested parts are omitted."""

    investment_country: str | None = None
    maintenance_country: str | None = None
    renovation_actions: list[ActionCosts]
    investment_total: float | None = Field(
        default=None, description="Null when any measure has no price."
    )
    annual_maintenance_total: float | None = None
