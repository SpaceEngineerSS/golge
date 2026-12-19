"""Draw the pipeline as a flowchart: figures/pipeline.pdf.

The stages are those of README.md's diagram. Solid arrows carry data from
stage to stage; dashed arrows are checks that act on a stage without feeding
it data. No data file is read.
"""

from typing import TYPE_CHECKING

import paperlib

if TYPE_CHECKING:
    from matplotlib.axes import Axes

W, H = 1.5, 0.62
BOXES = {
    "select": (0.9, 2.2, "Select\nFFI-only stars,\nmulti-year baseline"),
    "fetch": (2.6, 2.2, "Fetch\nQLP and TESS-SPOC\nlight curves"),
    "detrend": (4.3, 2.2, "Detrend\nSysRem cotrending,\nbiweight filter"),
    "search": (6.0, 2.2, "Search\nsingle events, duos,\nperiodic signals"),
    "promote": (7.7, 2.2, "Promote\nfalse-alarm rate\nfrom null runs"),
    "triage": (9.4, 2.2, "Triage\npre-registered\nrules, in order"),
    "injection": (9.4, 3.2, "Injections\nsynthetic transits,\nrecovery"),
    "second": (9.4, 1.1, "Second look\nand eclipsing-\nbinary report"),
    "vetting": (7.7, 1.1, "Vetting\nT1 to T6: pixels,\nneighbours, fit"),
    "followup": (6.0, 1.1, "Follow-up\nF1 to F6: TESS,\narchives, PRF"),
    "export": (4.3, 1.1, "Export\nrefused until\nthe gate passes"),
    "gate": (2.6, 1.1, "Validation gate\nliterature objects,\nsealed folds"),
}
FLOW = [
    ("select", "fetch"),
    ("fetch", "detrend"),
    ("detrend", "search"),
    ("search", "promote"),
    ("promote", "triage"),
    ("triage", "second"),
    ("triage", "vetting"),
    ("vetting", "followup"),
]
CHECKS = [("injection", "triage"), ("gate", "export"), ("followup", "export")]


def _box(ax: "Axes", key: str, face: str, *, dashed: bool) -> None:
    from matplotlib.patches import FancyBboxPatch  # noqa: PLC0415

    x, y, text = BOXES[key]
    ax.add_patch(
        FancyBboxPatch(
            (x - W / 2, y - H / 2),
            W,
            H,
            boxstyle="round,pad=0.02,rounding_size=0.06",
            facecolor=face,
            edgecolor="black",
            linewidth=0.7,
            linestyle="--" if dashed else "-",
        )
    )
    title, rest = text.split("\n", 1)
    ax.text(x, y + 0.17, title, ha="center", va="center", fontsize=6.5, fontweight="bold")
    ax.text(x, y - 0.09, rest, ha="center", va="center", fontsize=5.3, linespacing=1.05)


def _arrow(ax: "Axes", a: str, b: str, *, dashed: bool) -> None:
    (xa, ya, _), (xb, yb, _) = BOXES[a], BOXES[b]
    if ya == yb:
        sign = 1 if xb > xa else -1
        start, end = (xa + sign * W / 2, ya), (xb - sign * W / 2, yb)
    elif xa == xb:
        sign = 1 if yb > ya else -1
        start, end = (xa, ya + sign * H / 2), (xb, yb - sign * H / 2)
    else:
        start = (xa - W / 3, ya - H / 2)
        end = (xb + W / 3, yb + H / 2)
    ax.annotate(
        "",
        xy=end,
        xytext=start,
        arrowprops={
            "arrowstyle": "-|>",
            "color": "black",
            "linewidth": 0.8,
            "linestyle": "--" if dashed else "-",
            "shrinkA": 0,
            "shrinkB": 0,
        },
    )


def main() -> None:
    """Draw and save the figure."""
    plt = paperlib.setup()
    col = paperlib.COLOURS
    fig, ax = plt.subplots(figsize=(paperlib.PAGE_IN, 2.6))
    checks = {"injection", "gate", "export"}
    for key in BOXES:
        face = "white" if key in checks else col["sky"] + "55"
        _box(ax, key, face, dashed=key in checks)
    for a, b in FLOW:
        _arrow(ax, a, b, dashed=False)
    for a, b in CHECKS:
        _arrow(ax, a, b, dashed=True)
    ax.set_xlim(0.1, 10.2)
    ax.set_ylim(0.7, 3.6)
    ax.set_aspect("equal")
    ax.axis("off")
    paperlib.save(fig, "pipeline")


if __name__ == "__main__":
    main()
