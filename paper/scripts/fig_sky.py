"""Draw the sky fields of the campaigns: figures/sky.pdf.

Each field is drawn from its ``field_sectors.json``: the first point is the
field centre, the others its ring. Campaigns 1, 2 and 4 to 20 were searched;
campaign 3 was drawn and fetched but never searched and is drawn open. The
ecliptic and the Galactic plane are drawn for orientation. Right ascension
increases to the left, 180 deg on the central meridian; the meridians are
30 deg apart and are not labelled, as their labels would cover field labels.
"""

import json

import numpy as np
from astropy import units as u
from astropy.coordinates import SkyCoord

import paperlib

NEVER_SEARCHED = (3,)


def _x(ra_deg: np.ndarray) -> np.ndarray:
    """Return Mollweide longitude in radians with right ascension increasing to the left."""
    return np.radians(180.0 - np.asarray(ra_deg) % 360.0)


def _plane(frame: str) -> tuple[np.ndarray, np.ndarray]:
    lon = np.linspace(0.0, 360.0, 721)
    lat = np.zeros_like(lon)
    if frame == "ecliptic":
        c = SkyCoord(lon=lon * u.deg, lat=lat * u.deg, frame="barycentrictrueecliptic")
    else:
        c = SkyCoord(l=lon * u.deg, b=lat * u.deg, frame="galactic")
    icrs = c.icrs
    ra = np.asarray(icrs.ra.deg)
    order = np.argsort(_x(ra))
    return _x(ra)[order], np.radians(np.asarray(icrs.dec.deg))[order]


RA_LABEL_DEC = -50.0


def main() -> None:
    """Draw and save the figure."""
    plt = paperlib.setup()
    col = paperlib.COLOURS
    fig = plt.figure(figsize=(paperlib.PAGE_IN, 3.6))
    ax = fig.add_subplot(projection="mollweide")
    ax.grid(visible=True, linewidth=0.3, color="0.75")
    for frame, style, name in (("ecliptic", "--", "ecliptic"), ("galactic", ":", "Galactic plane")):
        x, y = _plane(frame)
        jump = np.where(np.abs(np.diff(x)) > 1.0)[0] + 1
        for i, (xs, ys) in enumerate(zip(np.split(x, jump), np.split(y, jump), strict=True)):
            ax.plot(xs, ys, style, color="0.45", linewidth=0.8, label=name if i == 0 else None)
    campaigns = (*paperlib.LOCAL_CAMPAIGNS, *paperlib.TIKE_CAMPAIGNS)
    for n in campaigns:
        field = json.loads(paperlib.campaign_file(n, "field_sectors.json").path.read_text())
        points = np.asarray(field["points"], dtype=float)
        ring = np.vstack([points[1:], points[1:2]])
        searched = n not in NEVER_SEARCHED
        colour = col["blue"] if searched else col["vermilion"]
        ax.fill(
            _x(ring[:, 0]),
            np.radians(ring[:, 1]),
            facecolor=colour if searched else "none",
            edgecolor=colour,
            hatch=None if searched else "////",
            linewidth=0.8,
        )
        cx, cy = _x(points[0, 0]), np.radians(points[0, 1])
        ax.annotate(
            str(n),
            (cx, cy),
            xytext=(4, 4),
            textcoords="offset points",
            fontsize=7,
            fontweight="bold",
            color=col["black"],
        )
    ax.plot([], [], "s", color=col["blue"], label="searched field")
    ax.plot([], [], "s", mfc="none", color=col["vermilion"], label="drawn, never searched")
    # The meridians stay every 30 deg. Their labels go on a parallel well south
    # of every field, not on the equator, where they would fall on field labels.
    ax.set_xticks(np.radians(np.arange(-150, 181, 30)))
    ax.set_xticklabels([])
    for ra in range(30, 360, 30):
        ax.text(
            float(_x(np.asarray(float(ra)))),
            np.radians(RA_LABEL_DEC),
            f"{ra}°",
            ha="center",
            va="center",
            fontsize=6,
            color="0.35",
            bbox={"facecolor": "white", "edgecolor": "none", "pad": 0.3},
        )
    ax.set_xlabel("right ascension")
    ax.set_ylabel("declination")
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, -0.16), ncol=4)
    paperlib.save(fig, "sky")


if __name__ == "__main__":
    main()
