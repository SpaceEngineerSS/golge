"""Shared paths, sources and figure style of the survey paper's scripts.

Every file the paper reads is named here as a Source: a root label and a path
under it, so that each number and figure can say where it came from.

- ``data``: the local data directory (``golge.paths.data_dir``): campaigns 1
  to 3, the injection campaign, the triage recovery and the gate.
- ``tike``: the archive brought back from TIKE (``scripts/tike_pack_paper.sh``),
  unpacked at ``GOLGE_PAPER_TIKE``, by default ``golge-paper-data`` beside the
  repository: campaigns 4 to 20, their previews, the vetting and follow-up.
- ``repo``: this repository.

A campaign's report of one kind (triage, second look, eclipsing binaries) is
read from the newest tagged preview directory (``campaign-N@<commit>``) that
holds it, else from the untagged one; newest is latest in the history.
"""

import functools
import json
import os
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from matplotlib.figure import Figure

from golge.paths import data_dir

REPO = Path(__file__).resolve().parents[2]
PAPER = REPO / "paper"
FIGURES = PAPER / "figures"
LOCAL_CAMPAIGNS = (1, 2, 3)
TIKE_CAMPAIGNS = tuple(range(4, 21))
VETTING_RUN = "vetting@ef08fcd"
FOLLOWUP_RUN = "followup@28e6156"
CANDIDATE_TIC = 28245562
VETTED_TICS = (171516986, 176968859, 28245562)
# The vetting of every other survivor star, run after the review (same rules, code 7bcf3e1):
# its outputs lie beside each campaign's own previews (the workstation's data for
# campaigns 1 to 3, the TIKE archive for the others).
SURVEY_VETTING_RUN = "vetting@7bcf3e1"


def tike_root() -> Path:
    """Return where the TIKE archive is unpacked."""
    value = os.environ.get("GOLGE_PAPER_TIKE", "").strip()
    return Path(value) if value else REPO.parent / "golge-paper-data"


def _repo() -> Path:
    return REPO


ROOTS: dict[str, Callable[[], Path]] = {"data": data_dir, "tike": tike_root, "repo": _repo}


@dataclass(frozen=True)
class Source:
    """A file the paper reads, as a root label and a path under that root."""

    root: str
    rel: str

    @property
    def path(self) -> Path:
        """Return the file's location on this machine."""
        return Path(ROOTS[self.root]()) / self.rel

    def __str__(self) -> str:
        """Return the label written into the numbers table."""
        return f"{self.root}:{self.rel}"

    def exists(self) -> bool:
        """Return whether the file is there."""
        return self.path.exists()


def _root_of(campaign: int) -> str:
    return "data" if campaign in LOCAL_CAMPAIGNS else "tike"


def campaign_file(campaign: int, name: str) -> Source:
    """Return a file of a campaign's own directory (selection, search status, logs)."""
    return Source(_root_of(campaign), f"campaigns/campaign-{campaign}/{name}")


@functools.cache
def _commit_order(commit: str) -> int:
    """Return the number of commits up to ``commit``: larger is newer on this history."""
    out = subprocess.run(  # noqa: S603 - fixed git arguments
        ["git", "rev-list", "--count", commit],  # noqa: S607 - git from PATH
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    )
    return int(out.stdout.strip())


def preview_file(campaign: int, rel: str) -> Source | None:
    """Return ``rel`` from the newest preview directory of ``campaign`` that holds it."""
    root = _root_of(campaign)
    base = Path(ROOTS[root]()) / "previews"
    tagged = [
        (_commit_order(d.name.split("@", 1)[1]), d.name)
        for d in base.glob(f"campaign-{campaign}@*")
        if (d / rel).exists()
    ]
    if tagged:
        return Source(root, f"previews/{max(tagged)[1]}/{rel}")
    plain = Source(root, f"previews/campaign-{campaign}/{rel}")
    return plain if plain.exists() else None


def vetting_file(tic: int, name: str) -> Source:
    """Return a file of the vetting run of one star."""
    return Source("tike", f"previews/{VETTING_RUN}/{tic}/{name}")


def survey_vetting_file(campaign: int, tic: int, name: str) -> Source:
    """Return a file of the vetting of one survivor star run after the review."""
    return Source(_root_of(campaign), f"previews/{SURVEY_VETTING_RUN}/{tic}/{name}")


