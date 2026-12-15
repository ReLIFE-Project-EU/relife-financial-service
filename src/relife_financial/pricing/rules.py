"""
How Financial chooses a price for one measure.

Stop at the first rule that yields a price:

1. user price          the user's quote
2. local price         the cheapest local option that meets the request
3. local estimate      extra insulation thickness, or a size inside a series
4. comparable countries  median of at least three adjusted foreign prices,
                       when the country has no price or its own falls short
5. rough estimate      quantity × the country's price per m² or per kW
6. unavailable         no amount, with the reason

A country whose own price does not say what it covers (no thickness and
conductivity, no window U-value, no capacity) skips rule 4 and gets the rough
estimate. Prices differ far more between countries than between thicknesses
or sizes, so its own price is the better guide.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from typing import Optional, Sequence, Union

from ..models.cost_estimate import (
    CAPACITY_ACTIONS,
    MeasureCost,
    PricedSpecification,
    PricingMethod,
    RenovationAction,
    RequestedSpecification,
)
from .catalogue import (
    INSULATION_MEASURES,
    MAX_LAYER_THICKNESS_M,
    Catalogue,
    EquipmentRecord,
    InsulationRecord,
    WindowRecord,
)

# Work qualifies when it lands no more than 10% above the target U-value, and
# a published size matches a request within ±10%.
TOLERANCE = 0.10
MIN_COMPARABLE_COUNTRIES = 3
_EPSILON = 1e-9

Record = Union[InsulationRecord, WindowRecord, EquipmentRecord]


@dataclass
class _Price:
    """A price found by the local rules, before it is scaled to the request."""

    method: PricingMethod
    unit: str  # "EUR/m2" or "EUR" (an installed total)
    unit_price: float
    records: Sequence[Record]
    spec: dict = field(default_factory=dict)


# Why a country's own records could not price a request.
_NO_PRICE = "no_price"
_NO_MATCHING_MATERIAL = "no_matching_material"
_LACKS_SPECIFICATION = "lacks_specification"
_DOES_NOT_MEET = "does_not_meet"


def price_measure(
    catalogue: Catalogue, country: str, action: RenovationAction
) -> MeasureCost:
    """Price one measure in a country by the first rule that applies."""
    is_equipment = action.action in CAPACITY_ACTIONS
    quantity = action.capacity_kw if is_equipment else action.area_m2

    def result(
        method: PricingMethod,
        *,
        cost=None,
        unit_price=None,
        unit=None,
        reason=None,
        records: Sequence[Record] = (),
        spec: Optional[dict] = None,
    ) -> MeasureCost:
        return MeasureCost(
            action=action.action,
            quantity=quantity,
            quantity_unit="kW" if is_equipment else "m2",
            unit_price=unit_price,
            unit=unit,
            cost=cost,
            method=method,
            rough_estimate=method is PricingMethod.rough_estimate,
            reason=reason,
            requested_specification=RequestedSpecification(
                material=action.material,
                baseline_u_value=action.baseline_u_value,
                target_u_value=action.target_u_value,
                capacity_kw=action.capacity_kw,
            ),
            priced_specification=PricedSpecification(**(spec or {})),
            **_provenance(records),
        )

    def scaled(price: _Price) -> float:
        return price.unit_price if price.unit == "EUR" else price.unit_price * quantity

    if action.user_price_eur is not None:
        return result(
            PricingMethod.user_price,
            cost=action.user_price_eur,
            unit_price=action.user_price_eur,
            unit="EUR",
        )

    if quantity is None:
        needed = "capacity_kw" if is_equipment else "area_m2"
        return result(
            PricingMethod.unavailable,
            reason=f"{needed} is required to price '{action.action}'.",
        )

    if _has_specification(action):
        if _already_meets_target(action):
            return result(
                PricingMethod.no_work_needed,
                cost=0.0,
                unit_price=0.0,
                unit="EUR/m2",
                reason="The surface already meets the target U-value within 10%.",
                spec={"achieved_u_value": action.baseline_u_value},
            )

        local = _local_price(catalogue, country, action)
        if isinstance(local, _Price):
            return result(
                local.method,
                cost=scaled(local),
                unit_price=local.unit_price,
                unit=local.unit,
                records=local.records,
                spec=local.spec,
            )

        why = _FAILURE_TEXT[local][_kind(action)].format(country=country)
        # A country whose own price just lacks its specification keeps that
        # price, as a rough estimate: prices differ far more between countries
        # than between thicknesses or sizes.
        borrow = local != _LACKS_SPECIFICATION
        comparable = (
            _comparable_countries(catalogue, country, action) if borrow else None
        )
        if comparable is not None:
            median, count, middle = comparable
            # The source is the price the median falls on, not all of them.
            records = [r for p in middle for r in p.records]
            return result(
                PricingMethod.comparable_countries,
                cost=median if is_equipment else median * quantity,
                unit_price=median,
                unit="EUR" if is_equipment else "EUR/m2",
                reason=(
                    f"Median of the prices of {count} other countries, adjusted to "
                    f"{country}'s price level, because {why}. The median is the "
                    f"price of {' and '.join(dict.fromkeys(r.country for r in records))}."
                ),
                records=records,
            )
        if borrow:
            why += (
                f", and fewer than {MIN_COMPARABLE_COUNTRIES} other countries have "
                "a price that meets the request"
            )
    else:
        why = "the request does not give the U-values"

    rough = _rough_rate(catalogue, country, action)
    if rough is None:
        return result(
            PricingMethod.unavailable,
            reason=_unavailable_reason(catalogue, country, action),
        )
    rate, records, spec = rough
    per = "kW" if is_equipment else "m2"
    ignores = (
        "It makes the cost proportional to the capacity"
        if is_equipment
        else "It ignores the target U-value"
    )
    return result(
        PricingMethod.rough_estimate,
        cost=rate * quantity,
        unit_price=rate,
        unit=f"EUR/{per}",
        reason=(
            f"Rough estimate: {quantity:g} {per} × {country}'s price per {per}, "
            f"because {why}. {ignores}."
        ),
        records=records,
        spec=spec,
    )


# ---------------------------------------------------------------------------
# Rules 2 and 3: local price and local estimate
# ---------------------------------------------------------------------------


def _kind(action: RenovationAction) -> str:
    if action.action in CAPACITY_ACTIONS:
        return "equipment"
    return "insulation" if action.action in INSULATION_MEASURES else "windows"


def _has_specification(action: RenovationAction) -> bool:
    """Whether the request says enough for a rule better than the rough one."""
    kind = _kind(action)
    if kind == "insulation":
        return action.baseline_u_value is not None and action.target_u_value is not None
    if kind == "windows":
        return action.target_u_value is not None
    return True


def _already_meets_target(action: RenovationAction) -> bool:
    return (
        _kind(action) == "insulation"
        and action.baseline_u_value
        <= (1 + TOLERANCE) * action.target_u_value + _EPSILON
    )


def _local_price(
    catalogue: Catalogue, country: str, action: RenovationAction
) -> Union[_Price, str]:
    """Rules 2 and 3 for one country: a price, or why its records give none."""
    kind = _kind(action)
    if kind == "equipment":
        return _local_equipment(
            catalogue.equipment_for(country, action.action), action.capacity_kw
        )

    if kind == "windows":
        records: Sequence = catalogue.windows_for(country)
    else:
        records = catalogue.insulation_for(country, action.action)
    options = [r for r in records if getattr(r, "base_layer", None) is None]
    if not options:
        return _NO_PRICE
    if action.material is not None:
        options = [r for r in options if _same_material(r.material, action.material)]
        if not options:
            return _NO_MATCHING_MATERIAL

    if kind == "windows":
        return _local_windows(options, action.target_u_value)
    extras = [r for r in records if r.base_layer is not None]
    return _local_insulation(
        options, extras, action.baseline_u_value, action.target_u_value
    )


def _local_windows(
    options: Sequence[WindowRecord], target: float
) -> Union[_Price, str]:
    specified = [r for r in options if r.u_value_w_per_m2k is not None]
    if not specified:
        return _LACKS_SPECIFICATION
    limit = (1 + TOLERANCE) * target
    qualifying = [r for r in specified if r.u_value_w_per_m2k <= limit + _EPSILON]
    if not qualifying:
        return _DOES_NOT_MEET
    best = min(qualifying, key=lambda r: r.price_eur_per_m2)
    return _Price(
        PricingMethod.local_price,
        "EUR/m2",
        best.price_eur_per_m2,
        [best],
        {"material": best.material, "achieved_u_value": best.u_value_w_per_m2k},
    )


def _local_insulation(
    bases: Sequence[InsulationRecord],
    extras: Sequence[InsulationRecord],
    baseline: float,
    target: float,
) -> Union[_Price, str]:
    """
    The cheapest layer that brings the surface within 10% of its target.

    Thermal resistances add (EN ISO 6946): a layer of thickness d and
    conductivity λ turns a surface of U_baseline into 1/(1/U_baseline + d/λ).
    """
    specified = [
        r
        for r in bases
        if r.thickness_m is not None and r.conductivity_w_per_mk is not None
    ]
    if not specified:
        return _LACKS_SPECIFICATION
    needed = 1 / ((1 + TOLERANCE) * target) - 1 / baseline

    def resistance(record: InsulationRecord) -> float:
        return record.thickness_m / record.conductivity_w_per_mk

    def priced(method, base, rate, thickness, added_resistance, records) -> _Price:
        return _Price(
            method,
            "EUR/m2",
            rate,
            records,
            {
                "material": base.material,
                "thickness_m": round(thickness, 6),
                "conductivity_w_per_mk": base.conductivity_w_per_mk,
                "achieved_u_value": 1 / (1 / baseline + added_resistance),
            },
        )

    qualifying = [r for r in specified if resistance(r) >= needed - _EPSILON]
    if qualifying:
        best = min(qualifying, key=lambda r: r.price_eur_per_m2)
        return priced(
            PricingMethod.local_price,
            best,
            best.price_eur_per_m2,
            best.thickness_m,
            resistance(best),
            [best],
        )

    # No layer qualifies as sold: add the source's extra thickness, in the
    # increments it prices, to the base layer it belongs to.
    thickened: list[_Price] = []
    for base in specified:
        for extra in extras:
            if extra.base_layer != base.id or extra.thickness_m is None:
                continue
            conductivity = extra.conductivity_w_per_mk or base.conductivity_w_per_mk
            step = extra.thickness_m / conductivity
            wanted = (needed - resistance(base)) / step
            room = (MAX_LAYER_THICKNESS_M - base.thickness_m) / extra.thickness_m
            if wanted > room:
                continue  # no real layer is that thick
            increments = math.ceil(wanted - _EPSILON)
            thickened.append(
                priced(
                    PricingMethod.local_estimate,
                    base,
                    base.price_eur_per_m2 + increments * extra.price_eur_per_m2,
                    base.thickness_m + increments * extra.thickness_m,
                    resistance(base) + increments * step,
                    [base, extra],
                )
            )
    if thickened:
        return min(thickened, key=lambda p: p.unit_price)
    return _DOES_NOT_MEET


def _local_equipment(
    records: Sequence[EquipmentRecord], capacity: float
) -> Union[_Price, str]:
    if not records:
        return _NO_PRICE
    sized = [
        r
        for r in records
        if r.capacity_kw is not None and r.installed_total_eur is not None
    ]
    if not sized:
        return _LACKS_SPECIFICATION

    matching = [
        r
        for r in sized
        if abs(r.capacity_kw - capacity) <= TOLERANCE * capacity + _EPSILON
    ]
    if matching:
        best = min(matching, key=lambda r: r.installed_total_eur)
        return _Price(
            PricingMethod.local_price,
            "EUR",
            best.installed_total_eur,
            [best],
            {"capacity_kw": best.capacity_kw},
        )

    # Inside a series: interpolate between the two nearest sizes. Below it: a
    # smaller unit does not cost less. Above it: never extend the line.
    estimates: list[_Price] = []
    for name in sorted({r.series for r in sized if r.series}):
        members = sorted(
            (r for r in sized if r.series == name), key=lambda r: r.capacity_kw
        )
        if capacity < members[0].capacity_kw:
            smallest = members[0]
            estimates.append(
                _Price(
                    PricingMethod.local_estimate,
                    "EUR",
                    smallest.installed_total_eur,
                    [smallest],
                    {"capacity_kw": smallest.capacity_kw},
                )
            )
            continue
        for lower, upper in zip(members, members[1:]):
            if lower.capacity_kw <= capacity <= upper.capacity_kw:
                share = (capacity - lower.capacity_kw) / (
                    upper.capacity_kw - lower.capacity_kw
                )
                total = lower.installed_total_eur + share * (
                    upper.installed_total_eur - lower.installed_total_eur
                )
                estimates.append(
                    _Price(
                        PricingMethod.local_estimate,
                        "EUR",
                        total,
                        [lower, upper],
                        {"capacity_kw": capacity},
                    )
                )
    if estimates:
        return min(estimates, key=lambda p: p.unit_price)
    return _DOES_NOT_MEET


_FAILURE_TEXT = {
    _NO_PRICE: dict.fromkeys(
        ("insulation", "windows", "equipment"),
        "{country} has no price for this measure",
    ),
    _NO_MATCHING_MATERIAL: dict.fromkeys(
        ("insulation", "windows", "equipment"),
        "{country} has no price for the requested material",
    ),
    _LACKS_SPECIFICATION: {
        "insulation": "{country}'s price does not state the thickness and conductivity of its layer",
        "windows": "{country}'s price does not state the U-value of its window",
        "equipment": "{country}'s price does not state the capacity it covers",
    },
    _DOES_NOT_MEET: {
        "insulation": "{country}'s insulation layer does not reach the target U-value",
        "windows": "{country}'s windows do not reach the target U-value",
        "equipment": "{country}'s published sizes do not cover the requested capacity",
    },
}


# ---------------------------------------------------------------------------
# Rule 4: comparable countries
# ---------------------------------------------------------------------------


def _comparable_countries(
    catalogue: Catalogue, country: str, action: RenovationAction
) -> Optional[tuple[float, int, list[_Price]]]:
    """
    The median foreign price at the destination's price level, if 3+ countries have one.

    Returns the median, how many countries it is taken over, and the one or
    two prices it falls on.
    """
    index = catalogue.price_level_index.values
    adjusted: list[tuple[float, _Price]] = []
    for other in sorted(index):
        if other == country:
            continue
        price = _local_price(catalogue, other, action)
        if not isinstance(price, _Price):
            continue
        if any(r.includes_installation is False for r in price.records):
            continue
        adjusted.append((price.unit_price * index[country] / index[other], price))
    count = len(adjusted)
    if count < MIN_COMPARABLE_COUNTRIES:
        return None
    adjusted.sort(key=lambda pair: pair[0])
    middle = adjusted[(count - 1) // 2 : count // 2 + 1]
    return (
        statistics.median(value for value, _ in middle),
        count,
        [p for _, p in middle],
    )


# ---------------------------------------------------------------------------
# Rules 5 and 6: rough estimate, or no price
# ---------------------------------------------------------------------------


def _rough_rate(
    catalogue: Catalogue, country: str, action: RenovationAction
) -> Optional[tuple[float, Sequence[Record], dict]]:
    """The country's price per m² or per kW, with the records behind it."""
    kind = _kind(action)
    if kind == "equipment":
        rated = [
            r
            for r in catalogue.equipment_for(country, action.action)
            if r.rate_eur_per_kw is not None
        ]
        if not rated:
            return None
        sized = [r for r in rated if r.capacity_kw is not None]
        if sized:
            nearest = min(sized, key=lambda r: abs(r.capacity_kw - action.capacity_kw))
            return (
                nearest.rate_eur_per_kw,
                [nearest],
                {"capacity_kw": nearest.capacity_kw},
            )
        return statistics.mean(r.rate_eur_per_kw for r in rated), rated, {}

    if kind == "windows":
        records: Sequence = catalogue.windows_for(country)
    else:
        records = [
            r
            for r in catalogue.insulation_for(country, action.action)
            if r.base_layer is None
        ]
    if not records:
        return None
    # An unknown material falls back to the average of every material.
    if action.material is not None:
        records = [
            r for r in records if _same_material(r.material, action.material)
        ] or records
    return statistics.mean(r.price_eur_per_m2 for r in records), records, {}


def _unavailable_reason(
    catalogue: Catalogue, country: str, action: RenovationAction
) -> str:
    if _kind(action) == "equipment" and catalogue.equipment_for(country, action.action):
        return (
            f"{country}'s only price for this measure is a fixed amount with no "
            "capacity, so it cannot be matched or scaled to the requested size."
        )
    return f"{country} has no price for this measure."


def _same_material(recorded: Optional[str], requested: str) -> bool:
    return (
        recorded is not None and recorded.strip().lower() == requested.strip().lower()
    )


def _provenance(records: Sequence[Record]) -> dict:
    """Source fields shared by every record behind a price; None where they differ."""

    def shared(name: str):
        values = {getattr(r, name) for r in records}
        return values.pop() if len(values) == 1 else None

    sources = list(dict.fromkeys(r.source for r in records if r.source))
    return {
        "source": "; ".join(sources) or None,
        "source_link": shared("source_link"),
        "region": shared("region"),
        "price_year": shared("price_year"),
        "includes_vat": shared("includes_vat"),
        "includes_installation": shared("includes_installation"),
    }
