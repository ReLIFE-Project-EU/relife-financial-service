"""Pydantic models for pricing a renovation package."""
from __future__ import annotations

from enum import Enum
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from ..pricing.catalogue import (
    EQUIPMENT_MEASURES,
    MEASURES,
    canonical_country,
)

CAPACITY_ACTIONS: frozenset[str] = frozenset(EQUIPMENT_MEASURES)


class RenovationAction(BaseModel):
    """One renovation measure to price: what, how much and to which target."""

    action: str = Field(
        ...,
        description=(
            "Renovation measure. One of: 'Wall insulation', "
            "'Roof insulation - Accessible', 'Roof insulation - Makeover', "
            "'Floor insulation', 'Windows', 'Air-water Heat Pump', "
            "'Condensing boiler', 'PV', 'Solar thermal panels'."
        ),
    )
    area_m2: Optional[float] = Field(
        default=None, gt=0, le=1e7, allow_inf_nan=False,
        description="Surface area in m², for insulation and windows.",
    )
    capacity_kw: Optional[float] = Field(
        default=None, gt=0, le=1e7, allow_inf_nan=False,
        description="Installed capacity in kW (kWp for PV), for equipment.",
    )
    material: Optional[str] = Field(
        default=None,
        description=(
            "Optional material (e.g. EPS, MW for insulation; PVC, Wood for "
            "windows). When given with U-values, only that material qualifies."
        ),
    )
    baseline_u_value: Optional[float] = Field(
        default=None, gt=0, allow_inf_nan=False,
        description="Current U-value of the wall, roof or floor, in W/(m²·K).",
    )
    target_u_value: Optional[float] = Field(
        default=None, gt=0, allow_inf_nan=False,
        description=(
            "U-value to reach, in W/(m²·K): of the insulated surface, or of "
            "the complete window."
        ),
    )
    user_price_eur: Optional[float] = Field(
        default=None, ge=0, le=1e12, allow_inf_nan=False,
        description="The user's own quote for this measure (EUR). Always takes precedence.",
    )

    @field_validator("action")
    @classmethod
    def _known_action(cls, value: str) -> str:
        if value == "Wall insulation - additional":
            raise ValueError(
                "'Wall insulation - additional' can no longer be requested. Request "
                "'Wall insulation' with baseline and target U-values: the extra "
                "thickness is added when the target needs it."
            )
        if value not in MEASURES:
            raise ValueError(f"Unknown action '{value}'. Supported: {sorted(MEASURES)}")
        return value


class PricingMethod(str, Enum):
    """Which pricing rule produced a price, from most to least accurate."""

    user_price = "user_price"
    no_work_needed = "no_work_needed"
    local_price = "local_price"
    local_estimate = "local_estimate"
    comparable_countries = "comparable_countries"
    rough_estimate = "rough_estimate"
    unavailable = "unavailable"


class RequestedSpecification(BaseModel):
    material: Optional[str] = None
    baseline_u_value: Optional[float] = None
    target_u_value: Optional[float] = None
    capacity_kw: Optional[float] = None


class PricedSpecification(BaseModel):
    """What the price actually buys. Empty fields are unknown."""

    material: Optional[str] = None
    thickness_m: Optional[float] = None
    conductivity_w_per_mk: Optional[float] = None
    achieved_u_value: Optional[float] = Field(
        default=None, description="U-value reached with the priced work, in W/(m²·K)."
    )
    capacity_kw: Optional[float] = Field(
        default=None, description="Capacity the price was published for."
    )


class MeasureCost(BaseModel):
    """The price of one measure, with what it covers and where it came from."""

    action: str
    quantity: Optional[float] = Field(description="Area (m²) or capacity (kW) priced.")
    quantity_unit: Literal["m2", "kW"]
    unit_price: Optional[float] = Field(
        description="Rate per m² or per kW, or the installed total when `unit` is 'EUR'."
    )
    unit: Optional[Literal["EUR/m2", "EUR/kW", "EUR"]]
    cost: Optional[float] = Field(
        description="Installed cost before subsidies (EUR). Null when no price is available."
    )
    method: PricingMethod
    rough_estimate: bool = Field(
        description="True when the cost ignores the target U-value or scales with capacity."
    )
    reason: Optional[str] = Field(
        description="Why the amount is missing, or why no better price was available."
    )
    requested_specification: RequestedSpecification
    priced_specification: PricedSpecification
    source: Optional[str] = None
    source_link: Optional[str] = None
    region: Optional[str] = None
    price_year: Optional[int] = None
    includes_vat: Optional[bool] = None
    includes_installation: Optional[bool] = None


class CostEstimateRequest(BaseModel):
    """A renovation package to price, without running a risk simulation."""

    country: str = Field(..., description="EU country name.", examples=["Germany"])
    renovation_actions: List[RenovationAction] = Field(..., min_length=1)
    capex: Optional[float] = Field(
        default=None, ge=0, le=1e12, allow_inf_nan=False,
        description="The user's quote for the whole package (EUR). Replaces the sum.",
    )
    annual_maintenance_cost: Optional[float] = Field(
        default=None, ge=0, le=1e12, allow_inf_nan=False,
        description="The user's yearly maintenance cost (EUR/year). Replaces the estimate.",
    )

    @field_validator("country")
    @classmethod
    def _supported_country(cls, value: str) -> str:
        country = canonical_country(value)
        if country is None:
            raise ValueError(f"Country '{value}' is not supported.")
        return country

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "country": "Germany",
                    "renovation_actions": [
                        {
                            "action": "Wall insulation",
                            "area_m2": 120,
                            "baseline_u_value": 2.0,
                            "target_u_value": 0.25,
                        },
                        {"action": "Windows", "area_m2": 20, "target_u_value": 1.4},
                        {"action": "Condensing boiler", "capacity_kw": 45},
                    ],
                }
            ]
        }
    }


class CostEstimate(BaseModel):
    """Per-measure prices and the two package totals."""

    country: str
    capex_dataset_version: str
    capex_breakdown: List[MeasureCost] = Field(
        description="One result per requested measure, in request order."
    )
    capex: Optional[float] = Field(
        description=(
            "Installed cost before subsidies (EUR): the user's total if given, "
            "else the sum of the measures. Null when any measure has no price."
        )
    )
    capex_reason: Optional[str] = Field(description="Why `capex` is null.")
    includes_rough_estimate: bool
    includes_comparable_countries: bool
    annual_maintenance_cost: Optional[float] = Field(description="Yearly cost (EUR/year).")
