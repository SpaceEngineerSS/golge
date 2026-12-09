"""Cotrending bases for the gate and injection stars, built by streaming (operator, 2026-11-16).

Option (a): every QLP CCD-sector a gate (fold 0) or injection star is searched
in gets a basis by the configuration ADR 0005 confirmed and the pilot adopted
(``configs/cotrend.toml [confirm]``):
- up to ``basis_cap`` random QLP stars of the CCD-sector plus ``retention_stars``
  retention stars, drawn from a QLP cone of ``[stage2] cone_radius_deg``
  around a star that needs it (as the adoption run drew around pilot stars);
- campaign, gate-pool and injection stars excluded;
- CCD placement from the light-curve header;
- the per-CCD-sector retention test, and no basis below ``basis_min`` stars,
  on unmeasurable retention or over the retention limit (those CCD-sectors
  stay uncotrended: ``configs/search.toml [uncotrended]``).

Each CCD-sector is streamed (ADR 0006): its files are downloaded, reduced to
compact arrays, the basis and retention test run on them, and the raw files
deleted once the compact copy or the header lookup holds what they gave.
"""

import json
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import pandas as pd

from golge.cotrend.apply import basis_file
from golge.data.atomic import replacing, write_text
from golge.data.budget import evict, refetchable
from golge.data.retention import check_paths, qlp_key

Key = tuple[int, int, int]


def key_name(key: Key) -> str:
    """Return the CCD-sector's file stem, as bases and retention tables name it."""
    return f"s{key[0]:04d}_c{key[1]}_{key[2]}"


def predicted_keys(selection: pd.DataFrame, priority: list[str]) -> dict[Key, list[int]]:
    """Return, per QLP CCD-sector, the stars expected to search QLP there.

    A star searches QLP in a sector when QLP has it and no product before QLP
    in ``priority`` does (``[stitch] priority``); its CCD there comes from
    ``observed_ccds`` (TESScut). Used to start bases before light curves are
    fetched; ``fetched_keys`` gives the final list.
    """
    before = priority[: priority.index("QLP")]
    out: dict[Key, list[int]] = {}
    for row in selection.to_dict("records"):
        products = json.loads(str(row["products"])) if "products" in row else {}
        qlp = {int(s) for s in products.get("QLP", [])}
        other = {int(s) for p in before for s in products.get(p, [])}
        for sector, camera, ccd in row["observed_ccds"]:
            if int(sector) in qlp - other:
                out.setdefault((int(sector), int(camera), int(ccd)), []).append(int(row["tic_id"]))
    return out


def fetched_keys(lightcurve_dir: Path, priority: list[str]) -> dict[Key, list[int]]:
    """Return, per QLP CCD-sector, the fetched stars whose stitched sector there is QLP."""
    from golge.search.stitch import choose_products  # noqa: PLC0415

    out: dict[Key, list[int]] = {}
    for path in sorted(lightcurve_dir.glob("tic*_segments.parquet")):
        segments = pd.read_parquet(path)
        if segments.empty:
            continue
        chosen = choose_products(segments, priority)
        for row in segments.to_dict("records"):
            if row["source_product"] == "QLP" and chosen.get(int(row["sector"])) == "QLP":
                key = (int(row["sector"]), int(row["camera"]), int(row["ccd"]))
                out.setdefault(key, []).append(int(row["tic_id"]))
    return out


def status(key: Key, bases_dir: Path, work: Path | Sequence[Path]) -> str:
    """Return "basis", "none" (decided: stays uncotrended) or "pending" for a CCD-sector.

    ``work`` is the builder's directory, or several: every directory whose
    ``retention/<key>_summary.json`` records a decision under the adopted
    rules (the adoption run's among them), so a CCD-sector decided once is
    never drawn again.
    """
    if basis_file(bases_dir, key).is_file():
        return "basis"
    works = [work] if isinstance(work, Path) else list(work)
    decided = any((w / "retention" / f"{key_name(key)}_summary.json").is_file() for w in works)
    return "none" if decided else "pending"


def order(needs: Mapping[Key, Iterable[int]]) -> list[Key]:
    """Return CCD-sectors with the most waiting stars first, then by sector, camera, CCD."""
    counts = Counter({k: len(set(v)) for k, v in needs.items()})
    return sorted(counts, key=lambda k: (-counts[k], k))


def release_looked_up(data: Path, lookup: Path, sectors: Iterable[int]) -> list[Path]:
    """Delete raw QLP files of the given sectors whose header lookup is recorded (ADR 0006).

    The lookup row (TIC, sector, camera, CCD) is the file's derived output;
    only files with a complete manifest entry matching their size are deleted,
    after the data-directory path check.
    """
    if not lookup.is_file():
        return []
    rows = pd.read_parquet(lookup, columns=["tic_id", "sector"])
    recorded = set(zip(rows["tic_id"].astype(int), rows["sector"].astype(int), strict=True))
    wanted = {int(s) for s in sectors}
    chosen = []
    for path in (data / "cache" / "mast" / "qlp").glob("*.fits"):
        key = qlp_key(path.name)
        if key is not None and key[1] in wanted and key in recorded and refetchable(path):
            chosen.append(path)
    deleted = []
    for path in check_paths([str(p) for p in chosen], data):
        path.unlink()
        deleted.append(path)
    return deleted


def no_basis_summary(key: Key, n_basis: int, n_retention: int, reason: str) -> dict[str, Any]:
    """Return the summary of a CCD-sector decided without a retention run (too few stars)."""
    return {
        "sector": key[0],
        "camera": key[1],
        "ccd": key[2],
        "n_basis": n_basis,
        "n_retention": n_retention,
        "enough_stars": False,
        "retention": {"measurable": False, "passed": False, "median_loss": {}},
        "retention_measurable": False,
        "basis": False,
        "reason": reason,
        "synthetic_injections": False,
    }


