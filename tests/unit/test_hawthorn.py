import io
import tarfile

import pandas as pd
import pytest

from golge.catalog.hawthorn import (
    TABLE_FILES,
    Measurement,
    candidate_table,
    parse_events,
    parse_hosts,
    parse_measurement,
    read_source_tables,
)
from golge.catalog.known import crosscheck_hawthorn

# Rows written in the paper's LaTeX format for these tests; not data from the paper.
HOSTS = r"""
\begin{longtable}{cccccccccc}
1  & \href{https://exofop.ipac.caltech.edu/tess/target.php?id=111}{111} & --       & 10.5 & -20.25 & 11.63 & 1.5 & 6218 & $ 451.71^{+20.73}_{-15.90} $ & 2  \\
2  & \href{https://exofop.ipac.caltech.edu/tess/target.php?id=222}{222} & CTOI     & 11.0 & -21.0  & 12.22 & 1.4 & 6313 & -- & 3  \\
3  & \href{https://exofop.ipac.caltech.edu/tess/target.php?id=333}{333} & TOI-2490 & 12.0 & -22.0  & 11.28 & 1.2 & 5459 & $ 264.92^{+1.04}_{-0.96} $ & 3 \\
\end{longtable}
"""
EVENTS = r"""
1 & \href{x}{111} & 1528.39739 [08] & 2261.11990 [35] & 3.367 [08], 3.415   [35] & 3.78  \\
2 & \href{x}{222} & 1455.59404 [05] & 2193.21295 [32] & 7.023 [05], 6.755   [32] & 9.25  \\
3 & \href{x}{333} & 1679.34576 [13] & 2054.97133 [27] & 11.214 [13], 9.274   [27]  & 8.03
"""
PROPERTIES = r"""
1  & \href{x}{111} & $ 9.6 \pm 1.0 $ & 19.80333, 732.72251 & 24 & $ 20.0^{+19.0}_{-1.0} $ & $ 0.78^{+0.12}_{-0.37} $ & 0 & 13.84 & 14.82 \\
2  & \href{x}{222} & $ 17.0 \pm 1.2 $ & 21.63067, 367.72287 & 18 & $ 24.5^{+8.9}_{-2.9} $ & $ 0.37 \pm 0.2 $ & 0 & -- & 41.8 \\
3  & \href{x}{333} & $ 18.9 \pm 1.4 $ & 22.42991, 717.75635 & 33 & $ 25.6^{+7.0}_{-3.2} $ & $ 0.62^{+0.12}_{-0.3} $ & 0 & -- & 46.12
"""


def test_measurement_formats() -> None:
    assert parse_measurement("$ 9.6 \\pm 1.0 $") == Measurement(9.6, 1.0, 1.0)
    assert parse_measurement("$ 20.0^{+19.0}_{-1.0} $") == Measurement(20.0, 19.0, 1.0)
    assert parse_measurement("12.5") == Measurement(12.5, None, None)
    assert parse_measurement("--") is None
    with pytest.raises(ValueError, match="unrecognised"):
        parse_measurement("about 3")


def test_hosts_and_events_parse() -> None:
    hosts = parse_hosts(HOSTS)
    assert hosts["tic_id"].tolist() == [111, 222, 333]
    assert hosts["paper_toi_ctoi"].tolist() == [None, "CTOI", "TOI-2490"]
    assert hosts.loc[0, "distance_pc_err_minus"] == pytest.approx(15.90)
    events = parse_events(EVENTS)
    assert events.loc[0, "sector2"] == 35
    assert events.loc[2, "depth2_ppt"] == pytest.approx(9.274)


def _archive() -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for key, text in (("hosts", HOSTS), ("events", EVENTS), ("properties", PROPERTIES)):
            payload = text.encode("utf-8")
            info = tarfile.TarInfo(TABLE_FILES[key])
            info.size = len(payload)
            tar.addfile(info, io.BytesIO(payload))
    return buffer.getvalue()


def test_candidate_table_from_archive() -> None:
    table = candidate_table(read_source_tables(_archive()))
    assert len(table) == 3
    assert table.loc[1, "period_marg_days"] == pytest.approx(24.5)
    assert table.loc[1, "impact_parameter_err_plus"] == pytest.approx(0.2)


def test_crosscheck_statuses() -> None:
    hawthorn = pd.DataFrame(
        {
            "hawthorn_id": [1, 2, 3, 4],
            "tic_id": [111, 222, 333, 444],
            "paper_toi_ctoi": [None, "CTOI", "TOI-2490", "TOI-9999"],
        }
    )
    toi = pd.DataFrame({"TIC ID": [333, 111], "TOI": [2490.01, 7000.01]})
    ctoi = pd.DataFrame({"TIC ID": [222], "CTOI": ["222.01"]})
    result = crosscheck_hawthorn(hawthorn, toi, ctoi).set_index("tic_id")
    assert result.loc[111, "status"] == "listed_since_paper"
    assert result.loc[222, "status"] == "match"
    assert result.loc[333, "status"] == "match"
    assert result.loc[444, "status"] == "mismatch"
