"""Copy the ADR 0005 field list into the ADR, before any light curve is downloaded.

Usage: python scripts/p3_confirm_record_fields.py

Reads ``<data>/campaigns/cotrend/<[confirm] directory>/fields.json`` (written
by ``scripts/p3_confirm_fields.py``) and writes its fields and CCD-sectors
under "## Fields and CCD-sectors" in
``docs/decisions/0005-cotrending-confirmatory-test.md``, with the file's
sha256. Run again with the same file, it changes nothing. The commit is made
by the caller (``scripts/p3_confirm_chain.sh``).
"""

import hashlib
import json
from pathlib import Path

from golge.campaign.store import campaign_dir
from golge.config import load_config
from golge.cotrend.confirm import fields_markdown

ADR = Path(__file__).resolve().parents[1] / "docs/decisions/0005-cotrending-confirmatory-test.md"
HEADING = "## Fields and CCD-sectors"


def main() -> None:
    """Write the field list into the ADR."""
    path = campaign_dir("cotrend") / str(load_config("cotrend")["confirm"]["directory"])
    source = path / "fields.json"
    raw = source.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    text = ADR.read_text(encoding="utf-8")
    head, _, _ = text.partition(HEADING)
    body = fields_markdown(json.loads(raw), digest)
    ADR.write_text(f"{head}{HEADING}\n\n{body}", encoding="utf-8", newline="\n")
    print(body)


if __name__ == "__main__":
    main()
