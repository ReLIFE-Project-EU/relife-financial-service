"""
OPEX lookup module.

Loads ReLIFE_OPEX.xlsx once at module import time and exposes compute_opex().
CAPEX prices live in the JSON catalogue (see relife_financial.pricing).
"""
from __future__ import annotations

from pathlib import Path

import openpyxl

from ..pricing.catalogue import COUNTRIES, canonical_country

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
_DATA_DIR = Path(__file__).parent
_OPEX_FILE = _DATA_DIR / "ReLIFE_OPEX.xlsx"

# OPEX column header → canonical renovation action name
_OPEX_COLUMN_MAP: dict[str, str] = {
    "Heat Pump":     "Air-water Heat Pump",
    "Gas Boiler":    "Condensing boiler",
    "PV":            "PV",
    "Solar Thermal": "Solar thermal panels",
}

# ---------------------------------------------------------------------------
# Internal storage
# ---------------------------------------------------------------------------
# opex_table[country][action] = annual_cost (EUR/year)
_opex_table: dict[str, dict[str, float]] = {}


# ---------------------------------------------------------------------------
# Loaders (called once at module import)
# ---------------------------------------------------------------------------

def _load_opex() -> None:
    wb = openpyxl.load_workbook(_OPEX_FILE, data_only=True, read_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    headers = [str(h) if h is not None else "" for h in rows[0]]
    # Map column index → canonical action name
    col_action: dict[int, str] = {
        i: _OPEX_COLUMN_MAP[h]
        for i, h in enumerate(headers)
        if h in _OPEX_COLUMN_MAP
    }
    for row in rows[1:]:
        if not row[0]:
            continue
        country = canonical_country(str(row[0]))
        if country is None:
            continue
        _opex_table[country] = {
            action_name: float(row[col_idx]) if row[col_idx] is not None else 0.0
            for col_idx, action_name in col_action.items()
        }
    wb.close()


# Eagerly load the file on module import
_load_opex()


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def compute_opex(country: str, actions: list) -> float:
    """
    Compute total annual O&M cost (EUR/year) for a renovation package.

    Insulation and windows have no OPEX entry and contribute 0.

    Raises
    ------
    ValueError
        If the country is not supported.
    """
    name = canonical_country(country)
    if name not in _opex_table:
        raise ValueError(
            f"Country '{country}' is not supported. "
            f"Supported: {', '.join(COUNTRIES)}"
        )

    return sum(_opex_table[name].get(act.action, 0.0) for act in actions)