Steps = tuple[
    Callable[[Key], pd.DataFrame],
    Callable[[pd.DataFrame], pd.DataFrame],
    Callable[[Key, pd.DataFrame], dict[str, Any]],
]


def build_key(key: Key, steps: Steps, cfg: Mapping[str, Any], work: Path) -> dict[str, Any]:
    """Draw, fetch and run one CCD-sector; return its summary (also written by ``run``).

    ``steps`` is (draw, fetch, run): ``draw(key)`` returns the chosen stars
    with their role (basis or
    retention); ``fetch(plan)`` adds each row's cache path; ``run(key,
    sample)`` compacts the files, runs the retention test and writes the
    basis. Below ``basis_min`` basis stars nothing is fetched and the
    CCD-sector is recorded without a basis.
    """
    draw, fetch, run = steps
    plan = draw(key)
    n_basis = int((plan["role"] == "basis").sum()) if len(plan) else 0
    n_retention = int((plan["role"] == "retention").sum()) if len(plan) else 0
    out = work / "retention"
    out.mkdir(parents=True, exist_ok=True)
    with replacing(out / f"{key_name(key)}_plan.parquet") as partial:
        plan.assign(sector=key[0]).to_parquet(partial, index=False)
    if n_basis < int(cfg["basis_min"]):
        summary = no_basis_summary(key, n_basis, n_retention, "fewer than basis_min basis stars")
        # The summary is the recorded decision (status): whole or not at all.
        write_text(out / f"{key_name(key)}_summary.json", json.dumps(summary, indent=2))
        return summary
    sample = fetch(plan)
    with replacing(out / f"{key_name(key)}_sample.parquet") as partial:
        sample.to_parquet(partial, index=False)
    return run(key, sample.dropna(subset=["path"]))


def keep_under_budget(data: Path, budget: int) -> int:
    """Evict re-fetchable raw files beyond the budget; return how many."""
    return len(evict(data, budget))


POLICY = "policy.json"


def build_set(needs: Mapping[Key, Iterable[int]], min_stars: int) -> set[Key]:
    """Return the CCD-sectors with at least ``min_stars`` gate or injection stars (option b)."""
    return {k for k, v in needs.items() if len(set(v)) >= min_stars}


def freeze_policy(work: Path, needs: Mapping[Key, Iterable[int]], min_stars: int) -> dict[str, Any]:
    """Write the frozen basis policy once and return it; an existing one is returned unchanged.

    Option (b) (operator decision 2026-11-21): a CCD-sector gets a basis
    when at least ``min_stars`` gate (fold 0) or injection stars are
    searched in it; every other QLP CCD-sector stays uncotrended (flagged,
    uncotrended thresholds), as do CCD-sectors absent from the list. Frozen
    when both star lists exist, before any QLP star is searched, so no star
    is searched uncotrended on a CCD-sector that gets a basis later.
    """
    import hashlib  # noqa: PLC0415

    path = work / POLICY
    if path.is_file():
        frozen: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return frozen
    build = sorted(build_set(needs, min_stars))
    body = {
        "min_stars": min_stars,
        "build": [key_name(k) for k in build],
        "counts": {key_name(k): len(set(v)) for k, v in sorted(needs.items())},
    }
    digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    from datetime import UTC, datetime  # noqa: PLC0415

    policy = {
        **body,
        "sha256": digest,
        "frozen_utc": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    partial = path.with_name(path.name + ".partial")
    partial.write_text(json.dumps(policy, indent=2), encoding="utf-8")
    partial.replace(path)
    return policy


def freeze_addendum(
    work: Path, name: str, build: Iterable[str], counts: Mapping[str, int], min_stars: int
) -> dict[str, Any]:
    """Write ``policy_<name>.json`` once and return it; an existing one is returned unchanged.

    An addendum adds CCD-sectors to build for a later star list (gate fold 1,
    operator rule of 2026-12-01) without rewriting the frozen policy.
    ``build``: CCD-sector names; ``counts``: that list's stars per CCD-sector.
    """
    import hashlib  # noqa: PLC0415
    from datetime import UTC, datetime  # noqa: PLC0415

    path = work / f"policy_{name}.json"
    if path.is_file():
        frozen: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return frozen
    body = {
        "name": name,
        "min_stars": min_stars,
        "build": sorted(build),
        "counts": dict(sorted(counts.items())),
    }
    digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    addendum = {
        **body,
        "sha256": digest,
        "frozen_utc": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    partial = path.with_name(path.name + ".partial")
    partial.write_text(json.dumps(addendum, indent=2), encoding="utf-8")
    partial.replace(path)
    return addendum


def load_policy(work: Path) -> dict[str, Any] | None:
    """Return the frozen policy with every addendum's CCD-sectors added to ``build``, or None."""
    path = work / POLICY
    if not path.is_file():
        return None
    policy: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    build = set(policy["build"])
    addenda = sorted(work.glob("policy_*.json"))
    for extra in addenda:
        build |= set(json.loads(extra.read_text(encoding="utf-8"))["build"])
    return {**policy, "build": sorted(build), "addenda": [a.name for a in addenda]}


def policy_status(
    key: Key, bases_dir: Path, decided: Path | Sequence[Path], policy: Mapping[str, Any] | None
) -> str:
    """Return "basis", "none", "uncotrended" (not built under option b) or "pending".

    Without a frozen policy a CCD-sector without a basis or a decision is
    "pending": the search waits until the policy is frozen.
    """
    state = status(key, bases_dir, decided)
    if state != "pending":
        return state
    if policy is None:
        return "pending"
    return "pending" if key_name(key) in set(policy["build"]) else "uncotrended"
