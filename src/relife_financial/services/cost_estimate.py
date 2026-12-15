"""Price a renovation package: one result per measure and the two totals."""

from __future__ import annotations

from typing import Optional, Sequence

from ..data.lookup import compute_opex
from ..models.cost_estimate import CostEstimate, PricingMethod, RenovationAction
from ..pricing.catalogue import Catalogue, canonical_country
from ..pricing.rules import price_measure


def estimate_costs(
    catalogue: Catalogue,
    country: str,
    actions: Sequence[RenovationAction],
    *,
    capex: Optional[float] = None,
    annual_maintenance_cost: Optional[float] = None,
) -> CostEstimate:
    """
    Price each measure and total the package.

    A total the user supplies replaces the sum. Otherwise CAPEX is None when
    any measure has no price: a missing price is never counted as zero.

    Raises
    ------
    ValueError
        If the country is not supported.
    """
    name = canonical_country(country)
    if name is None:
        raise ValueError(f"Country '{country}' is not supported.")

    breakdown = [price_measure(catalogue, name, action) for action in actions]
    methods = {row.method for row in breakdown}
    missing = [row for row in breakdown if row.cost is None]

    capex_from_user = capex is not None
    capex_reason = None
    if not capex_from_user:
        if missing:
            capex_reason = "No price for: " + "; ".join(
                f"{row.action} ({row.reason})" for row in missing
            )
        else:
            capex = sum((row.cost for row in breakdown), 0.0)

    if annual_maintenance_cost is None:
        annual_maintenance_cost = compute_opex(name, actions)

    return CostEstimate(
        country=name,
        capex_dataset_version=catalogue.capex_dataset_version,
        capex_breakdown=breakdown,
        capex=capex,
        capex_reason=capex_reason,
        includes_rough_estimate=not capex_from_user
        and PricingMethod.rough_estimate in methods,
        includes_comparable_countries=(
            not capex_from_user and PricingMethod.comparable_countries in methods
        ),
        annual_maintenance_cost=annual_maintenance_cost,
    )
