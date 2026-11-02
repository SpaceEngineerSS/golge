"""Choose the smoke-test targets by archive query and record how they were chosen.

Usage: ``uv run python scripts/record_targets.py``, after ``golge sync-known``
and ``golge select``. Writes ``tests/fixtures/targets.toml``: one confirmed
host, one TOI and one faint FFI-only star, each with the query that produced
it and the retrieval date of the table it came from.
"""

import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from golge.campaign.store import campaign_dir
from golge.catalog.known import known_dir, read_table
from golge.config import load_config

OUTPUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "targets.toml"
TESS_FACILITY = "Transiting Exoplanet Survey Satellite (TESS)"
# The long-period niche of ADR 0001.
MIN_PERIOD_DAYS = 20
# Index of the faintest Tmag bin in configs/selection.toml.
FAINTEST_BIN = 4


def _retrieved(name: str) -> str:
    sidecar = json.loads((known_dir() / f"{name}.provenance.json").read_text(encoding="utf-8"))
    return str(sidecar["retrieved_utc"])


def _tic(value: object) -> int:
    return int(str(value).replace("TIC", "").strip())


def main() -> None:
    """Run the three queries and write the TOML file."""
    hosts = read_table("nea_pscomppars")
    host_query = (
        f"disc_facility == '{TESS_FACILITY}' and 10 <= sy_tmag <= 13.5 and pl_orbper > 20; "
        "first by pl_name"
    )
    host = (
        hosts[
            (hosts["disc_facility"] == TESS_FACILITY)
            & hosts["sy_tmag"].between(10, 13.5)
            & (hosts["pl_orbper"] > MIN_PERIOD_DAYS)
        ]
        .sort_values("pl_name")
        .iloc[0]
    )

    tois = read_table("exofop_toi")
    toi_query = (
        "TFOPWG Disposition == 'PC' and 12 <= TESS Mag <= 13.5 and Period (days) > 20; first by TOI"
    )
    toi = (
        tois[
            (tois["TFOPWG Disposition"] == "PC")
            & tois["TESS Mag"].between(12, 13.5)
            & (tois["Period (days)"] > MIN_PERIOD_DAYS)
        ]
        .sort_values("TOI")
        .iloc[0]
    )

    name = load_config("selection")["sample"]["name"]
    selection = pd.read_parquet(campaign_dir(name) / "selection.parquet")
    faint_query = (
        f"campaign {name}: selected and tmag_bin == 4 (15.5 <= Tmag <= 16); first by tic_id"
    )
    faint = (
        selection[selection["selected"] & (selection["tmag_bin"] == FAINTEST_BIN)]
        .sort_values("tic_id")
        .iloc[0]
    )

    now = datetime.now(UTC).isoformat(timespec="seconds")
    entries = {
        "confirmed_host": {
            "tic_id": _tic(host["tic_id"]),
            "label": str(host["pl_name"]),
            "source_table": "nea_pscomppars",
            "source_retrieved_utc": _retrieved("nea_pscomppars"),
            "query": host_query,
        },
        "toi": {
            "tic_id": int(toi["TIC ID"]),
            "label": f"TOI-{toi['TOI']}",
            "source_table": "exofop_toi",
            "source_retrieved_utc": _retrieved("exofop_toi"),
            "query": toi_query,
        },
        "faint_ffi_only": {
            "tic_id": int(faint["tic_id"]),
            "label": f"Tmag {float(faint['tmag']):.2f}",
            "source_table": f"campaign {name} selection",
            "source_retrieved_utc": str(faint["queried_utc"]),
            "query": faint_query,
        },
    }
    lines = [
        "# Smoke-test targets chosen by archive query. Written by",
        "# scripts/record_targets.py; do not edit by hand.",
        f'chosen_utc = "{now}"',
        "",
    ]
    for key, entry in entries.items():
        lines.append(f"[{key}]")
        for field, value in entry.items():
            text = f'"{value}"' if isinstance(value, str) else str(value)
            lines.append(f"{field} = {text}")
        lines.append("")
    OUTPUT.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    for key, entry in entries.items():
        print(f"{key}: TIC {entry['tic_id']} ({entry['label']})")


if __name__ == "__main__":
    main()
