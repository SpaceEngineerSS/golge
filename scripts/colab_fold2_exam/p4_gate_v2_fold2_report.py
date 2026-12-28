"""Run the unchanged ``gate-report --fold 2`` past one periodic fit without finite numbers.

The report first computes z for every fit, also for the periodic ones, which version 2 reports but
does not score (proposal, section 6). One periodic fit of fold 2 has an infinite mid-time and
period: the search gave its detection an infinite period error, and the fit's period prior is set
from it (fault b1). ``propagated_t0`` cannot round infinity, so the report stops before any
statistic. Here such a fit gets z = NaN ("no value") for the mid-time and the period. A fit of a
scored kind (single, duo) without finite numbers still stops the report. src and configs are
unchanged.
"""

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import p4_fold_hash  # noqa: E402
import p4_gate_v2_fold2 as base  # noqa: E402

from golge.validation import evaluate, gate_v2  # noqa: E402

plain = evaluate.z_rows


def z_rows(obj, fit):
    """Return ``z_rows``; NaN for the mid-time and period of a periodic fit that lost them."""
    lost = [k for k in ("t0_btjd", "period_days") if not math.isfinite(fit["values"].get(k, 0.0))]
    if not lost:
        return plain(obj, fit)
    if gate_v2.scored_fit(str(fit["kind"])):
        msg = f"a scored fit ({fit['kind']}) has no finite {lost}"
        raise ValueError(msg)
    print(f"unscored {fit['kind']} fit without finite {lost}: z = NaN", flush=True)
    finite = {**fit, "values": {**fit["values"], **dict.fromkeys(lost, 0.0)}}
    return {**plain(obj, finite), "t0_btjd": math.nan, "period_days": math.nan}


if __name__ == "__main__":
    p4_fold_hash.install()
    vars(evaluate)["z_rows"] = z_rows
    sys.argv = [sys.argv[0], "report"]
    base.main()
