"""Download the real-data test fixtures and record their provenance.

Usage: ``uv run python scripts/record_fixtures.py``. Needs network access.
Writes into ``tests/fixtures/`` and rewrites ``tests/fixtures/MANIFEST.toml``.
"""

import hashlib
from datetime import UTC, datetime
from pathlib import Path

from astropy.io import fits
from astroquery.mast import Observations

from golge.endpoints import endpoint
from golge.net import RetryPolicy, get

FIXTURE_DIR = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
HTTP_TIMEOUT_S = 120

# One small light curve per product, chosen for file size; any file of the
# product would serve the reader tests. (manifest key, provenance, TIC, sector)
TARGETS = (
    ("tess_spoc_lc", "TESS-SPOC", 261136679, 1),
    ("qlp_lc", "QLP", 261136679, 13),
    ("tglc_lc", "TGLC", 319258934, 4),
)


def _record(provenance: str, tic_id: int, sector: int) -> dict[str, object]:
    observations = Observations.query_criteria(
        provenance_name=provenance, target_name=str(tic_id), sequence_number=sector
    )
    if len(observations) != 1:
        msg = f"expected one {provenance} observation, found {len(observations)}"
        raise RuntimeError(msg)
    products = Observations.get_product_list(observations)
    names = [str(n) for n in products["productFilename"]]
    rows = [i for i, n in enumerate(names) if n.endswith(("_lc.fits", "_llc.fits"))]
    if len(rows) != 1:
        msg = f"expected one light-curve file, found {len(rows)}"
        raise RuntimeError(msg)
    product = products[rows[0]]
    data_uri = str(product["dataURI"])
    base = endpoint("mast", "download")
    retrieved = datetime.now(UTC)
    payload = get(
        base, params={"uri": data_uri}, timeout_s=HTTP_TIMEOUT_S, retry=RetryPolicy(3, 15)
    )
    target = FIXTURE_DIR / str(product["productFilename"])
    target.write_bytes(payload)
    with fits.open(target) as hdul:
        header = hdul[0].header
        n_rows = len(hdul[1].data)
        tic = int(header["TICID"])
        file_sector = int(header["SECTOR"])
    return {
        "file": target.name,
        "product": provenance,
        "source_url": f"{base}?uri={data_uri}",
        "data_uri": data_uri,
        "retrieved_utc": retrieved.isoformat(timespec="seconds"),
        "sha256": hashlib.sha256(payload).hexdigest(),
        "size_bytes": len(payload),
        "tic_id": tic,
        "sector": file_sector,
        "rows": n_rows,
    }


def _toml_value(value: object) -> str:
    if isinstance(value, str):
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return str(value)


def main() -> None:
    """Download every fixture and write the manifest."""
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    entries = {key: _record(provenance, tic, sector) for key, provenance, tic, sector in TARGETS}
    lines = [
        "# Real-data test fixtures. Written by scripts/record_fixtures.py; do not edit by hand.",
        "",
    ]
    for key, entry in entries.items():
        lines.append(f"[{key}]")
        lines.extend(f"{name} = {_toml_value(value)}" for name, value in entry.items())
        lines.append("")
    (FIXTURE_DIR / "MANIFEST.toml").write_text("\n".join(lines), encoding="utf-8", newline="\n")
    for key, entry in entries.items():
        print(f"{key}: {entry['file']} ({entry['size_bytes']} bytes, {entry['rows']} rows)")


if __name__ == "__main__":
    main()
