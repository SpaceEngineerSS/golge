"""Output consistency check: analyses combine only outputs of one run and configuration.

Every per-star job writes a ``tic*_summary.json`` with its ``config_hash`` and
``run_id`` (a run is one step under one configuration hash; see
``golge.campaign.runner``). Before an analysis combines per-star outputs, it
checks that all of them share one (config_hash, run_id); outputs written
before run IDs were recorded count as run ID ``unrecorded``.

The only exceptions are listed in ``configs/run_overrides.toml``: each entry
names a campaign, step, stars and variants, the configuration hash and run ID
those outputs carry, and the reason and commit. A listed output must carry
exactly the listed values. Anything else that differs stops the analysis with
an error naming the files.

Added 2026-11-03 after a superseded false-alarm run overwrote the outputs of
one star in the final run (see commit 5ed61f0).
"""

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from golge.config import configs_dir, load_toml

UNRECORDED = "unrecorded"
MAX_LISTED = 10


class InconsistentOutputsError(RuntimeError):
    """Outputs of different runs or configurations were about to be combined."""


@dataclass(frozen=True, slots=True)
class OutputRecord:
    """The provenance of one per-star output."""

    path: Path
    tic_id: int
    variant: str
    config_hash: str
    run_id: str


def summary_records(directories: Iterable[Path]) -> list[OutputRecord]:
    """Read the provenance of every ``tic*_summary.json`` in the directories."""
    records = []
    for directory in directories:
        for path in sorted(directory.glob("tic*_summary.json")):
            summary = json.loads(path.read_text(encoding="utf-8"))
            records.append(
                OutputRecord(
                    path=path,
                    tic_id=int(summary["tic_id"]),
                    variant=str(summary.get("variant") or summary.get("family") or directory.name),
                    config_hash=str(summary.get("config_hash") or UNRECORDED),
                    run_id=str(summary.get("run_id") or UNRECORDED),
                )
            )
    return records


def load_overrides(path: Path | None = None) -> list[dict[str, Any]]:
    """Return the documented exceptions of ``configs/run_overrides.toml``."""
    source = path or configs_dir() / "run_overrides.toml"
    if not source.is_file():
        return []
    return [dict(entry) for entry in load_toml(source).get("override", [])]


def pinned_search_hash(campaign: str, variant: str, path: Path | None = None) -> str | None:
    """Return the search hash pinned for a campaign's variant, or None.

    ``configs/run_overrides.toml`` ``[[pin]]`` entries: ``campaign``,
    ``variant_prefixes`` and ``search_config_hash``, with the reason and
    commit. Jobs of a pinned variant keep the configuration hash they ran
    under when a later configuration change cannot affect them, so they are
    not rerun; the entry says why that holds. A retired entry pins nothing.
    """
    source = path or configs_dir() / "run_overrides.toml"
    if not source.is_file():
        return None
    for entry in load_toml(source).get("pin", []):
        if entry.get("retired") or entry["campaign"] != campaign:
            continue
        if any(variant.startswith(str(prefix)) for prefix in entry["variant_prefixes"]):
            return str(entry["search_config_hash"])
    return None


def _override_for(
    record: OutputRecord, overrides: Sequence[Mapping[str, Any]], scope: tuple[str, str]
) -> Mapping[str, Any] | None:
    campaign, step = scope
    for entry in overrides:
        # A retired entry documents outputs that were archived; it no longer
        # exempts anything (its reason stays in the file).
        if entry.get("retired"):
            continue
        if (
            entry["campaign"] == campaign
            and entry["step"] == step
            and record.tic_id in {int(t) for t in entry["tic_ids"]}
            and record.variant in set(entry["variants"])
        ):
            return entry
    return None


def _listing(records: Sequence[OutputRecord]) -> str:
    shown = ", ".join(str(r.path) for r in records[:MAX_LISTED])
    more = f" and {len(records) - MAX_LISTED} more" if len(records) > MAX_LISTED else ""
    return shown + more


def check_outputs(
    records: Sequence[OutputRecord],
    scope: tuple[str, str],
    overrides: Sequence[Mapping[str, Any]] | None = None,
) -> tuple[str, str]:
    """Return the shared (config_hash, run_id) of the outputs, or raise.

    Parameters
    ----------
    records
        Provenance of the outputs to be combined.
    scope
        (campaign, step), to match override entries.
    overrides
        Documented exceptions; read from configs/run_overrides.toml when None.

    Raises
    ------
    InconsistentOutputsError
        If the outputs not covered by an override carry more than one
        (config_hash, run_id), or an overridden output does not carry the
        values its entry lists. The message names the files.
    """
    entries = load_overrides() if overrides is None else list(overrides)
    groups: dict[tuple[str, str], list[OutputRecord]] = {}
    problems = []
    for record in records:
        entry = _override_for(record, entries, scope)
        if entry is None:
            groups.setdefault((record.config_hash, record.run_id), []).append(record)
            continue
        expected = (str(entry["config_hash"]), str(entry.get("run_id") or UNRECORDED))
        if (record.config_hash, record.run_id) != expected:
            problems.append(
                f"{record.path} carries config_hash {record.config_hash}, run_id "
                f"{record.run_id}; its override ({entry.get('commit')}) lists {expected}"
            )
    if len(groups) > 1:
        parts = [
            f"config_hash {h[:12]}, run_id {r}: {len(g)} outputs ({_listing(g)})"
            for (h, r), g in sorted(groups.items(), key=lambda item: -len(item[1]))
        ]
        problems.append("outputs of different runs or configurations: " + "; ".join(parts))
    if problems:
        raise InconsistentOutputsError(
            f"{scope[0]}/{scope[1]}: refusing to combine outputs. " + " | ".join(problems)
        )
    if not groups:
        return (UNRECORDED, UNRECORDED)
    return next(iter(groups))


def check_frame_hash(frame: pd.DataFrame, column: str, path: Path) -> str:
    """Return the single value of a provenance column of one table, or raise."""
    values = sorted({str(v) for v in frame[column].dropna()})
    if len(values) != 1:
        msg = (
            f"{path}: column {column} holds {len(values)} values ({values[:5]}); refusing to use it"
        )
        raise InconsistentOutputsError(msg)
    return values[0]
