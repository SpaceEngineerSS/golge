"""Draw every triage survivor with its vetting verdict: figures/survivors.pdf.

The survivors are ``survivors_shown`` of each campaign's newest
``triage/triage.json``: duration against depth (left), and the
signal-to-noise ratio against the companion radius the triage derives from
the depth and the TIC stellar radius (right). Each star carries the class of
its vetting verdict: the three stars vetted first from their ``vetting.json``
(run ``paperlib.VETTING_RUN``), the others from the run after the review with
T6 run again (``paperlib.survey_vetting``), and the stars that could not be
vetted from ``paper/vetting_not_run.csv``. TIC 28245562, followed up
(Section 7), is a class of its own.
"""

import csv
import json

import paperlib

CANDIDATE = "candidate under the rules"
FOLLOWED = "TCE, vetting inconclusive; followed up"
OPEN = "TCE, vetting inconclusive"
FAILED = "not a candidate"
NOT_RUN = "not vetted (flagged data)"
VERDICT_CLASS = {
    "candidate": CANDIDATE,
    "TCE, vetting inconclusive": OPEN,
    "not a candidate": FAILED,
}


def verdict_classes() -> dict[int, str]:
    """Return the verdict class of every survivor star."""
    with (paperlib.PAPER / "vetting_not_run.csv").open(encoding="utf-8", newline="") as fh:
        not_run = {int(r["tic_id"]) for r in csv.DictReader(fh)}
    out: dict[int, str] = {}
    for n in range(1, 21):
        source = paperlib.preview_file(n, "triage/triage.json")
        if source is None:
            continue
        for row in json.loads(source.path.read_text(encoding="utf-8"))["survivors_shown"]:
            tic = int(row["tic_id"])
            if tic in out:
                continue
            if tic in not_run:
                out[tic] = NOT_RUN
                continue
            if tic in paperlib.VETTED_TICS:
                verdict = json.loads(
                    paperlib.vetting_file(tic, "vetting.json").path.read_text(encoding="utf-8")
                )["verdict"]
            else:
                verdict = paperlib.survey_vetting(n, tic)["verdict"]
            out[tic] = VERDICT_CLASS[str(verdict)]
    out[paperlib.CANDIDATE_TIC] = FOLLOWED
    return out


def main() -> None:
    """Draw and save the figure."""
    plt = paperlib.setup()
    col = paperlib.COLOURS
    classes = verdict_classes()
    styles = {
        CANDIDATE: (col["vermilion"], "*", col["vermilion"], 9),
        FOLLOWED: (col["blue"], "D", col["blue"], 6),
        OPEN: (col["sky"], "o", "none", 5),
        FAILED: (col["black"], "x", col["black"], 5),
        NOT_RUN: ("0.5", "s", "none", 5),
    }
    rows = []
    for n in range(1, 21):
        source = paperlib.preview_file(n, "triage/triage.json")
        if source is None:
            continue
        rows.extend(json.loads(source.path.read_text(encoding="utf-8"))["survivors_shown"])
    fig, (ax, bx) = plt.subplots(1, 2, figsize=(paperlib.PAGE_IN, 2.3))
    labelled: set[str] = set()
    order = list(styles)
    for s in sorted(rows, key=lambda r: -order.index(classes[int(r["tic_id"])])):
        key = classes[int(s["tic_id"])]
        colour, marker, face, size = styles[key]
        duo = str(s["kind"]) == "duo"
        points = (
            (ax, (s["duration_days"] * 24, s["depth"] * 1e3)),
            (bx, (s["companion_radius_rjup"], s["snr"])),
        )
        for axis, xy in points:
            axis.plot(
                *xy,
                marker=marker,
                markersize=size * (1.4 if duo else 1.0),
                markerfacecolor=face,
                markeredgecolor=colour,
                linestyle="none",
                label=None if key in labelled or axis is bx else key,
            )
        labelled.add(key)
    ax.set_xscale("log")
    ax.set_xlabel("duration (h)")
    ax.set_ylabel("depth (ppt)")
    bx.set_xlabel("companion radius ($R_\\mathrm{J}$)")
    bx.set_ylabel("signal-to-noise ratio")
    handles, labels = ax.get_legend_handles_labels()
    ranked = sorted(range(len(labels)), key=lambda i: order.index(labels[i]))
    fig.legend(
        [handles[i] for i in ranked],
        [labels[i] for i in ranked],
        loc="lower center",
        bbox_to_anchor=(0.5, -0.16),
        ncol=3,
        fontsize=6,
    )
    fig.tight_layout()
    paperlib.save(fig, "survivors")


if __name__ == "__main__":
    main()
