"""Proofs for the AWS-first download and the header CCD lookup (2026-11-04).

Usage: python scripts/p3_aws_check.py [n_files] [seed]

1. AWS = MAST: ``n_files`` (default 60) random QLP observations of the stage 1
   cotrending candidates, half before Sector 56 and half from 56 on, each
   downloaded from the AWS Open Data copy (key from the bucket listing) and
   from MAST, held in memory only, and compared by sha256.
2. Header CCD = TESScut CCD: the CAMERA and CCD of each of those files'
   headers against the stage 1 TESScut table (``ccd_lookup.parquet``). The
   draw is over all looked-up candidates, so it tests stars the TESScut
   lookup put off the chosen CCD too. And the same for every cached stage 1
   sample file (local, no network).

Writes ``<data>/campaigns/cotrend/diagnostic/aws_check.json``; exits 1 on any
mismatch.
"""

import hashlib
import io
import json
import sys
import time
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pandas as pd
from astropy.io import fits
from astroquery.mast import Observations

from golge.campaign.store import campaign_dir
from golge.config import load_config
from golge.data import mast
from golge.data.cache import aws_object
from golge.endpoints import endpoint
from golge.net import RetryPolicy, get

ROOT = campaign_dir("cotrend")
SPLIT_SECTOR = 56  # QLP files change size and photometry era here (ADR 0003)


def _header(body_or_path: bytes | str) -> tuple[int, int, int, int]:
    source = io.BytesIO(body_or_path) if isinstance(body_or_path, bytes) else body_or_path
    h = fits.getheader(source, 0)
    return int(h["TICID"]), int(h["SECTOR"]), int(h["CAMERA"]), int(h["CCD"])


def local_headers(lookup: pd.DataFrame) -> dict[str, Any]:
    """Compare every cached stage 1 sample file's header with TESScut."""
    kept = pd.read_parquet(ROOT / "sample.parquet")
    disagree = []
    for r in kept.itertuples(index=False):
        got = _header(str(r.path))
        if got != (int(str(r.tic_id)), int(str(r.sector)), int(str(r.camera)), int(str(r.ccd))):
            disagree.append([int(str(r.tic_id)), int(str(r.sector)), *got])
    _ = lookup
    return {"files": len(kept), "disagree": disagree}


def main() -> None:
    """Run both proofs and write the report."""
    n_files = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 20261104  # noqa: PLR2004
    http = load_config("runtime")["http"]
    pause = float(load_config("runtime")["campaign"]["mast_min_interval_s"])
    retry = RetryPolicy.from_config(http)
    lookup = pd.read_parquet(ROOT / "ccd_lookup.parquet")
    candidates = pd.concat(
        [pd.read_parquet(p) for p in sorted(ROOT.glob("candidates_*.parquet"))], ignore_index=True
    ).merge(lookup, on=["tic_id", "sector"], how="inner")
    rng = np.random.default_rng(seed)
    picks = []
    for early in (True, False):
        pool = candidates[(candidates["sector"] < SPLIT_SECTOR) == early]
        picks.append(pool.iloc[rng.permutation(len(pool))[: n_files // 2]])
    chosen = pd.concat(picks, ignore_index=True)
    products = mast.light_curve_products(
        Observations.query_criteria(obsid=list(chosen["obsid"].astype(str)))
    )
    by_obsid = {str(r["obsID"]): (str(r["dataURI"]), str(r["productFilename"])) for r in products}
    rows: list[dict[str, Any]] = []
    for r in chosen.itertuples(index=False):
        uri, name = by_obsid[str(r.obsid)]
        found = aws_object(uri, name)
        aws = get(found[0], timeout_s=float(http["timeout_s"]), retry=retry) if found else b""
        began = time.monotonic()
        direct = get(
            endpoint("mast", "download"),
            params={"uri": uri},
            timeout_s=float(http["timeout_s"]),
            retry=retry,
        )
        time.sleep(max(0.0, pause - (time.monotonic() - began)))
        head = _header(direct)
        rows.append(
            {
                "file": name,
                "sector": int(str(r.sector)),
                "aws_url": found[0] if found else None,
                "sha256_aws": hashlib.sha256(aws).hexdigest() if found else None,
                "sha256_mast": hashlib.sha256(direct).hexdigest(),
                "identical": bool(found) and aws == direct,
                "header": list(head),
                "tesscut": [
                    int(str(r.tic_id)),
                    int(str(r.sector)),
                    int(str(r.camera)),
                    int(str(r.ccd)),
                ],
                "ccd_agree": head
                == (int(str(r.tic_id)), int(str(r.sector)), int(str(r.camera)), int(str(r.ccd))),
            }
        )
        print(f"{name}: identical {rows[-1]['identical']}, ccd agree {rows[-1]['ccd_agree']}")
    local = local_headers(lookup)
    report: dict[str, Any] = {
        "checked_utc": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "seed": seed,
        "aws_vs_mast": {
            "files": len(rows),
            "identical": sum(r["identical"] for r in rows),
            "sectors": sorted({r["sector"] for r in rows}),
        },
        "header_vs_tesscut_drawn": {
            "files": len(rows),
            "agree": sum(r["ccd_agree"] for r in rows),
        },
        "header_vs_tesscut_stage1_sample": {
            "files": local["files"],
            "disagree": len(local["disagree"]),
            "cases": local["disagree"],
        },
        "rows": rows,
    }
    out = ROOT / "diagnostic" / "aws_check.json"
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    ok = (
        report["aws_vs_mast"]["identical"] == len(rows)
        and report["header_vs_tesscut_drawn"]["agree"] == len(rows)
        and not local["disagree"]
    )
    print(json.dumps({k: v for k, v in report.items() if k != "rows"}, indent=2))
    print("ALL PROOFS PASSED" if ok else "PROOF FAILED")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
