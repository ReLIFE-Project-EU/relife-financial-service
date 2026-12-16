"""Assemble the investment and annual maintenance costs of a renovation package."""

from relife_financial.data.lookup import annual_maintenance, price_investment
from relife_financial.models.renovation_costs import (
    InvestmentUnavailable,
    RenovationCostsRequest,
    RenovationCostsResponse,
)


def estimate_renovation_costs(request: RenovationCostsRequest) -> RenovationCostsResponse:
    """Set only the requested parts, so the response omits the rest."""
    rows = [{"action": measure.action} for measure in request.renovation_actions]
    response: dict = {"renovation_actions": rows}

    if request.investment_country is not None:
        prices = [
            price_investment(request.investment_country, measure)
            for measure in request.renovation_actions
        ]
        for row, price in zip(rows, prices):
            row["investment"] = price
            if price is None:
                row["investment_unavailable"] = InvestmentUnavailable.NO_PRICE
        response["investment_country"] = request.investment_country.iso_code
        response["investment_total"] = (
            None if None in prices else sum(price["cost"] for price in prices)
        )

    if request.maintenance_country is not None:
        for row in rows:
            row["annual_maintenance_cost"] = annual_maintenance(
                request.maintenance_country, row["action"]
            )
        response["maintenance_country"] = request.maintenance_country.iso_code
        response["annual_maintenance_total"] = sum(
            row["annual_maintenance_cost"] or 0.0 for row in rows
        )

    return RenovationCostsResponse.model_validate(response)
