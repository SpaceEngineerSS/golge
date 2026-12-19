"""Draw promoted TCEs, TCEs for review and survivors per campaign: figures/campaigns.pdf.

From each campaign's newest ``triage/triage.json``: ``promoted``,
``for_review`` (promoted TCEs not on a star set aside for having many) and
``survivors`` (left after every rule). Campaign 3 was never searched and has
no triage. The axis is linear below one, so that zero survivors show.
"""

import json

import numpy as np

import paperlib

CAMPAIGNS = (1, 2, *paperlib.TIKE_CAMPAIGNS)
SERIES = (
    ("promoted", "promoted"),
    ("for_review", "for review"),
    ("survivors", "survivors"),
)


def main() -> None:
    """Draw and save the figure."""
    plt = paperlib.setup()
    col = paperlib.COLOURS
    values: dict[str, list[int]] = {key: [] for key, _ in SERIES}
    shown = []
    for n in CAMPAIGNS:
        source = paperlib.preview_file(n, "triage/triage.json")
        if source is None:
            continue
        triage = json.loads(source.path.read_text(encoding="utf-8"))
        shown.append(n)
        for key, _ in SERIES:
            values[key].append(int(triage[key]))
    fig, ax = plt.subplots(figsize=(paperlib.COLUMN_IN, 2.2))
    x = np.arange(len(shown))
    for i, (key, label) in enumerate(SERIES):
        ax.plot(
            x,
            values[key],
            marker=paperlib.MARKERS[i],
            linestyle=paperlib.LINES[i],
            color=col[paperlib.CYCLE[i]],
            label=label,
        )
    ax.set_yscale("symlog", linthresh=1.0, linscale=0.4)
    ax.set_ylim(-0.2, max(values["promoted"]) * 3)
    ax.set_xticks(x, [str(n) for n in shown], fontsize=6.5)
    ax.set_xlabel("campaign")
    ax.set_ylabel("TCEs")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, 1.17), ncol=3)
    paperlib.save(fig, "campaigns")


if __name__ == "__main__":
    main()
