"""Per-duration masked-pass boxes of stored detections, measured again.

The duo depth test compares two events at a common trial duration (design
correction of 2026-12-01, ``golge.search.duo.pair_events``), which needs each
detection's masked-pass box at every trial duration near its own
(``golge.search.single.duration_trials``). Searches run since then store them
with each detection (``masked_trials``). Detections stored before did not, so
the duo thresholds could not be recalibrated from them as they were.

These functions measure the boxes again for stored detections, with the
steps of the search that produced them: the same light curve, cleaning,
cotrending, search-pass detrend, variant or null realization, and masked
detrend. No event is searched for; only the stored ones are measured. Each
returns, beside the boxes, whether the best box reproduces the stored
masked-pass measurement, which is the check that the steps are the same.
"""

from collections.abc import Mapping, Sequence
from dataclasses import fields
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from golge.config import load_config
from golge.detrend.window import windows_by_duration
from golge.search import single
from golge.search.null import _layouts, null_flux
from golge.search.pipeline import (
    _t14_max,
    apply_variant,
    masked_detection,
    prepare_light_curve,
    search_pass,
    stellar_parameters,
    trials_json,
)
from golge.search.stitch import StarLightCurve, load_star

# Relative agreement of a re-measured depth with the stored one to count as reproduced.
REPRODUCED_RTOL = 1e-9


def _events(detections: pd.DataFrame) -> list[single.SingleEvent]:
    names = [f.name for f in fields(single.SingleEvent)]
    out = []
    for row in detections.to_dict("records"):
        values = {n: row[f"search_{n}"] for n in names if f"search_{n}" in row}
        values["sector"], values["n_points"] = int(values["sector"]), int(values["n_points"])
        out.append(single.SingleEvent(**values))
    return out


class _Prepared:
    """One star's light curve and search-pass flux at the durations its detections need."""

    def __init__(self, job: Mapping[str, Any], needed: Sequence[float]) -> None:
        detrend_cfg, search_cfg = load_config("detrend"), load_config("search")
        lc = load_star(
            Path(job["lightcurve_dir"]), int(job["tic_id"]), search_cfg["stitch"]["priority"]
        )
        if job.get("injections"):
            from golge.validation.injection import apply_job_injections  # noqa: PLC0415

            lc = apply_job_injections(lc, job)
        stellar = stellar_parameters(job["stellar"], detrend_cfg["fallback"])
        self.lc, self.masks, cotrend_context = prepare_light_curve(lc, job, detrend_cfg)
        self.durations = single.duration_grid(
            search_cfg["single"], _t14_max(stellar, detrend_cfg["window"])
        )
        windows = windows_by_duration(
            self.durations, self.lc.product_by_sector(), detrend_cfg["window"]
        )
        self.indices = sorted({self.durations.index(float(d)) for d in needed})
        self.raw = dict(
            zip(
                self.indices,
                search_pass(
                    self.lc,
                    self.masks.good,
                    {s: [w[i] for i in self.indices] for s, w in windows.items()},
                ),
                strict=True,
            )
        )
        self.context: dict[str, Any] = {
            "search_cfg": search_cfg,
            "masked_cfg": detrend_cfg["masked"],
            "durations": self.durations,
            **cotrend_context,
        }
        self.gap = float(detrend_cfg["masks"]["orbit_gap_days"])


def _measure(
    prepared: _Prepared,
    events: Sequence[single.SingleEvent],
    stored: pd.DataFrame,
    flux_of: Mapping[int, np.ndarray],
) -> tuple[list[str], list[bool]]:
    lc: StarLightCurve = prepared.lc
    texts, same = [], []
    for event, row in zip(events, stored.to_dict("records"), strict=True):
        index = prepared.durations.index(float(event.duration_days))
        flats = (prepared.raw[index], flux_of[index])
        detection = masked_detection(lc, prepared.masks.good, flats, event, prepared.context)
        texts.append(trials_json(detection.trials))
        old = row.get("masked_depth")
        if detection.masked is None or old is None or not np.isfinite(float(old)):
            same.append(detection.masked is None and (old is None or not np.isfinite(float(old))))
        else:
            same.append(bool(np.isclose(detection.masked.depth, float(old), rtol=REPRODUCED_RTOL)))
    return texts, same


def observed_trials(job: Mapping[str, Any], detections: pd.DataFrame) -> pd.DataFrame:
    """Return the stored detections of one searched star with ``masked_trials`` added.

    ``job``: the search job that produced them (an injection-recovery job
    with its injections, or an observed search). Adds ``masked_trials`` (the
    JSON text the search now stores) and ``reproduced``.
    """
    out = detections.copy()
    if out.empty:
        return out.assign(masked_trials=[], reproduced=[])
    variant = str(job.get("search_variant", job["variant"]))
    prepared = _Prepared(job, list(out["search_duration_days"]))
    flux_of = {
        i: apply_variant(prepared.lc, f, variant, int(job["seed"])) for i, f in prepared.raw.items()
    }
    texts, same = _measure(prepared, _events(out), out, flux_of)
    return out.assign(masked_trials=texts, reproduced=same)


def null_trials(job: Mapping[str, Any], detections: pd.DataFrame) -> pd.DataFrame:
    """Return one star's stored null detections with ``masked_trials`` added.

    ``job``: the null job (``golge.search.null.far_star``), with ``variant``
    the family and ``seed`` as that run set it. Only realizations with at
    least two detections are measured (a duo needs two); the others get an
    empty list. Adds ``masked_trials`` and ``reproduced`` (None where not
    measured).
    """
    out = detections.copy()
    out["masked_trials"] = "[]"
    out["reproduced"] = None
    if out.empty:
        return out
    counts = out.groupby("realization")["search_snr"].transform("size")
    todo = out[counts >= 2]  # noqa: PLR2004 - a pair
    if todo.empty:
        return out
    family, seed = str(job["variant"]), int(job["seed"])
    prepared = _Prepared(job, list(todo["search_duration_days"]))
    layouts = dict(
        zip(
            prepared.indices,
            _layouts(prepared.lc, [prepared.raw[i] for i in prepared.indices], prepared.gap),
            strict=True,
        )
    )
    for realization, group in todo.groupby("realization"):
        r_seed = seed + 1_000_003 * int(str(realization))
        indices = {prepared.durations.index(float(d)) for d in group["search_duration_days"]}
        flux_of = {
            i: null_flux(
                prepared.lc, prepared.raw[i], family, r_seed, prepared.gap, layout=layouts[i]
            )
            for i in indices
        }
        texts, same = _measure(prepared, _events(group), group, flux_of)
        out.loc[group.index, "masked_trials"] = texts
        out.loc[group.index, "reproduced"] = same
    return out
