"""Catalogue matches of a target and its neighbours (test T6) and the overall verdict (A3).

Pre-registered in ``docs/reports/p3-vetting.md`` (A2, T6 and A3); levels in
``configs/exploratory.toml [vetting]``. A catalogue entry belongs to the
target when the target is the TIC star nearest to the entry's position, or
when it names the target's TIC or Gaia source; otherwise to a neighbour.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

import numpy as np

ECLIPSING = "eclipsing binary"
VARIABLE = "variable"
LISTED = "listed"
SIMBAD_ECLIPSING = "EB*"
PASS, FAIL, INCONCLUSIVE = "PASS", "FAIL", "INCONCLUSIVE"


@dataclass(frozen=True, slots=True)
class Entry:
    """One catalogue entry within the radius of the target."""

    catalogue: str
    name: str
    kind: str
    on_target: bool
    separation_arcsec: float
    detail: str = ""


def simbad_parent(otype: str, paths: Mapping[str, str]) -> str:
    """Return the last element of a SIMBAD object type's path (``otypedef.path``).

    A candidate type ("EB?") shares the path of its type ("* > ** > EB*"),
    so it maps to that type; an unknown type maps to itself.
    """
    path = paths.get(otype.strip(), "")
    return path.rsplit(">", 1)[-1].strip() if path else otype.strip()


def simbad_kind(otype: str, paths: Mapping[str, str], variable: Iterable[str]) -> str:
    """Return the kind of a SIMBAD object type: eclipsing binary, variable or only listed."""
    parent = simbad_parent(otype, paths)
    if parent == SIMBAD_ECLIPSING:
        return ECLIPSING
    if parent in set(variable):
        return VARIABLE
    return LISTED


def vsx_kind(vsx_type: str, eclipsing: Iterable[str]) -> str:
    """Return the kind of a VSX entry: every VSX star is a variable, some eclipsing.

    VSX types are written with uncertainty marks and combinations ("EA:",
    "EA+DSCT", "EA|EB"): the entry is eclipsing when any part is an eclipsing
    type of ``[eb_candidates] vsx_eclipsing_types``.
    """
    wanted = set(eclipsing)
    parts = [p.strip().rstrip(":") for p in str(vsx_type).replace("|", "+").split("+")]
    return ECLIPSING if any(p in wanted for p in parts if p) else VARIABLE


def gaia_kind(in_eclipsing_binary: object) -> str:
    """Return the kind of a Gaia DR3 ``vari_summary`` row from ``in_vari_eclipsing_binary``."""
    return ECLIPSING if str(in_eclipsing_binary).strip().lower() == "true" else VARIABLE


def nearest_is_target(
    position: tuple[float, float], stars: Sequence[tuple[int, float, float]], target: int
) -> bool:
    """Return whether the target is the star nearest a position (degrees; small angles)."""
    if not stars:
        return False
    ra, dec = position
    cosd = float(np.cos(np.radians(dec)))
    distances = [np.hypot((s_ra - ra) * cosd, s_dec - dec) for _, s_ra, s_dec in stars]
    return int(stars[int(np.argmin(distances))][0]) == int(target)


def verdict(entries: Sequence[Entry], unreached: Sequence[str]) -> tuple[str, str]:
    """Return T6's result and its reason."""
    on_target = [e for e in entries if e.on_target]
    target_eb = [e for e in on_target if e.kind == ECLIPSING]
    near_eb = [e for e in entries if not e.on_target and e.kind == ECLIPSING]
    target_var = [e for e in on_target if e.kind == VARIABLE]

    def names(rows: Sequence[Entry]) -> str:
        return ", ".join(f"{e.catalogue} {e.name} ({e.separation_arcsec:.0f} arcsec)" for e in rows)

    parts = []
    if target_eb:
        parts.append(f"target is an eclipsing binary in {names(target_eb)}")
    if near_eb:
        parts.append(f"eclipsing binary nearby: {names(near_eb)}")
    if target_var:
        parts.append(f"target listed as a variable: {names(target_var)}")
    if unreached:
        parts.append(f"not reached: {', '.join(unreached)}")
    text = (
        "; ".join(parts) or f"{len(entries)} entries within the radius, none a binary or variable"
    )
    if target_eb:
        return FAIL, text
    if near_eb or target_var or unreached:
        return INCONCLUSIVE, text
    return PASS, text


def overall(results: Mapping[str, str]) -> tuple[str, list[str]]:
    """Return the A3 verdict and the tests that decide it.

    ``results`` maps each test that applies (T1 to T6) to PASS, FAIL or
    INCONCLUSIVE. Candidate: T1, T3, T6 and T4/T5 where they apply PASS, and
    T2 PASS or INCONCLUSIVE with T1 PASS. Not a candidate: any FAIL.
    Otherwise TCE, vetting inconclusive.
    """
    failed = [name for name, value in results.items() if value == FAIL]
    if failed:
        return "not a candidate", failed
    required = [name for name in results if name != "T2"]
    open_tests = [name for name in required if results[name] != PASS]
    t2_ok = results.get("T2") == PASS or (
        results.get("T2") == INCONCLUSIVE and results.get("T1") == PASS
    )
    if not t2_ok:
        open_tests.append("T2")
    if open_tests:
        return "TCE, vetting inconclusive", open_tests
    return "candidate", []
