"""Price renovation packages using the reference data validated at startup."""

import statistics
from collections.abc import Sequence
from typing import Protocol, TypedDict, runtime_checkable

from .datasets import CAPEX_FILE, OPEX_FILE, CapexDataset, CapexEntry, OpexDataset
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


_CapexByAction = dict[Action, list[CapexEntry]]


def _load_capex() -> dict[Country, _CapexByAction]:
    """Keep all material variants together for each country's actions."""
    by_country: dict[Country, _CapexByAction] = {country: {} for country in Country}
    for entry in CapexDataset.load(CAPEX_FILE).entries:
        prices = by_country[entry.country]
        prices.setdefault(entry.action, []).append(entry)
    return by_country


def _load_opex() -> dict[Country, dict[Action, float]]:
    dataset = OpexDataset.load(OPEX_FILE)
    return {entry.country: entry.annual_cost_eur for entry in dataset.entries}


_CAPEX_BY_COUNTRY = _load_capex()
_OPEX_BY_COUNTRY = _load_opex()

ALL_ACTIONS = sorted(action.value for action in Action)
_COUNTRY_NAMES = {country.lower(): country for country in Country}
_COUNTRY_NAMES["czechia"] = Country.CZECH_REPUBLIC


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
    prices = _CAPEX_BY_COUNTRY[_resolve_country(country)]
    return [_price_measure(country, prices, measure) for measure in actions]


def compute_opex(country: str, actions: Sequence[ActionLike]) -> float:
    """Sum annual maintenance once per measure. Area measures contribute zero."""
    annual_costs = _OPEX_BY_COUNTRY[_resolve_country(country)]
    return sum(annual_costs.get(measure.action, 0.0) for measure in actions)


def _resolve_country(name: str) -> Country:
    country = _COUNTRY_NAMES.get(name.strip().lower())
    if country is None:
        supported = ", ".join(supported_countries())
        raise ValueError(f"Country '{name}' is not supported. Supported: {supported}")
    return country


def _resolve_action(name: str) -> Action:
    try:
        return Action(name)
    except ValueError:
        supported = ", ".join(ALL_ACTIONS)
        raise ValueError(
            f"Unknown renovation action '{name}'. Supported: {supported}"
        ) from None


def _price_measure(
    country: str, prices: _CapexByAction, measure: ActionLike
) -> CapexBreakdownRow:
    action = _resolve_action(measure.action)
    variants = prices.get(action)
    if not variants:
        raise ValueError(f"No CAPEX data for country='{country}', action='{action}'.")

    # Validation guarantees that all variants use the same unit.
    unit = variants[0].unit
    quantity = _billing_quantity(measure, unit)
    selected = _filter_by_material(variants, measure.material)
    rates = [entry.unit_price for entry in selected if entry.unit_price is not None]
    if not rates:
        raise ValueError(
            f"No price_m2 data for country='{country}', action='{action}'."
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
