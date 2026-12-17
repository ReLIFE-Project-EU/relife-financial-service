"""
Risk Assessment Service - Business Logic Layer

Orchestrates the Monte Carlo simulation for all requested financing schemes
and builds the response based on the output_level.
"""

import asyncio
import math
import sys
from pathlib import Path
from typing import Any, Dict

# Add Indicator Modules to path
indicator_modules_path = Path(__file__).parent.parent / "Indicator Modules"
if str(indicator_modules_path) not in sys.path:
    sys.path.insert(0, str(indicator_modules_path))

from simulation_engine import (
    SchemeConfigurationError,
    FinancialSimulationError,
    get_break_even_investment,
    get_kpi_results,
)

from ..data.lookup import compute_capex_breakdown, compute_opex
from ..models.risk_assessment import (
    BreakEvenInvestmentRequest,
    BreakEvenInvestmentResponse,
    OutputLevel,
    RiskAssessmentRequest,
    RiskAssessmentResponse,
)

# Both endpoints run the same draws, so their break-even investments agree.
N_SIMS = 10000
SEED = 42


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _sanitize_for_json(value: Any) -> Any:
    """Recursively replace NaN/Inf values with None for safe JSON serialisation."""
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    if isinstance(value, dict):
        return {k: _sanitize_for_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_sanitize_for_json(v) for v in value]
    return value


def _filter_by_output_level(scheme_data: Dict[str, Any], output_level: OutputLevel) -> Dict[str, Any]:
    """
    Return the subset of scheme_data appropriate for the requested output_level.

    private:       summary + cashflow_distributions
    professional:  summary + cashflow_distributions + kpi_histograms
    public:        same as professional
    complete:      everything from get_kpi_results
    """
    filtered: Dict[str, Any] = {
        "scheme_id":     scheme_data["scheme_id"],
        "scheme_family": scheme_data["scheme_family"],
        "summary":       scheme_data["summary"],
        # Cash-flow fan charts included for all output levels (needed for timeline viz)
        "cashflow_distributions": scheme_data["cashflow_distributions"],
    }

    if output_level in (OutputLevel.professional, OutputLevel.public, OutputLevel.complete):
        filtered["kpi_histograms"] = scheme_data["kpi_histograms"]

    return filtered


# ─────────────────────────────────────────────────────────────────────────────
# Main service function
# ─────────────────────────────────────────────────────────────────────────────

async def perform_risk_assessment(request: RiskAssessmentRequest) -> RiskAssessmentResponse:
    """
    Perform multi-scheme Monte Carlo risk assessment.

    Steps:
    1. Convert Pydantic scheme models to (scheme_type, details) tuples.
    2. Run get_kpi_results() for all schemes in a single simulation pass.
    3. Filter the raw output based on output_level.
    4. Return a structured RiskAssessmentResponse.

    Raises
    ------
    ValueError
        For invalid scheme configuration or bad input parameters.
    RuntimeError
        If the Monte Carlo simulation itself fails.
    """
    # ── Resolve CAPEX / OPEX (lookup if not explicitly provided) ───────────────
    capex_from_lookup = request.capex is None
    opex_from_lookup = request.annual_maintenance_cost is None

    capex_breakdown = None
    if capex_from_lookup:
        capex_breakdown = compute_capex_breakdown(request.country, request.renovation_actions)
        capex = sum((row["cost"] for row in capex_breakdown), 0.0)
    else:
        capex = request.capex

    if opex_from_lookup:
        opex = compute_opex(request.country, request.renovation_actions)
    else:
        opex = request.annual_maintenance_cost if request.annual_maintenance_cost is not None else 0.0

    # ── Convert scheme models to engine tuples ────────────────────────────────
    schemes = []
    for s in request.schemes:
        details = s.model_dump(exclude={"scheme_type", "scheme_family"})
        schemes.append((s.scheme_type, details))

    # ── Run simulation ────────────────────────────────────────────────────────
    try:
        # CPU-bound: run it in a worker thread so the event loop keeps serving
        # other requests (including their auth checks) meanwhile.
        raw_results = await asyncio.to_thread(
            get_kpi_results,
            capex=capex,
            annual_energy_savings=request.annual_energy_savings,
            annual_maintenace_cost=opex,
            project_lifetime=request.project_lifetime,
            schemes=schemes,
            n_sims=N_SIMS,
            seed=SEED,
            electricity_tariff_eur_per_kwh=request.electricity_tariff_eur_per_kwh,
        )
    except SchemeConfigurationError as exc:
        raise ValueError(str(exc)) from exc
    except FinancialSimulationError as exc:
        raise RuntimeError(str(exc)) from exc
    except Exception as exc:
        raise RuntimeError(f"Simulation failed: {exc}") from exc

    # ── Build filtered output per scheme ─────────────────────────────────────
    results: Dict[str, Any] = {}
    for scheme_type, data in raw_results.items():
        filtered = _filter_by_output_level(data, request.output_level)

        # Restrict KPI percentiles to requested indicators
        if "summary" in filtered and "percentiles" in filtered["summary"]:
            requested = set(request.indicators)
            # Always keep total_repayment if present (useful for debt schemes)
            keep = requested | {"total_repayment"}
            filtered["summary"]["percentiles"] = {
                k: v for k, v in filtered["summary"]["percentiles"].items()
                if k in keep
            }

        results[scheme_type] = _sanitize_for_json(filtered)

    # ── Build metadata ────────────────────────────────────────────────────────
    metadata = _sanitize_for_json({
        "capex":                    capex,
        "capex_from_lookup":        capex_from_lookup,
        "annual_energy_savings":    request.annual_energy_savings,
        "annual_maintenance_cost":  opex,
        "opex_from_lookup":         opex_from_lookup,
        "project_lifetime":         request.project_lifetime,
        "n_schemes":                len(results),
        "scheme_types":             list(results.keys()),
        "output_level":             request.output_level.value,
        "indicators_requested":     request.indicators,
        "n_sims":                   N_SIMS,
    })
    if capex_breakdown is not None:
        metadata["capex_breakdown"] = capex_breakdown

    return RiskAssessmentResponse(results=results, metadata=metadata)


async def estimate_break_even_investment(request: BreakEvenInvestmentRequest) -> BreakEvenInvestmentResponse:
    """Break-even investment of a self-funded renovation, without an investment cost."""
    # CPU-bound, like the risk assessment: keep the event loop free.
    percentiles = await asyncio.to_thread(
        get_break_even_investment,
        annual_energy_savings=request.annual_energy_savings,
        annual_maintenace_cost=request.annual_maintenance_cost,
        project_lifetime=request.project_lifetime,
        n_sims=N_SIMS,
        seed=SEED,
        electricity_tariff_eur_per_kwh=request.electricity_tariff_eur_per_kwh,
    )
    return BreakEvenInvestmentResponse(
        break_even_investment=_sanitize_for_json(percentiles),
        metadata={**request.model_dump(), "n_sims": N_SIMS},
    )
