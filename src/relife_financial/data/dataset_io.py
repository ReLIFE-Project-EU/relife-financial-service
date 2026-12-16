"""Load the country files and report errors against the original JSON records."""

import json
from pathlib import Path
from reprlib import repr as short_repr
from typing import Any

from pydantic import ValidationError

from .datasets import CountryCosts
from .enums import Country

COUNTRIES_DIR = Path(__file__).with_name("countries")


def load_costs(directory: Path = COUNTRIES_DIR) -> dict[Country, CountryCosts]:
    """Load exactly one validated file per supported country at startup."""
    # Check the exact spelling even on case-insensitive filesystems.
    remaining_files = {
        path.name: path
        for path in directory.iterdir()
        if path.suffix.lower() == ".json"
    }

    costs_by_country = {}
    for country in Country:
        filename = f"{country.iso_code}.json"
        path = remaining_files.pop(filename, None)
        if path is None:
            raise ValueError(f"{directory}: missing {filename} for {country}.")
        costs_by_country[country] = _load_country(path, country)

    if remaining_files:
        unexpected = ", ".join(sorted(remaining_files))
        raise ValueError(f"{directory}: unexpected country files: {unexpected}")
    return costs_by_country


def _load_country(path: Path, expected_country: Country) -> CountryCosts:
    """Check that the country declared in the file matches its ISO filename."""
    file_label = f"{path.name} ({expected_country})"
    try:
        document = json.loads(path.read_bytes(), object_pairs_hook=_unique_fields)
    except ValueError as exc:
        raise ValueError(f"{file_label}: {exc}") from exc

    try:
        costs = CountryCosts.model_validate(document)
    except ValidationError as exc:
        raise ValueError(_validation_message(file_label, document, exc)) from None

    if costs.country != expected_country:
        raise ValueError(
            f"{path.name}: expected {expected_country}, found {costs.country}."
        )
    return costs


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Catch duplicate keys before the JSON decoder silently keeps the last price."""
    fields = {}
    for key, value in pairs:
        if key in fields:
            raise ValueError(
                f"Duplicate field {key!r}. Keep only one value "
                f"({short_repr(fields[key])} or {short_repr(value)})."
            )
        fields[key] = value
    return fields


def _validation_message(file_label: str, document: Any, error: ValidationError) -> str:
    """Show the JSON path and, for CAPEX rows, the action and material."""
    messages = []
    for issue in error.errors():
        location = issue["loc"]
        field_path = ".".join(str(part) for part in location)
        label = f"{file_label} {field_path}" if field_path else file_label

        # A path such as capex.2.unit_price points back to the original quote.
        match location:
            case ("capex", int(index), *_):
                label += _quote_label(document["capex"][index])

        messages.append(f"{label}: {issue['msg']}")
    return "\n".join(messages)


def _quote_label(record: object) -> str:
    """An invalid row may be missing some or all of its identifying fields."""
    if not isinstance(record, dict):
        return ""

    fields = ("action", "material")
    name = " / ".join(str(record[key]) for key in fields if key in record)
    return f" ({name})" if name else ""
