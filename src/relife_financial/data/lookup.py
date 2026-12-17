"""Price renovation packages using the reference data validated at startup."""

import re
import statistics
from collections.abc import Sequence
from typing import NotRequired, Protocol, TypedDict, runtime_checkable

from .dataset_io import load_costs
from .datasets import CapexEntry, CountryCosts
from .enums import Action, Country, PriceUnit, PricingLimitation, PricingMethod


@runtime_checkable
class ActionLike(Protocol):
    """The fields lookup needs from a requested renovation measure."""

    action: str
    area_m2: float | None
    capacity_kw: float | None
    material: str | None


class ListedPrice(TypedDict):
    """One reference price behind a unit price, in the unit of its measure."""

    unit_price: float
    material: str | None
    source: str | None
    source_url: NotRequired[str]


class PriceDetails(TypedDict):
    """How a unit price was derived and the reference prices it used."""

    method: PricingMethod
    limitations: list[PricingLimitation]
    prices: list[ListedPrice]


class CapexBreakdownRow(TypedDict):
    """One measure in the API response. Fixed prices have no billing quantity."""

    action: str
    unit_price: float
    unit: str
    quantity: float | None
    cost: float
    price_details: PriceDetails


_COSTS_BY_COUNTRY = load_costs()
ALL_ACTIONS = sorted(action.value for action in Action)
_COUNTRY_NAMES = {country.lower(): country for country in Country}
_COUNTRY_NAMES |= {country.iso_code.lower(): country for country in Country}
_COUNTRY_NAMES["czechia"] = Country.CZECH_REPUBLIC
_SINGLE_URL = re.compile(r"https?://\S+")
# A fixed price has neither limitation: it ignores capacity altogether.
_UNIT_LIMITATIONS = {
    PriceUnit.PER_M2: PricingLimitation.TARGET_U_VALUE_NOT_PRICED,
    PriceUnit.PER_KW: PricingLimitation.PROPORTIONAL_TO_CAPACITY,
}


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
    matches = _with_material(variants, measure.material)
    selected = matches or variants
    priced = [entry for entry in selected if entry.unit_price is not None]
    if not priced:
        raise PriceUnavailableError(
            f"No price_m2 data for country='{requested_country}', action='{action}'."
        )

    limitations = []
    if measure.material is not None and not matches:
        limitations.append(PricingLimitation.MATERIAL_NOT_MATCHED)
    if unit in _UNIT_LIMITATIONS:
        limitations.append(_UNIT_LIMITATIONS[unit])

    unit_price = statistics.mean(entry.unit_price for entry in priced)
    return {
        "action": action.value,
        "unit_price": unit_price,
        "unit": unit.value,
        "quantity": quantity,
        "cost": unit_price if quantity is None else unit_price * quantity,
        "price_details": {
            "method": (
                PricingMethod.AVERAGE if len(priced) > 1 else PricingMethod.SINGLE_PRICE
            ),
            "limitations": limitations,
            "prices": [_listed_price(entry) for entry in priced],
        },
    }


def _listed_price(entry: CapexEntry) -> ListedPrice:
    price: ListedPrice = {
        "unit_price": entry.unit_price,
        "material": entry.material,
        "source": entry.source,
    }
    url = _single_url(entry.source_hyperlink) or _single_url(entry.source_link)
    if url is not None:
        price["source_url"] = url
    return price


def _single_url(link: str | None) -> str | None:
    """A link cell can hold several URLs or plain text; neither is a usable link."""
    if link is None:
        return None
    link = link.strip()
    return link if _SINGLE_URL.fullmatch(link) else None


def _billing_quantity(measure: ActionLike, unit: PriceUnit) -> float | None:
    if unit == PriceUnit.PER_M2:
        if measure.area_m2 is None:
            raise ValueError(f"area_m2 is required for action '{measure.action}'.")
        return measure.area_m2

    # Equipment always requires capacity, even when the price is fixed.
    if measure.capacity_kw is None:
        raise ValueError(f"capacity_kw is required for action '{measure.action}'.")
    return None if unit == PriceUnit.FIXED else measure.capacity_kw


def _with_material(variants: list[CapexEntry], material: str | None) -> list[CapexEntry]:
    """Variants of the requested material, ignoring case. Empty when it is omitted."""
    if material is None:
        return []

    requested = material.lower()
    return [
        entry
        for entry in variants
        if entry.material and entry.material.lower() == requested
    ]
