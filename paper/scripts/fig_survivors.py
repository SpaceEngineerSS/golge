"""Draw the triage survivors of campaigns 17 to 20 and their readings: figures/survivors.pdf.

The survivors are ``survivors_shown`` of each campaign's newest
``triage/triage.json``: duration against depth. The three stars read as
transit-like were vetted; each carries the verdict of its ``vetting.json``
(vetting run ``paperlib.VETTING_RUN``). The others were read by the operator
as background excursions or scattered light, stellar variability, or not seen
in the second product, as one group (docs/reports/p3-vetting.md, Part C).
Right: the signal-to-noise ratio against the companion radius the triage
derives from the depth and the TIC stellar radius.
"""

import json

import paperlib

CAMPAIGNS = (17, 18, 19, 20)
GROUP = "not vetted: background or scattered\nlight, variability, or no second product"


def main() -> None:
    """Draw and save the figure."""
    plt = paperlib.setup()
    col = paperlib.COLOURS
    verdicts = {
        tic: str(json.loads(paperlib.vetting_file(tic, "vetting.json").path.read_text())["verdict"])
        for tic in paperlib.VETTED_TICS
    }
    rows: list[tuple[int, str, float, float, float, float]] = []
    for n in CAMPAIGNS:
        source = paperlib.preview_file(n, "triage/triage.json")
        if source is None:
            continue
        shown = json.loads(source.path.read_text(encoding="utf-8"))["survivors_shown"]
        rows.extend(
            (
                int(s["tic_id"]),
                str(s["kind"]),
                s["duration_days"] * 24,
                s["depth"] * 1e3,
                s["companion_radius_rjup"],
                s["snr"],
            )
            for s in shown
        )
    fig, (ax, bx) = plt.subplots(1, 2, figsize=(paperlib.PAGE_IN, 2.3))
    styles: dict[str, tuple[str, str, str]] = {}
    for i, tic in enumerate(paperlib.VETTED_TICS):
        colour = col[paperlib.CYCLE[i]]
        styles[f"TIC {tic}: {verdicts[tic]}"] = (colour, paperlib.MARKERS[i + 1], colour)
    styles[GROUP] = (col["black"], "o", "none")
    labelled: set[str] = set()
    for tic, kind, hours, ppt, rjup, snr in sorted(rows, key=lambda r: r[0] in verdicts):
        key = f"TIC {tic}: {verdicts[tic]}" if tic in verdicts else GROUP
        colour, marker, face = styles[key]
        for axis, xy in ((ax, (hours, ppt)), (bx, (rjup, snr))):
            axis.plot(
                *xy,
                marker=marker,
                markersize=6 if kind == "duo" else 4,
                markerfacecolor=face,
                markeredgecolor=colour,
                linestyle="none",
                label=None if key in labelled or axis is bx else key,
            )
        labelled.add(key)
    ax.set_xscale("log")
    ax.set_xlabel("duration (h)")
    ax.set_ylabel("depth (ppt)")
    ax.set_ylim(0, None)
    bx.set_xlabel("companion radius ($R_\\mathrm{J}$)")
    bx.set_ylabel("signal-to-noise ratio")
    handles, labels = ax.get_legend_handles_labels()
    order = sorted(range(len(labels)), key=lambda i: list(styles).index(labels[i]))
    fig.legend(
        [handles[i] for i in order],
        [labels[i] for i in order],
        loc="lower center",
        bbox_to_anchor=(0.5, -0.2),
        ncol=2,
        fontsize=6,
    )
    fig.tight_layout()
    paperlib.save(fig, "survivors")


if __name__ == "__main__":
    main()
