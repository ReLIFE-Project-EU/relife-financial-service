"""Canonical values shared by the cost datasets and renovation lookups."""

from enum import StrEnum, unique
from typing import Self


@unique
class Country(StrEnum):
    """Pair each canonical country name with its ISO 3166-1 alpha-2 code."""

    iso_code: str

    def __new__(cls, full_name: str, iso_code: str) -> Self:
        # Both the API and the JSON country field use the full name as the value.
        country = str.__new__(cls, full_name)
        country._value_ = full_name
        country.iso_code = iso_code
        return country

    AUSTRIA = "Austria", "AT"
    BELGIUM = "Belgium", "BE"
    BULGARIA = "Bulgaria", "BG"
    CROATIA = "Croatia", "HR"
    CYPRUS = "Cyprus", "CY"
    CZECH_REPUBLIC = "Czech Republic", "CZ"
    DENMARK = "Denmark", "DK"
    ESTONIA = "Estonia", "EE"
    FINLAND = "Finland", "FI"
    FRANCE = "France", "FR"
    GERMANY = "Germany", "DE"
    GREECE = "Greece", "GR"
    HUNGARY = "Hungary", "HU"
    IRELAND = "Ireland", "IE"
    ITALY = "Italy", "IT"
    LATVIA = "Latvia", "LV"
    LITHUANIA = "Lithuania", "LT"
    LUXEMBOURG = "Luxembourg", "LU"
    MALTA = "Malta", "MT"
    NETHERLANDS = "Netherlands", "NL"
    POLAND = "Poland", "PL"
    PORTUGAL = "Portugal", "PT"
    ROMANIA = "Romania", "RO"
    SLOVAKIA = "Slovakia", "SK"
    SLOVENIA = "Slovenia", "SI"
    SPAIN = "Spain", "ES"
    SWEDEN = "Sweden", "SE"


@unique
class Action(StrEnum):
    WALL_INSULATION = "Wall insulation"
    ADDITIONAL_WALL_INSULATION = "Wall insulation - additional"
    ACCESSIBLE_ROOF_INSULATION = "Roof insulation - Accessible"
    ROOF_MAKEOVER = "Roof insulation - Makeover"
    FLOOR_INSULATION = "Floor insulation"
    WINDOWS = "Windows"
    AIR_WATER_HEAT_PUMP = "Air-water Heat Pump"
    CONDENSING_BOILER = "Condensing boiler"
    PV = "PV"
    SOLAR_THERMAL_PANELS = "Solar thermal panels"


CAPACITY_ACTIONS = frozenset(
    {
        Action.AIR_WATER_HEAT_PUMP,
        Action.CONDENSING_BOILER,
        Action.PV,
        Action.SOLAR_THERMAL_PANELS,
    }
)

AREA_ACTIONS = frozenset(Action) - CAPACITY_ACTIONS


@unique
class PriceUnit(StrEnum):
    PER_M2 = "EUR/m2"
    PER_KW = "EUR/kW"
    FIXED = "EUR"


@unique
class PricingMethod(StrEnum):
    """How a unit price was derived from the reference prices."""

    SINGLE_PRICE = "single_price"
    AVERAGE = "average"


@unique
class PricingLimitation(StrEnum):
    """What a unit price leaves out of the renovation it prices."""

    MATERIAL_NOT_MATCHED = "material_not_matched"
    TARGET_U_VALUE_NOT_PRICED = "target_u_value_not_priced"
    PROPORTIONAL_TO_CAPACITY = "proportional_to_capacity"
