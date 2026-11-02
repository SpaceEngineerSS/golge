"""Download the real-data test fixtures and record their provenance.

Usage: ``uv run python scripts/record_fixtures.py``. Needs network access.
Writes into ``tests/fixtures/`` and rewrites ``tests/fixtures/MANIFEST.toml``.
"""

import hashlib
import shutil
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from astropy.io import fits
from astroquery.mast import Observations

FIXTURE_DIR = Path(__file__).resolve().parents[1] / "tests" / "fixtures"

# One TESS-SPOC FFI light curve from Sector 1 (30-min cadence), chosen because
# the file is small; any TESS-SPOC file would serve the lightkurve read check.
TESS_SPOC_TARGET = "261136679"
TESS_SPOC_SECTOR = 1


def _record_tess_spoc() -> dict[str, object]:
    observations = Observations.query_criteria(
        provenance_name="TESS-SPOC",
        target_name=TESS_SPOC_TARGET,
        sequence_number=TESS_SPOC_SECTOR,
    )
    if len(observations) != 1:
        msg = f"expected one TESS-SPOC observation, found {len(observations)}"
        raise RuntimeError(msg)
    products = Observations.get_product_list(observations)
    light_curves = products[
        [str(name).endswith("_lc.fits") for name in products["productFilename"]]
    ]
    if len(light_curves) != 1:
        msg = f"expected one light-curve file, found {len(light_curves)}"
        raise RuntimeError(msg)
    product = light_curves[0]
    data_uri = str(product["dataURI"])
    with tempfile.TemporaryDirectory() as tmp:
        manifest = Observations.download_products(light_curves, download_dir=tmp, cache=False)
        downloaded = Path(str(manifest["Local Path"][0]))
        target = FIXTURE_DIR / downloaded.name
        shutil.copyfile(downloaded, target)
    payload = target.read_bytes()
    with fits.open(target) as hdul:
        header = hdul[0].header
        rows = len(hdul[1].data)
        tic = int(header["TICID"])
        sector = int(header["SECTOR"])
    return {
        "file": target.name,
        "product": "TESS-SPOC",
        "source_url": f"https://mast.stsci.edu/api/v0.1/Download/file?uri={data_uri}",
        "data_uri": data_uri,
        "retrieved_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "sha256": hashlib.sha256(payload).hexdigest(),
        "size_bytes": len(payload),
        "tic_id": tic,
        "sector": sector,
        "rows": rows,
    }


def _toml_value(value: object) -> str:
    if isinstance(value, str):
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return str(value)


def main() -> None:
    """Download every fixture and write the manifest."""
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    entries = {"tess_spoc_lc": _record_tess_spoc()}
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
