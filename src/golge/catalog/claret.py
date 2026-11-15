"""Claret (2017) TESS-band quadratic limb-darkening coefficients, from VizieR.

Reference: Claret, A. 2017, A&A 600, A30, limb-darkening coefficients for the
TESS satellite (bibcode 2017A&A...600A..30C; VizieR J/A+A/600/A30, data DOI
10.26093/cds/vizier.36000030). Verified on 2026-11-15 from the catalogue
metadata served by the official VizieR mirror at CfA (CDS itself refused
connections): table ``J/A+A/600/A30/table25``, "a, b quadratic LDCs, ATLAS
models, all metallicities, v.tu=0,1,2,4,8 km/s for TESS (LSM, PCM)", 9586
rows; columns logg (F5.2, [cm/s2]), Teff (F6, K), Z (F4.1, log[M/H]), xi
(F4.1, km/s), aLSM, bLSM, aPCM, bPCM (F8.4), chi2, Mod.

The PHOENIX quadratic table ``J/A+A/600/A30/tableab`` ("a,b quadratic LDCs
PHOENIX", 1372 rows) has logg [2.5/6.0], Teff [1500/12000] K, Z = 0 only and
L/HP = 2, the same LSM and PCM columns, and two codes explained in the
catalogue notes (checked on the same mirror, 2026-11-15): Type (note G1) q =
quasi-spherical, r = r method, s = spherical; Mod (note G3) PD =
PHOENIX-DRIFT, PC = PHOENIX-COND, A = ATLAS. PHOENIX-COND covers 2300-12000 K
and log g 2.5-6.0; PHOENIX-DRIFT 1500-3000 K.

Both tables are downloaded once through the mirror's ASU service
(``configs/endpoints.toml [vizier]``), cached with the request, the sha256
and the retrieval time, and returned as grid tables (teff, logg, feh, u1, u2;
PHOENIX without feh) for ``golge.validation.limb_darkening``.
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
PHOENIX_TABLE = "J/A+A/600/A30/tableab"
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


def phoenix_grid(rows: pd.DataFrame, cfg: Mapping[str, Any]) -> pd.DataFrame:
    """Return the (teff, logg, u1, u2) grid of the configured PHOENIX model and type."""
    method = str(cfg["coefficients"])
    keep = (rows["Mod"].astype(str).str.strip() == str(cfg["phoenix_model"])) & (
        rows["Type"].astype(str).str.strip() == str(cfg["phoenix_type"])
    )
    out = pd.DataFrame(
        {
            "teff": rows.loc[keep, "Teff"].astype(float),
            "logg": rows.loc[keep, "logg"].astype(float),
            "u1": rows.loc[keep, f"a{method}"].astype(float),
            "u2": rows.loc[keep, f"b{method}"].astype(float),
        }
    )
    if out.duplicated(["teff", "logg"]).any():
        model = f"{cfg['phoenix_model']} {cfg['phoenix_type']}"
        msg = f"{PHOENIX_TABLE}: duplicate grid points for {model}"
        raise ValueError(msg)
    return out.reset_index(drop=True)


def _cached(name: str, table: str, columns: str) -> str:
    """Return a table's ASU reply, downloading it once (with its provenance)."""
    path = data_dir() / "catalogs" / name
    if not path.is_file():
        params = {"-source": table, "-out.max": "unlimited", "-out": columns}
        url = endpoint("vizier", "asu_tsv")
        body = get(url, params=params, timeout_s=300.0, backoff=network_backoff())
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(path.name + ".partial")
        partial.write_bytes(body)
        partial.replace(path)
        record = {
            "source_url": url,
            "params": params,
            "table": table,
            "sha256": hashlib.sha256(body).hexdigest(),
            "retrieved_utc": datetime.now(UTC).isoformat(timespec="seconds"),
            "size_bytes": len(body),
        }
        path.with_name(path.name + ".provenance.json").write_text(
            json.dumps(record, indent=2), encoding="utf-8"
        )
    return path.read_text(encoding="utf-8")


def cache_path() -> Path:
    """Return where the downloaded ATLAS table is kept."""
    return data_dir() / "catalogs" / "claret2017_table25.tsv"


def load(cfg: Mapping[str, Any]) -> pd.DataFrame:
    """Return the ATLAS grid table, downloading table25 once if it is not cached."""
    rows = parse_tsv(_cached(cache_path().name, TABLE, "logg,Teff,Z,xi,aLSM,bLSM,aPCM,bPCM,Mod"))
    missing = [c for c in COLUMNS if c not in rows.columns]
    if missing:
        msg = f"{TABLE}: reply lacks columns {missing}"
        raise ValueError(msg)
    return grid_table(rows, cfg)


def load_phoenix(cfg: Mapping[str, Any]) -> pd.DataFrame:
    """Return the PHOENIX grid table, downloading tableab once if it is not cached."""
    rows = parse_tsv(
        _cached(
            "claret2017_tableab.tsv",
            PHOENIX_TABLE,
            "logg,Teff,Z,L/HP,aLSM,bLSM,aPCM,bPCM,Type,Mod",
        )
    )
    missing = [c for c in ("logg", "Teff", "aLSM", "bLSM", "Type", "Mod") if c not in rows.columns]
    if missing:
        msg = f"{PHOENIX_TABLE}: reply lacks columns {missing}"
        raise ValueError(msg)
    return phoenix_grid(rows, cfg)
