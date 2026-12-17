"""Reference investment and annual maintenance costs of a renovation package."""

from fastapi import APIRouter

from relife_financial.auth.dependencies import OptionalAuthenticatedUserDep
from relife_financial.config.logging import get_logger
from relife_financial.models.renovation_costs import (
    RenovationCostsRequest,
    RenovationCostsResponse,
)
from relife_financial.services.renovation_costs import estimate_renovation_costs

router = APIRouter(tags=["renovation-costs"], prefix="/renovation-costs")

logger = get_logger(__name__)


@router.post("", response_model=RenovationCostsResponse, response_model_exclude_unset=True)
async def get_renovation_costs(
    request: RenovationCostsRequest,
    current_user: OptionalAuthenticatedUserDep,
) -> RenovationCostsResponse:
    """
    Look up the reference costs of each measure and the package totals.

    Supply `investment_country`, `maintenance_country` or both. Each one requests
    that part of the costs, and the two countries can differ.

    A measure with no reference price is returned with `investment: null` and an
    `investment_unavailable` code. `investment_total` is then null.

    **Authentication**: Optional. A valid JWT token is logged for audit purposes.
    """
    logger.info(
        "Renovation costs requested",
        user_id=current_user.user_id if current_user else "anonymous",
        investment_country=request.investment_country,
        maintenance_country=request.maintenance_country,
        actions=[measure.action for measure in request.renovation_actions],
    )
    return estimate_renovation_costs(request)
