"""Checks added after the review for every survivor star the rules keep open or as a candidate.

Writes ``paper/inconclusive_extra.json``. Run by hand (it queries the Gaia
archive); its output is committed and read by numbers_table.py. These are not
pre-registered tests: the vetting verdicts stay as the rules give them.

For each star whose vetting verdict is "candidate" or "TCE, vetting
inconclusive" (the three-star run and the run of every other survivor star,
with its T6 re-run), TIC 28245562 first, then the other candidates:

- Gaia DR3 astrometry, radial velocities and non-single-star entries, as in
  cand_extra.py, for the source the vetting matched to the TIC star;
- the radial-velocity variability criterion of Katz et al. (2023) and the
  smallest companion mass it implies at 30, 100, 300 and 1000 d (K at least
  half the robust peak-to-peak amplitude, a circular orbit, sin i = 1, the
  TIC mass);
- the TIC Teff, mass and radius the vetting used, and the distance from the
  Gaia DR3 parallax;
- the VSX and TESS eclipsing-binary entries within the vetting's catalogue
  radius (T6's own queries, from its vetting.json);
- Gaia DR3's own radii (FLAME and GSP-Phot, astrophysical_parameters) and,
  for information only, T3's radius percentiles and 2.5th percentile with
  each of them in place of the TIC radius (the fitted radius ratio kept: the
  fit itself is not run again).
"""

import json
from datetime import UTC, datetime
from typing import Any

import paperlib
from cand_extra import BANDS, companion_mass, gaia
from golge.catalog.gaia import gaia_from_config
from golge.catalog.tap import run_query
from golge.config import load_config

OUT = paperlib.ROOTS["repo"]() / "paper" / "inconclusive_extra.json"
INCONCLUSIVE = "TCE, vetting inconclusive"
CANDIDATE = "candidate"
LABEL = "exploratory, validation incomplete; checks added after the review, not pre-registered"
RV_ASSUMPTIONS = "K >= half the robust peak-to-peak amplitude; circular; sin i = 1; TIC mass"


def vetted() -> list[tuple[int, int, paperlib.Source, dict[str, Any]]]:
    """Return (campaign, TIC, vetting.json, vetting) of each open survivor, candidates first.

    The vetting of a star vetted after the review carries its T6 re-run
    (paperlib.survey_vetting).
    """
    first = paperlib.vetting_file(paperlib.CANDIDATE_TIC, "vetting.json")
    out = [(18, paperlib.CANDIDATE_TIC, first, json.loads(first.path.read_text(encoding="utf-8")))]
    seen = {paperlib.CANDIDATE_TIC}
    for n in range(1, 21):
        src = paperlib.preview_file(n, "triage/triage.json")
        if src is None:
            continue
        for row in json.loads(src.path.read_text(encoding="utf-8"))["survivors_shown"]:
            tic = int(row["tic_id"])
            if tic in seen:
                continue
            seen.add(tic)
            if tic in paperlib.VETTED_TICS:
                file = paperlib.vetting_file(tic, "vetting.json")
                if not file.exists():
                    continue
                v = json.loads(file.path.read_text(encoding="utf-8"))
            else:
                file = paperlib.survey_vetting_file(n, tic, "vetting.json")
                if not file.exists():
                    continue
                v = paperlib.survey_vetting(n, tic)
            if v["verdict"] in {INCONCLUSIVE, CANDIDATE}:
                out.append((n, tic, file, v))
    return [out[0], *sorted(out[1:], key=lambda r: r[3]["verdict"] != CANDIDATE)]


def gaia_radii(source: int) -> dict[str, float | None]:
    """Return Gaia DR3's FLAME and GSP-Phot radii (solar) of one source, with their intervals."""
    columns = (
        "radius_flame, radius_flame_lower, radius_flame_upper, "
        "radius_gspphot, radius_gspphot_lower, radius_gspphot_upper"
    )
    adql = f"SELECT {columns} FROM gaiadr3.astrophysical_parameters WHERE source_id = {source}"  # noqa: S608 - a number
    rows = run_query(gaia_from_config().tap_url, adql).to_pandas()
    if rows.empty:
        return {}
    row = rows.iloc[0]
    return {k: (None if row[k] != row[k] else float(row[k])) for k in rows.columns}


