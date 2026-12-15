"""
Cost Estimate API Routes

POST /cost-estimate prices a renovation package without a risk simulation.
"""

from fastapi import APIRouter, status

from relife_financial.auth.dependencies import OptionalAuthenticatedUserDep
from relife_financial.config.logging import get_logger
from relife_financial.models.cost_estimate import CostEstimate, CostEstimateRequest
from relife_financial.pricing.catalogue import CatalogueDep
from relife_financial.services.cost_estimate import estimate_costs

router = APIRouter(tags=["cost-estimate"], prefix="/cost-estimate")

logger = get_logger(__name__)


@router.post("", response_model=CostEstimate, status_code=status.HTTP_200_OK)
async def estimate_package_costs(
    request: CostEstimateRequest,
    current_user: OptionalAuthenticatedUserDep,
    catalogue: CatalogueDep,
) -> CostEstimate:
    """
    Price a renovation package in one country.

    Each measure is priced by the first rule that yields a price:

    1. **user_price**: the quote sent as `user_price_eur`.
    2. **local_price**: the country's cheapest option that meets the target
       U-value within 10%, or whose capacity is within ±10% of the request.
    3. **local_estimate**: a wall layer with extra thickness added, or a
       capacity inside a published price series.
    4. **comparable_countries**: the median of at least three other
       countries' prices, adjusted to this country's price level. Used when
       the country has no price, or its own does not meet the request.
    5. **rough_estimate**: quantity × the country's price per m² or per kW.
       It ignores the target U-value and scales with capacity. Also used
       when the country's price does not say what it covers.
    6. **unavailable**: `cost` is null and `reason` says why.

    `capex` is the installed cost before subsidies. It is null when any
    measure has no price, unless the request supplies its own `capex`.

    **Authentication**: Optional.
    """
    estimate = estimate_costs(
        catalogue,
        request.country,
        request.renovation_actions,
        capex=request.capex,
        annual_maintenance_cost=request.annual_maintenance_cost,
    )
    logger.info(
        "Cost estimate completed",
        user_id=current_user.user_id if current_user else "anonymous",
        country=estimate.country,
        capex=estimate.capex,
        methods=[row.method.value for row in estimate.capex_breakdown],
    )
    return estimate
