"""Read cost datasets and report validation errors in terms of the JSON file."""

import json
from pathlib import Path
from reprlib import repr as short_repr
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, ValidationError


class DatasetModel(BaseModel):
    """Reject misspelled fields and non-finite numbers at every level."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class JsonDataset(DatasetModel):
    """A complete dataset that can be validated from a file."""

    @classmethod
    def load(cls, path: Path) -> Self:
        try:
            document = json.loads(path.read_bytes(), object_pairs_hook=_unique_fields)
        except ValueError as exc:
            raise ValueError(f"{path.name}: {exc}") from exc

        try:
            return cls.model_validate(document)
        except ValidationError as exc:
            messages = []
            for error in exc.errors():
                location = _error_location(path.name, document, error["loc"])
                messages.append(f"{location}: {error['msg']}")
            raise ValueError("\n".join(messages)) from None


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


def _error_location(
    filename: str, document: Any, location: tuple[str | int, ...]
) -> str:
    """Add the record name to paths such as capex.json entries.0.unit_price."""
    if not location:
        return filename

    field_path = ".".join(str(part) for part in location)
    label = f"{filename} {field_path}"

    # Only errors inside an entries or absent list have a row to identify.
    if len(location) < 2 or not isinstance(location[1], int):
        return label

    section, index = location[:2]
    record = document[section][index]
    if not isinstance(record, dict):
        return label

    fields = ("country", "action", "material")
    name = " / ".join(str(record[key]) for key in fields if key in record)
    return f"{label} ({name})" if name else label
