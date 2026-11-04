"""ADR 0004 false-alarm criterion: the cotrended QLP FAR against the Phase 2 baseline.

Usage: python scripts/p3_far_accept.py <phase 2 tables directory>

Rule (configs/cotrend.toml [acceptance], fixed before any result was read):
the adopted QLP single-event rate (larger of the null families) at
``far_compare_snr`` after cotrending must lie below the lower star-bootstrap
bound of the adopted Phase 2 rate at the same SNR. Rates at
``far_report_snr`` are reported for every product, not gated.

Writes ``far_acceptance.json`` in the pilot campaign and exits 3 when the
criterion is not met.
"""

import json
import sys
from pathlib import Path
from typing import Any

import pandas as pd

from golge.campaign.store import campaign_dir
from golge.config import load_config

ROOT = campaign_dir(load_config("selection")["sample"]["name"])
NOT_MET = 3
GRID_TOLERANCE = 1e-6


def adopted(curve: pd.DataFrame, product: str, snr: float) -> dict[str, Any]:
    """Return the family with the larger rate at ``snr`` and its rate and intervals."""
    rows = curve[
        (curve["product"] == product) & ((curve["threshold"] - snr).abs() < GRID_TOLERANCE)
    ]
    row = rows.loc[rows["rate"].idxmax()]
    return {
        "family": str(row["family"]),
        **{k: float(row[k]) for k in ("rate", "poisson_lo", "poisson_hi", "boot_lo", "boot_hi")},
    }


def main() -> None:
    """Compare, print and write the verdict."""
    baseline = pd.read_parquet(Path(sys.argv[1]) / "far_single.parquet")
    current = pd.read_parquet(ROOT / "far_single.parquet")
    accept = load_config("cotrend")["acceptance"]
    snr = float(accept["far_compare_snr"])
    table: list[dict[str, Any]] = [
        {
            "product": product,
            "snr": value,
            "phase2": adopted(baseline, product, value),
            "phase3": adopted(current, product, value),
        }
        for product in ("TESS-SPOC", "QLP", "TGLC")
        for value in [float(v) for v in accept["far_report_snr"]]
    ]
    p2, p3 = adopted(baseline, "QLP", snr), adopted(current, "QLP", snr)
    met = float(p3["rate"]) < float(p2["boot_lo"])
    verdict = {
        "rule": f"QLP adopted rate at SNR {snr} below the Phase 2 star-bootstrap lower bound",
        "phase2": p2,
        "phase3": p3,
        "met": met,
        "table": table,
    }
    (ROOT / "far_acceptance.json").write_text(json.dumps(verdict, indent=2), encoding="utf-8")
    for row in table:
        a, b = row["phase2"], row["phase3"]
        print(
            f"{row['product']:9s} SNR {row['snr']:4.1f}: P2 {a['rate']:.4f} "
            f"[{a['boot_lo']:.4f}, {a['boot_hi']:.4f}]  P3 {b['rate']:.4f} "
            f"[{b['boot_lo']:.4f}, {b['boot_hi']:.4f}]"
        )
    print(f"ADR 0004 FAR criterion {'met' if met else 'NOT met'}: {verdict['rule']}")
    if not met:
        sys.exit(NOT_MET)


if __name__ == "__main__":
    main()
