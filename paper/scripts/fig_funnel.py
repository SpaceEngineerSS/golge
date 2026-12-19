"""Draw the triage funnel, summed over the searched campaigns: figures/funnel.pdf.

From each campaign's newest ``triage/triage.json``: the promoted TCEs, then
the known objects (``known_object``), removed first, then
``cumulative_in_order``, the TCEs left after each rule in the order the
triage applies them. A rule a campaign's triage did not run would remove nothing
there and is hatched; today every newest triage runs every rule.
"""

import json

import numpy as np

import paperlib

CAMPAIGNS = (1, 2, *paperlib.TIKE_CAMPAIGNS)


def funnel() -> tuple[list[str], list[int], list[int]]:
    """Return the steps, the TCEs left after each, and how many campaigns ran each rule."""
    promoted = 0
    removed: dict[str, int] = {"known object": 0}
    ran: dict[str, int] = {"known object": 0}
    order: list[str] = ["known object"]
    for n in CAMPAIGNS:
        source = paperlib.preview_file(n, "triage/triage.json")
        if source is None:
            continue
        triage = json.loads(source.path.read_text(encoding="utf-8"))
        promoted += int(triage["promoted"])
        removed["known object"] += int(triage["known_object"])
        ran["known object"] += 1
        for step in triage["cumulative_in_order"]:
            rule = str(step["rule"])
            if rule not in order:
                order.append(rule)
            removed[rule] = removed.get(rule, 0) + int(step["removed"])
            ran[rule] = ran.get(rule, 0) + 1
    left, now = [promoted], promoted
    for rule in order:
        now -= removed[rule]
        left.append(now)
    return ["promoted", *order], left, [len(CAMPAIGNS), *(ran[r] for r in order)]


def main() -> None:
    """Draw and save the figure."""
    plt = paperlib.setup()
    col = paperlib.COLOURS
    steps, left, ran = funnel()
    fig, ax = plt.subplots(figsize=(paperlib.COLUMN_IN, 2.9))
    y = np.arange(len(steps))[::-1]
    full = max(ran)
    for yi, n, r in zip(y, left, ran, strict=True):
        ax.barh(
            yi,
            max(n, 0.8),
            color=col["blue"] if r == full else "white",
            edgecolor=col["blue"],
            hatch=None if r == full else "////",
            height=0.7,
        )
        ax.text(max(n, 0.8) * 1.15, yi, f"{n:,}", va="center", fontsize=6.5)
    ax.set_yticks(y, [s if s == "promoted" else f"\N{EN DASH} {s}" for s in steps], fontsize=6.5)
    ax.set_xscale("log")
    ax.set_xlim(0.8, max(left) * 12)
    ax.set_xlabel("TCEs left after the step")
    ax.tick_params(axis="y", length=0)
    ax.bar(
        0, 0, color="white", edgecolor=col["blue"], hatch="////", label="not run in every campaign"
    )
    if min(ran) < full:
        ax.legend(loc="lower right", fontsize=6)
    paperlib.save(fig, "funnel")


if __name__ == "__main__":
    main()
