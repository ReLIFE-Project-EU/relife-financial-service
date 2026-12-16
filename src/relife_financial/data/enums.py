"""Canonical values shared by the cost datasets and renovation lookups."""

from enum import StrEnum, unique


@unique
class Country(StrEnum):
    AUSTRIA = "Austria"
    BELGIUM = "Belgium"
    BULGARIA = "Bulgaria"
    CROATIA = "Croatia"
    CYPRUS = "Cyprus"
    CZECH_REPUBLIC = "Czech Republic"
    DENMARK = "Denmark"
    ESTONIA = "Estonia"
    FINLAND = "Finland"
    FRANCE = "France"
    GERMANY = "Germany"
    GREECE = "Greece"
    HUNGARY = "Hungary"
    IRELAND = "Ireland"
    ITALY = "Italy"
    LATVIA = "Latvia"
    LITHUANIA = "Lithuania"
    LUXEMBOURG = "Luxembourg"
    MALTA = "Malta"
    NETHERLANDS = "Netherlands"
    POLAND = "Poland"
    PORTUGAL = "Portugal"
    ROMANIA = "Romania"
    SLOVAKIA = "Slovakia"
    SLOVENIA = "Slovenia"
    SPAIN = "Spain"
    SWEDEN = "Sweden"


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
