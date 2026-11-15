"""Record the frozen gate folds' sha256 in configs/validation.toml (P3.1).

Usage: python scripts/p3_gate_record_folds.py

Reads ``<data>/campaigns/gate/folds.json`` (written by ``golge gate-freeze``)
and adds ``pool_sha256``, ``fold_sha256`` and ``frozen_utc`` to the
``[folds]`` table. Run again, it changes nothing. The commit is made by the
caller (scripts/p3_gate_chain.sh).
"""

import json
import re
from pathlib import Path

from golge.campaign.store import campaign_dir

CONFIG = Path(__file__).resolve().parents[1] / "configs" / "validation.toml"


def main() -> None:
    """Write the hashes into the configuration."""
    folds = json.loads((campaign_dir("gate") / "folds.json").read_text(encoding="utf-8"))
    text = CONFIG.read_text(encoding="utf-8")
    if re.search(r"^fold_sha256 = ", text, flags=re.MULTILINE):
        print("fold hashes already recorded")
        return
    hashes = [folds["folds"][str(i)]["sha256"] for i in range(len(folds["folds"]))]
    lines = (
        "# Frozen by golge gate-freeze (folds.json); the gate's records must match.\n"
        f'pool_sha256 = "{folds["pool_sha256"]}"\n'
        "fold_sha256 = [" + ", ".join(f'"{h}"' for h in hashes) + "]\n"
        f'frozen_utc = "{folds["frozen_utc"]}"\n'
    )
    head, sep, rest = text.partition("[folds]\n")
    if not sep:
        msg = "configs/validation.toml has no [folds] table"
        raise ValueError(msg)
    section, nxt, tail = rest.partition("\n[")
    CONFIG.write_text(
        head + sep + section.rstrip("\n") + "\n" + lines + ("\n[" + tail if nxt else ""),
        encoding="utf-8",
        newline="\n",
    )
    print(lines)


if __name__ == "__main__":
    main()
