"""Compare the search outputs of the same stars from two platforms, column by column.

Rules and limits: ``configs/equivalence.toml``. A table passes when it has
the same columns and rows as the reference and every column is within its
rule: identical for integers, text and true/false values; within ``max_z``
of the reference's uncertainty for a quantity that has one; within ``atol +
rtol |a|`` for every other number, also inside nested values (lists and
mappings stored in a cell). Two missing values (NaN, None) are equal.
"""

import math
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import pandas as pd


def _number(value: Any) -> bool:  # noqa: ANN401 - a cell of any type
    return isinstance(value, (int, float, np.integer, np.floating)) and not isinstance(value, bool)


def _missing(value: Any) -> bool:  # noqa: ANN401 - a cell of any type
    return value is None or (_number(value) and math.isnan(float(value)))


def nested_difference(a: Any, b: Any, rtol: float, atol: float) -> float:  # noqa: ANN401, PLR0911
    """Return the largest excess over the tolerance inside two cells, or inf when they differ.

    0.0 when the cells are equal within ``atol + rtol |a|``; a positive
    ratio |a - b| / (atol + rtol |a|) above 1 when a number is outside it;
    ``inf`` for a difference that no tolerance covers (another type, length,
    key, text or truth value).
    """
    if _missing(a) or _missing(b):
        return 0.0 if _missing(a) and _missing(b) else math.inf
    if isinstance(a, np.ndarray):
        a = a.tolist()
    if isinstance(b, np.ndarray):
        b = b.tolist()
    if isinstance(a, Mapping) and isinstance(b, Mapping):
        if set(a) != set(b):
            return math.inf
        return max((nested_difference(a[k], b[k], rtol, atol) for k in a), default=0.0)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        if len(a) != len(b):
            return math.inf
        pairs = zip(a, b, strict=True)
        return max((nested_difference(x, y, rtol, atol) for x, y in pairs), default=0.0)
    if _number(a) and _number(b):
        if isinstance(a, (int, np.integer)) and isinstance(b, (int, np.integer)):
            return 0.0 if int(a) == int(b) else math.inf
        ratio = abs(float(a) - float(b)) / (atol + rtol * abs(float(a)))
        return 0.0 if ratio <= 1.0 else ratio
    return 0.0 if type(a) is type(b) and a == b else math.inf


def _float_column(ref: pd.Series, other: pd.Series) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    a = ref.to_numpy(dtype=float)
    b = other.to_numpy(dtype=float)
    both = np.isfinite(a) & np.isfinite(b)
    same_gap = (np.isnan(a) & np.isnan(b)) | (np.isinf(a) & np.isinf(b) & (a == b))
    return a, b, both | same_gap


def compare_column(
    name: str, ref: pd.DataFrame, other: pd.DataFrame, cfg: Mapping[str, Any]
) -> dict[str, Any]:
    """Return the comparison of one column: its rule, the largest difference and the verdict."""
    rtol, atol, max_z = float(cfg["rtol"]), float(cfg["atol"]), float(cfg["max_z"])
    row: dict[str, Any] = {"column": name, "rows": len(ref), "differing": 0, "largest": 0.0}
    a_col, b_col = ref[name], other[name]
    if a_col.dtype != b_col.dtype:
        return {**row, "rule": "same type", "largest": math.inf, "limit": 0.0, "ok": False}
    if pd.api.types.is_float_dtype(a_col.dtype):
        a, b, comparable = _float_column(a_col, b_col)
        finite = np.isfinite(a) & np.isfinite(b)
        diff = np.where(finite, np.abs(a - b), 0.0)
        row["differing"] = int((diff > 0).sum() + (~comparable).sum())
        error = dict(cfg.get("uncertainty_of", {})).get(name)
        if error is not None and error in ref.columns:
            sigma = ref[error].to_numpy(dtype=float)
            usable = finite & np.isfinite(sigma) & (sigma > 0)
            z = np.where(usable, diff / np.where(usable, sigma, 1.0), 0.0)
            # Without a usable uncertainty the number falls under the general rule.
            excess = np.where(finite & ~usable, diff / (atol + rtol * np.abs(a)), 0.0)
            ok = bool(comparable.all() and (z <= max_z).all() and (excess <= 1.0).all())
            return {
                **row,
                "rule": f"within {max_z} of {error}",
                "largest": float(z.max(initial=0.0)),
                "limit": max_z,
                "ok": ok,
            }
        ratio = np.where(finite, diff / (atol + rtol * np.abs(np.where(finite, a, 0.0))), 0.0)
        return {
            **row,
            "rule": f"|a-b| <= {atol:g} + {rtol:g}|a|",
            "largest": float(ratio.max(initial=0.0)),
            "limit": 1.0,
            "ok": bool(comparable.all() and (ratio <= 1.0).all()),
        }
    if a_col.dtype == object:
        pairs = zip(a_col.tolist(), b_col.tolist(), strict=True)
        cells = [nested_difference(x, y, rtol, atol) for x, y in pairs]
        return {
            **row,
            "rule": "nested values: numbers by the general rule, the rest identical",
            "differing": int(sum(e > 0 for e in cells)),
            "largest": float(max(cells, default=0.0)),
            "limit": 1.0,
            "ok": all(e == 0.0 for e in cells),
        }
    unequal = int((a_col.to_numpy() != b_col.to_numpy()).sum())
    return {
        **row,
        "rule": "identical",
        "differing": unequal,
        "largest": float(unequal),
        "limit": 0.0,
        "ok": unequal == 0,
    }


def compare_tables(
    ref: pd.DataFrame, other: pd.DataFrame, cfg: Mapping[str, Any], ignore: Sequence[str] = ()
) -> list[dict[str, Any]]:
    """Return one comparison row per column, preceded by a row for the table's shape.

    The rows are compared in the order they were written (the search writes
    them in a fixed order). A table with other columns or another number of
    rows fails as a whole and its columns are not compared.
    """
    kept = [c for c in ref.columns if c not in set(ignore)]
    theirs = [c for c in other.columns if c not in set(ignore)]
    shape_ok = kept == theirs and len(ref) == len(other)
    shape = {
        "column": "(rows and columns)",
        "rule": "the same columns and number of rows",
        "rows": len(ref),
        "differing": 0 if shape_ok else abs(len(ref) - len(other)) + len(set(kept) ^ set(theirs)),
        "largest": 0.0 if shape_ok else math.inf,
        "limit": 0.0,
        "ok": shape_ok,
    }
    if not shape_ok:
        return [shape]
    a, b = ref.reset_index(drop=True), other.reset_index(drop=True)
    return [shape, *(compare_column(name, a, b, cfg) for name in kept)]
