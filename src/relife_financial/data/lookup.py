"""Price renovation packages using the reference data validated at startup."""

import statistics
from collections.abc import Sequence
from typing import Protocol, TypedDict, runtime_checkable

from .dataset_io import load_costs
from .datasets import CapexEntry, CountryCosts
from .enums import Action, Country, PriceUnit


@runtime_checkable
class ActionLike(Protocol):
    """The fields lookup needs from a requested renovation measure."""

    action: str
    area_m2: float | None
    capacity_kw: float | None
    material: str | None


class CapexBreakdownRow(TypedDict):
    """One measure in the API response. Fixed prices have no billing quantity."""

    action: str
    unit_price: float
    unit: str
    quantity: float | None
    cost: float


_COSTS_BY_COUNTRY = load_costs()
ALL_ACTIONS = sorted(action.value for action in Action)
_COUNTRY_NAMES = {country.lower(): country for country in Country}
_COUNTRY_NAMES |= {country.iso_code.lower(): country for country in Country}
_COUNTRY_NAMES["czechia"] = Country.CZECH_REPUBLIC


class PriceUnavailableError(ValueError):
    """The reference data has no investment price for a measure."""


def supported_countries() -> list[str]:
    return sorted(country.value for country in Country)


def supported_actions() -> list[str]:
    return ALL_ACTIONS


def compute_capex(country: str, actions: Sequence[ActionLike]) -> float:
    """Total investment cost in euros."""
    breakdown = compute_capex_breakdown(country, actions)
    return sum((row["cost"] for row in breakdown), 0.0)


def compute_capex_breakdown(
    country: str, actions: Sequence[ActionLike]
) -> list[CapexBreakdownRow]:
    """Price each measure in request order, keeping the caller's spelling in errors."""
    costs = _costs_for_country(country)
    return [_price_measure(country, costs, measure) for measure in actions]


def compute_opex(country: str, actions: Sequence[ActionLike]) -> float:
    """Sum annual maintenance once per measure. Area measures contribute zero."""
    annual_costs = _costs_for_country(country).annual_cost_eur
    return sum(annual_costs.get(measure.action, 0.0) for measure in actions)


def price_investment(country: Country, measure: ActionLike) -> CapexBreakdownRow | None:
    """Price one measure, or return None when the reference data has no price."""
    try:
        return _price_measure(country, _COSTS_BY_COUNTRY[country], measure)
    except PriceUnavailableError:
        return None


def annual_maintenance(country: Country, action: str) -> float | None:
    """Annual maintenance cost of one measure. Area measures have none."""
    return _COSTS_BY_COUNTRY[country].annual_cost_eur.get(action)


def resolve_country(name: str) -> Country:
    """Accept a full country name or an ISO 3166-1 alpha-2 code, ignoring case."""
    country = _COUNTRY_NAMES.get(name.strip().lower())
    if country is None:
        supported = ", ".join(supported_countries())
        raise ValueError(f"Country '{name}' is not supported. Supported: {supported}")
    return country


def _costs_for_country(name: str) -> CountryCosts:
    return _COSTS_BY_COUNTRY[resolve_country(name)]


def _resolve_action(name: str) -> Action:
    try:
        return Action(name)
    except ValueError:
        supported = ", ".join(ALL_ACTIONS)
        raise ValueError(
            f"Unknown renovation action '{name}'. Supported: {supported}"
        ) from None


def _price_measure(
    requested_country: str, costs: CountryCosts, measure: ActionLike
) -> CapexBreakdownRow:
    action = _resolve_action(measure.action)
    variants = costs.capex_by_action.get(action)
    if not variants:
        raise PriceUnavailableError(
            f"No CAPEX data for country='{requested_country}', action='{action}'."
        )

    # Validation guarantees that all variants use the same unit.
    unit = variants[0].unit
    quantity = _billing_quantity(measure, unit)
    selected = _filter_by_material(variants, measure.material)
    rates = [entry.unit_price for entry in selected if entry.unit_price is not None]
    if not rates:
        raise PriceUnavailableError(
            f"No price_m2 data for country='{requested_country}', action='{action}'."
        )

    unit_price = statistics.mean(rates)
    return {
        "action": action.value,
        "unit_price": unit_price,
        "unit": unit.value,
        "quantity": quantity,
        "cost": unit_price if quantity is None else unit_price * quantity,
    }


def _billing_quantity(measure: ActionLike, unit: PriceUnit) -> float | None:
    if unit == PriceUnit.PER_M2:
        if measure.area_m2 is None:
            raise ValueError(f"area_m2 is required for action '{measure.action}'.")
        return measure.area_m2

    # Equipment always requires capacity, even when the price is fixed.
    if measure.capacity_kw is None:
        raise ValueError(f"capacity_kw is required for action '{measure.action}'.")
    return None if unit == PriceUnit.FIXED else measure.capacity_kw


def _filter_by_material(
    variants: list[CapexEntry], material: str | None
) -> list[CapexEntry]:
    """Omitted and unrecognised materials both fall back to all variants."""
    if material is None:
        return variants

    requested = material.lower()
    matches = [
        entry
        for entry in variants
        if entry.material and entry.material.lower() == requested
    ]
    return matches or variants
