"""Claret (2017) TESS-band quadratic limb-darkening coefficients, from VizieR.

Reference: Claret, A. 2017, A&A 600, A30, limb-darkening coefficients for the
TESS satellite (bibcode 2017A&A...600A..30C; VizieR J/A+A/600/A30, data DOI
10.26093/cds/vizier.36000030). Verified on 2026-11-15 from the catalogue
metadata served by the official VizieR mirror at CfA (CDS itself refused
connections): table ``J/A+A/600/A30/table25``, "a, b quadratic LDCs, ATLAS
models, all metallicities, v.tu=0,1,2,4,8 km/s for TESS (LSM, PCM)", 9586
rows; columns logg (F5.2, [cm/s2]), Teff (F6, K), Z (F4.1, log[M/H]), xi
(F4.1, km/s), aLSM, bLSM, aPCM, bPCM (F8.4), chi2, Mod.

The rows of one microturbulence are downloaded once through the mirror's ASU
service (``configs/endpoints.toml [vizier]``), cached with the request, the
sha256 and the retrieval time, and returned as a grid table (teff, logg, feh,
u1, u2) for ``golge.validation.limb_darkening``.
"""

import hashlib
import io
import json
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from golge.endpoints import endpoint
from golge.net import get, network_backoff
from golge.paths import data_dir

TABLE = "J/A+A/600/A30/table25"
COLUMNS = ("logg", "Teff", "Z", "xi", "aLSM", "bLSM", "Mod")


def parse_tsv(text: str) -> pd.DataFrame:
    """Return the rows of a VizieR ASU tab-separated reply.

    Lines starting with ``#`` are comments; of the rest, the first holds the
    column labels and the next two the units and a dashed rule.
    """
    lines = [line for line in text.splitlines() if line.strip() and not line.startswith("#")]
    if len(lines) < 3:  # noqa: PLR2004 - labels, units and rule precede the rows
        msg = "VizieR reply holds no table"
        raise ValueError(msg)
    labels = [label.strip() for label in lines[0].split("\t")]
    body = "\n".join(lines[3:])
    return pd.read_csv(io.StringIO(body), sep="\t", names=labels, header=None)


def grid_table(rows: pd.DataFrame, cfg: Mapping[str, Any]) -> pd.DataFrame:
    """Return the (teff, logg, feh, u1, u2) grid for the configured microturbulence and method.

    Only ATLAS rows (``Mod`` "A") at ``microturbulence_km_s`` are kept;
    ``coefficients`` names the method (LSM or PCM).
    """
    method = str(cfg["coefficients"])
    keep = (rows["xi"].astype(float) == float(cfg["microturbulence_km_s"])) & (
        rows["Mod"].astype(str).str.strip() == "A"
    )
    out = pd.DataFrame(
        {
            "teff": rows.loc[keep, "Teff"].astype(float),
            "logg": rows.loc[keep, "logg"].astype(float),
            "feh": rows.loc[keep, "Z"].astype(float),
            "u1": rows.loc[keep, f"a{method}"].astype(float),
            "u2": rows.loc[keep, f"b{method}"].astype(float),
        }
    )
    if out.duplicated(["teff", "logg", "feh"]).any():
        msg = f"{TABLE}: duplicate grid points at xi = {cfg['microturbulence_km_s']}"
        raise ValueError(msg)
    return out.reset_index(drop=True)


def cache_path() -> Path:
    """Return where the downloaded table is kept."""
    return data_dir() / "catalogs" / "claret2017_table25.tsv"


def load(cfg: Mapping[str, Any]) -> pd.DataFrame:
    """Return the grid table, downloading table25 once if it is not cached."""
    path = cache_path()
    if not path.is_file():
        params = {
            "-source": TABLE,
            "-out.max": "unlimited",
            "-out": ",".join(c for c in COLUMNS if c != "Mod") + ",aPCM,bPCM,Mod",
        }
        url = endpoint("vizier", "asu_tsv")
        body = get(url, params=params, timeout_s=300.0, backoff=network_backoff())
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(path.name + ".partial")
        partial.write_bytes(body)
        partial.replace(path)
        record = {
            "source_url": url,
            "params": params,
            "table": TABLE,
            "sha256": hashlib.sha256(body).hexdigest(),
            "retrieved_utc": datetime.now(UTC).isoformat(timespec="seconds"),
            "size_bytes": len(body),
        }
        path.with_name(path.name + ".provenance.json").write_text(
            json.dumps(record, indent=2), encoding="utf-8"
        )
    rows = parse_tsv(path.read_text(encoding="utf-8"))
    missing = [c for c in COLUMNS if c not in rows.columns]
    if missing:
        msg = f"{TABLE}: reply lacks columns {missing}"
        raise ValueError(msg)
    return grid_table(rows, cfg)