def nss_orbits(source: int) -> list[dict[str, Any]]:
    """Return Gaia DR3's two-body orbit solutions of one source (type, period, eccentricity)."""
    adql = (
        "SELECT nss_solution_type, period, period_error, eccentricity, eccentricity_error, "  # noqa: S608 - a number
        "semi_amplitude_primary, significance, goodness_of_fit "
        f"FROM gaiadr3.nss_two_body_orbit WHERE source_id = {source}"
    )
    rows = run_query(gaia_from_config().tap_url, adql).to_pandas()
    return [
        {
            k: (
                None
                if row[k] != row[k]
                else (str(row[k]) if k == "nss_solution_type" else float(row[k]))
            )
            for k in rows.columns
        }
        for _, row in rows.iterrows()
    ]


def t3_rescaled(v: dict[str, Any], radii: dict[str, float | None]) -> list[dict[str, Any]]:
    """Return T3's radius percentiles per event with the TIC radius and with each Gaia radius."""
    tic_radius = float(v["fit_star"]["radius_rsun"])
    out = []
    for event in v.get("T3", []):
        mid = [float(x) for x in event["percentiles"]["radius_rjup"]]
        floor = float(event["radius_rjup_p2_5"])
        rows = {"tic": {"radius_rsun": tic_radius, "radius_rjup": mid, "radius_rjup_p2_5": floor}}
        for name in ("radius_flame", "radius_gspphot"):
            r = radii.get(name)
            if r:
                scale = r / tic_radius
                rows[name] = {
                    "radius_rsun": r,
                    "radius_rjup": [x * scale for x in mid],
                    "radius_rjup_p2_5": floor * scale,
                }
        out.append({"sector": event["sector"], "radii": rows})
    return out


def catalogue_entries(v: dict[str, Any]) -> dict[str, list[str]]:
    """Return the VSX and TESS EB entries T6 found within its radius, and what it did not reach."""
    entries = v["catalogues"]["entries"]
    return {
        "vsx": [str(e.get("name")) for e in entries if str(e.get("catalogue")).lower() == "vsx"],
        "tess_ebs": [
            str(e.get("name")) for e in entries if str(e.get("catalogue")).lower() == "tess_ebs"
        ],
        "other": [
            f"{e.get('catalogue')}: {e.get('name')}"
            for e in entries
            if str(e.get("catalogue")).lower() not in {"vsx", "tess_ebs"}
        ],
        "not_reached": [str(x) for x in v["catalogues"].get("not_reached", [])],
    }


def main() -> None:
    """Write paper/inconclusive_extra.json."""
    radius = float(load_config("exploratory")["vetting"]["catalogue_arcsec"])
    stars = []
    for n, tic, src, v in vetted():
        source = int(v["gaia_target"]["gaia_dr3_source_id"])
        found = gaia([source])
        g = found["sources"][str(source)]  # type: ignore[index]
        params = v["tic"]
        mass = float(params["mass"])
        rv: dict[str, Any] = {
            "variable_katz2023": None,
            "k_min_kms": None,
            "mass_msun_at_period_days": None,
        }
        if g.get("rv_chisq_pvalue") is not None and g.get("rv_amplitude_robust") is not None:
            variable = bool(
                g["rv_chisq_pvalue"] <= 0.01  # noqa: PLR2004 - Katz et al. 2023
                and g["rv_renormalised_gof"] > 4  # noqa: PLR2004
                and g["rv_nb_transits"] >= 10  # noqa: PLR2004
            )
            k_min = 0.5 * float(g["rv_amplitude_robust"])
            rv = {
                "variable_katz2023": variable,
                "k_min_kms": k_min,
                "mass_msun_at_period_days": {
                    f"{p:g}": companion_mass(k_min, p, mass) for p in BANDS
                },
            }
        stars.append(
            {
                "campaign": n,
                "tic_id": tic,
                "vetting": str(src),
                "verdict": v["verdict"],
                "results": v["results"],
                "gaia_dr3_source_id": source,
                "gaia_dr3": g,
                "nss_entries": found["nss_entries"],
                "tic": {
                    "teff_k": params.get("Teff"),
                    "mass_msun": mass,
                    "radius_rsun": params.get("rad"),
                },
                "distance_pc_from_parallax": 1000.0 / float(g["parallax"])
                if g.get("parallax")
                else None,
                "rv": rv,
                "nss_two_body_orbits": nss_orbits(source)
                if found["nss_entries"]["nss_two_body_orbit"]  # type: ignore[index]
                else [],
                "gaia_radii": (radii := gaia_radii(source)),
                "t3_radius_with_gaia_radius": t3_rescaled(v, radii),
                "catalogues_within_arcsec": radius,
                "catalogues": catalogue_entries(v),
            }
        )
    out = {
        "label": LABEL,
        "written_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "rv_assumptions": RV_ASSUMPTIONS,
        "stars": stars,
    }
    OUT.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
