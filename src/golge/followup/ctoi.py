"""A draft row of ExoFOP's planet-parameter bulk upload, for the author to review (F6).

Pre-registered in ``docs/reports/p3-vetting.md`` (Part D, D7). The columns
are those of ExoFOP's template ``templates/params_planet_YYYYMMDD_001.txt``
(read 2026-12-19), kept in ``configs/exploratory.toml [followup]
ctoi_columns``. Nothing here submits anything (CONVENTIONS: submission is by
hand, by the author).
"""

from collections.abc import Mapping, Sequence
from typing import Any

NOTES_LIMIT = 120  # characters, the template's limit for ``notes``


def cell(value: Any, digits: int) -> str:  # noqa: ANN401 - a number, text or nothing
    """Return a template cell: empty for a missing value, else rounded to ``digits`` decimals."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    number = float(value)
    if number != number:  # noqa: PLR0124 - NaN is the only value unequal to itself
        return ""
    return f"{number:.{digits}f}"


def row(columns: Sequence[str], values: Mapping[str, str]) -> str:
    """Return one ``|``-separated row in the template's column order; unknown names are refused."""
    unknown = set(values) - set(columns)
    if unknown:
        msg = f"not template columns: {sorted(unknown)}"
        raise ValueError(msg)
    if len(values.get("notes", "")) > NOTES_LIMIT:
        msg = f"notes exceed {NOTES_LIMIT} characters"
        raise ValueError(msg)
    return "|".join(values.get(name, "") for name in columns)


def draft(columns: Sequence[str], values: Mapping[str, str], header: Sequence[str]) -> str:
    """Return the draft file: comment lines (each opening with a backslash), columns and row."""
    lines = [f"\\ {line}" if line else "\\" for line in header]
    return "\n".join([*lines, "|".join(columns), row(columns, values), ""])
