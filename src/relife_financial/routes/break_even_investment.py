"""Break-even investment of a self-funded renovation."""

from fastapi import APIRouter

from relife_financial.auth.dependencies import OptionalAuthenticatedUserDep
from relife_financial.config.logging import get_logger
from relife_financial.models.risk_assessment import (
    BreakEvenInvestmentRequest,
    BreakEvenInvestmentResponse,
)
from relife_financial.services.risk_assessment import estimate_break_even_investment

router = APIRouter(tags=["break-even-investment"], prefix="/break-even-investment")

logger = get_logger(__name__)


@router.post("", response_model=BreakEvenInvestmentResponse)
async def get_break_even_investment(
    request: BreakEvenInvestmentRequest,
    current_user: OptionalAuthenticatedUserDep,
) -> BreakEvenInvestmentResponse:
    """
    Estimate how much a renovation could cost and still pay for itself with own funds.

    Returns the percentiles of the investment that the simulated energy savings,
    net of maintenance, repay over `project_lifetime`. No investment cost is needed.
    A value is negative when maintenance outweighs the savings.

    `POST /risk-assessment` reports the same figures for its `equity` scheme under
    `summary.break_even_investment`. There, the investment plus the net present
    value equals the break-even investment at every percentile.

    **Authentication**: Optional. A valid JWT token is logged for audit purposes.
    """
    logger.info(
        "Break-even investment requested",
        user_id=current_user.user_id if current_user else "anonymous",
        project_lifetime=request.project_lifetime,
    )
    return await estimate_break_even_investment(request)