def _with_t6_rerun(vetting: Source, rerun: Source) -> dict[str, Any]:
    """Return a vetting.json with the T6 re-run beside it applied when there is one."""
    v: dict[str, Any] = json.loads(vetting.path.read_text(encoding="utf-8"))
    if rerun.exists():
        new = json.loads(rerun.path.read_text(encoding="utf-8"))["new"]
        v["results"] = {**v["results"], "T6": new["T6"]}
        v["verdict"] = new["verdict"]
        v["deciding_tests"] = new["deciding"]
        v["catalogues"] = {
            "entries": new["entries"],
            "not_reached": new["not_reached"],
            "provenance": new["provenance"],
        }
    return v


def survey_vetting(campaign: int, tic: int) -> dict[str, Any]:
    """Return a survivor star's vetting.json, with its T6 re-run applied when there is one.

    The vetting run after the review read a data copy without the
    known-object tables, and SIMBAD timed out for most stars; T6 was run
    again with the tables in place (scripts/p3_vetting_t6.py), which writes
    ``t6_rerun.json`` beside ``vetting.json``. The tests T1 to T5 are those
    of vetting.json; T6, its catalogue entries and the verdict are the re-run's.
    """
    return _with_t6_rerun(
        survey_vetting_file(campaign, tic, "vetting.json"),
        survey_vetting_file(campaign, tic, "t6_rerun.json"),
    )


def first_vetting(tic: int) -> dict[str, Any]:
    """Return the vetting.json of a star vetted first, with its T6 re-run applied when there is one.

    SIMBAD did not answer in that run; T6 was run again for these stars after
    the second review, in the same way as for the others (survey_vetting).
    """
    return _with_t6_rerun(vetting_file(tic, "vetting.json"), vetting_file(tic, "t6_rerun.json"))


def followup_file(name: str) -> Source:
    """Return a file of the follow-up run of the candidate."""
    return Source("tike", f"previews/{FOLLOWUP_RUN}/{CANDIDATE_TIC}/{name}")


# Okabe and Ito (2008) colours, which stay apart for the common colour-vision
# deficiencies; each series also gets its own marker or line style so that
# the figures read in black and white.
COLOURS = {
    "black": "#000000",
    "orange": "#E69F00",
    "sky": "#56B4E9",
    "green": "#009E73",
    "yellow": "#F0E442",
    "blue": "#0072B2",
    "vermilion": "#D55E00",
    "purple": "#CC79A7",
}
CYCLE = ["blue", "vermilion", "green", "orange", "purple", "sky", "black"]
MARKERS = ["o", "s", "^", "D", "v", "P", "X"]
LINES = ["-", "--", "-.", ":", (0, (5, 1, 1, 1)), (0, (1, 1)), (0, (3, 1, 1, 1, 1, 1))]
COLUMN_IN = 3.4
PAGE_IN = 7.1


def setup() -> ModuleType:
    """Set the shared matplotlib style and return ``matplotlib.pyplot``."""
    import matplotlib as mpl  # noqa: PLC0415

    mpl.use("pdf")
    import matplotlib.pyplot as plt  # noqa: PLC0415
    from cycler import cycler  # noqa: PLC0415

    mpl.rcParams.update(
        {
            "font.family": "serif",
            "font.serif": ["DejaVu Serif"],
            "mathtext.fontset": "dejavuserif",
            "font.size": 8,
            "axes.labelsize": 8,
            "axes.titlesize": 8,
            "legend.fontsize": 7,
            "xtick.labelsize": 7,
            "ytick.labelsize": 7,
            "axes.linewidth": 0.6,
            "lines.linewidth": 1.0,
            "lines.markersize": 3,
            "xtick.direction": "in",
            "ytick.direction": "in",
            "xtick.top": True,
            "ytick.right": True,
            "legend.frameon": False,
            "axes.prop_cycle": cycler(color=[COLOURS[c] for c in CYCLE]) + cycler(linestyle=LINES),
            "pdf.fonttype": 42,
            "savefig.bbox": "tight",
            "savefig.pad_inches": 0.02,
        }
    )
    return plt


def save(fig: "Figure", name: str) -> Path:
    """Write ``fig`` as a vector PDF under paper/figures, without a creation date."""
    FIGURES.mkdir(parents=True, exist_ok=True)
    out = FIGURES / f"{name}.pdf"
    fig.savefig(out, metadata={"CreationDate": None, "Producer": None, "Creator": None})
    return out
