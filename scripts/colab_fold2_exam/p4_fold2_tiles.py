"""Fill the basis step's MAST tile cache faster: the same rows, asked for once per field.

``golge gate-bases`` reads, for every CCD-sector it draws, the QLP observations
in a 2 deg cone from 31 small portal cones (golge.cotrend.confirm.cone_rows,
tile_query), about 1.5 min each on 2026-12-28, and keeps every answer in
``<gate_bases>/tiles``. This script asks MAST's TAP service, which reads the
same table (dbo.obspointing), for the whole field in one queued query, checks
the number of rows against the server's own COUNT, cuts the rows
into the same cones and writes the files ``tile_query`` would write, without
the rows outside the field's 2 deg cone, which the command drops. The
unchanged command then finds them there. Nothing else is written.

Usage: python scripts/p4_fold2_tiles.py verify [N] | fill
verify: rebuild N tiles that the portal answered in an earlier fold and compare
rows, values and order.
"""
import hashlib, io, os, pickle, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import astropy.units as u
import numpy as np
import pandas as pd
import requests
from astropy.coordinates import SkyCoord
from astropy.table import Table

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
from p4_gate_v2_fold2_colab import needed_by_fold2  # noqa: E402

from golge import cli
from golge.campaign.store import campaign_dir
from golge.config import load_config
from golge.cotrend.confirm import tile_centres
from golge.cotrend.stream_bases import key_name, load_policy, order, status

TAP = "https://mast.stsci.edu/vo-tap/api/v0.1/caom/async"
WHERE = (
    "FROM dbo.obspointing WHERE provenance_name='QLP' AND sequence_number IN ({s})"
    " AND s_ra >= {a!r} AND s_ra < {b!r} AND s_dec >= {lo!r} AND s_dec < {hi!r}"
)
BOX = (20.0, 20.0)  # deg on the sky: a whole field at once (cut only at right ascension 0)
THREADS, TRIES, PATIENCE = 4, 40, 1800
# Queued (async) queries: MAST cuts a direct one off after 60 s, and on 2026-12-28 a field took
# longer than that in one piece and no less in many; the queue answered a whole field in 42 s.
SLOTS = threading.Semaphore(THREADS)


def say(*words):
    print(time.strftime("%H:%M:%SZ", time.gmtime()), *words, flush=True)


def queued(query):
    """Run one query in the server's queue and return its result."""
    form = {"REQUEST": "doQuery", "LANG": "ADQL", "QUERY": query, "FORMAT": "votable", "MAXREC": 1000000, "PHASE": "RUN"}
    reply = requests.post(TAP, data=form, timeout=(30, 90), allow_redirects=False)
    reply.raise_for_status()
    job = reply.headers["Location"]
    started = time.monotonic()
    while time.monotonic() - started < PATIENCE:
        state = requests.get(f"{job}/phase", timeout=(30, 90))
        state.raise_for_status()
        phase = state.text.strip().upper()
        if phase == "COMPLETED":
            result = requests.get(f"{job}/results/result", timeout=(30, 300))
            result.raise_for_status()
            return result.content
        if phase in ("ERROR", "ABORTED", "HELD", "SUSPENDED", "UNKNOWN"):
            raise RuntimeError(f"the server's job ended as {phase}: {job}")
        time.sleep(2.0)
    raise TimeoutError(f"no result after {PATIENCE} s: {job}")


def ask(query):
    """Return the rows of one ADQL query; a failed or silent try goes again after a pause."""
    for attempt in range(TRIES):
        try:
            with SLOTS:
                content = queued(query)
            if b'value="ERROR"' in content:
                raise RuntimeError(content[:200].decode(errors="replace"))
            return Table.read(io.BytesIO(content), format="votable").to_pandas().rename(columns=str.lower)
        except Exception as error:  # noqa: BLE001 - every failure is retried, then raised
            if attempt == TRIES - 1:
                raise
            say(f"  again ({type(error).__name__} {str(error)[:60]})")
            time.sleep(min(30.0, 2.0 * (attempt + 1)))


def boxes(centre, reach):
    """Return (ra from, ra to, dec from, dec to) boxes of about BOX deg that cover the cone's box."""
    ra, dec = centre
    lo, hi = max(-90.0, dec - reach), min(90.0, dec + reach)
    if max(abs(lo), abs(hi)) >= 89.0:
        spans, narrow = [(0.0, 360.0001)], 0.05
    else:
        # The largest right-ascension offset of a point within reach of the centre.
        narrow = float(np.cos(np.radians(dec)))
        half = float(np.degrees(np.arcsin(min(1.0, np.sin(np.radians(reach)) / narrow)))) + 0.01
        a, b = float((ra - half) % 360.0), float((ra + half) % 360.0)
        spans = [(a, b)] if a < b else [(a, 360.0001), (0.0, b)]
    decs = np.linspace(lo, hi + 1e-6, int(np.ceil((hi - lo) / BOX[1])) + 1)
    out = []
    for a, b in spans:
        ras = np.linspace(a, b, max(1, int(np.ceil((b - a) * narrow / BOX[0]))) + 1)
        out += [
            (float(ras[i]), float(ras[i + 1]), float(decs[j]), float(decs[j + 1]))
            for j in range(len(decs) - 1)
            for i in range(len(ras) - 1)
        ]
    middle = SkyCoord(ra * u.deg, dec * u.deg)

    def touches(box):
        a, b, lo, hi = box
        grid = np.meshgrid(np.linspace(a, b, 9), np.clip(np.linspace(lo, hi, 9), -90.0, 90.0))
        return middle.separation(SkyCoord(grid[0].ravel() * u.deg, grid[1].ravel() * u.deg)).deg.min() <= reach + 0.3

    return [b for b in out if touches(b)]


def box_rows(sectors, box):
    """Return the rows of one box, as many as the server counts; kept on disk for a restart."""
    a, b, lo, hi = box
    path = None
    if os.environ.get("GOLGE_EXAM_PRODUCTS"):
        kept = Path(os.environ["GOLGE_EXAM_PRODUCTS"]).parent / "boxes"
        kept.mkdir(parents=True, exist_ok=True)
        path = kept / (hashlib.sha256(repr((sectors, box)).encode()).hexdigest() + ".pkl")
        if path.is_file():
            return pickle.loads(path.read_bytes())  # noqa: S301 - written below
    started = time.monotonic()
    where = WHERE.format(s=",".join(map(str, sectors)), a=a, b=b, lo=lo, hi=hi)
    rows = ask(f"SELECT obsid,objID,target_name,s_ra,s_dec,sequence_number,s_region {where}")
    count = int(ask(f"SELECT COUNT(*) AS n {where}")["n"].iloc[0])
    if count != len(rows):
        raise RuntimeError(f"{len(rows)} rows, the server counts {count}")
    if path is not None:
        partial = path.with_suffix(".partial")
        partial.write_bytes(pickle.dumps(rows))
        partial.replace(path)
        say(f"  box from {a:.1f}: {len(rows)} rows, {time.monotonic() - started:.0f} s")
    return rows


def field(centre, sectors, reach):
    """Return every QLP observation of the sectors within ``reach`` deg of a centre (a box around it)."""
    wanted = sorted({int(x) for x in np.atleast_1d(sectors)})
    # The server answers a list of sectors much faster than a single one (5 s against 29 s for
    # the same box, 2026-12-28), so at least three are asked for and the others dropped here.
    sectors = sorted({*wanted, *(wanted[0] + i for i in range(3 - len(wanted) + 1))}) if len(wanted) < 3 else wanted
    with ThreadPoolExecutor(THREADS) as pool:
        parts = list(pool.map(lambda x: box_rows(sectors, x), boxes(centre, reach)))
    rows = pd.concat([p for p in parts if len(p)], ignore_index=True)
    rows = rows[rows["sequence_number"].astype(int).isin(wanted)].reset_index(drop=True)
    if rows["obsid"].duplicated().any():
        raise RuntimeError("an observation came twice")
    return rows


def cut(rows, points, tile, radius, sector, name):
    """Return one tile as golge.cotrend.sample.field_candidates returns it."""
    # The portal takes every star whose footprint (a circle, s_region) touches the
    # cone, and returns the rows by objID.
    size = rows["s_region"].astype(str).str.extract(r"(?i)^\s*circle\s+(?:icrs\s+)?\S+\s+\S+\s+(\S+)")[0].astype(float)
    if size.isna().any():
        raise RuntimeError(f"a footprint that is not a circle: {rows['s_region'][size.isna()].iloc[0]}")
    near = SkyCoord(tile[0] * u.deg, tile[1] * u.deg).separation(points).deg <= radius + size.to_numpy()
    part = rows[near].sort_values("objid", kind="stable", key=lambda c: c.astype("int64")).reset_index(drop=True)
    return pd.DataFrame(
        {
            "tic_id": pd.to_numeric(part["target_name"], errors="coerce").astype("Int64"),
            "ra_deg": part["s_ra"].astype(float),
            "dec_deg": part["s_dec"].astype(float),
            "sector": part["sequence_number"].astype(int),
            "obsid": part["obsid"].astype(str),
            "field": name,
        }
    ).dropna(subset=["tic_id"])


def tile_name(tile, radius, sector):
    return f"tile_{tile[0]:.5f}_{tile[1]:+.5f}_{radius:g}_s{int(sector)}"


def pending():
    """Return the CCD-sectors ``golge gate-bases`` will draw, with their centres, in its order."""
    work = cli._gate_bases_root()  # noqa: SLF001
    apply_cfg = load_config("cotrend")["apply"]
    bases = campaign_dir(apply_cfg["bases_campaign"]) / apply_cfg["bases_dir"]
    needs = cli._bases_needs(list(load_config("search")["stitch"]["priority"]))  # noqa: SLF001
    build = set((load_policy(work) or {"build": []})["build"])
    needed = needed_by_fold2(needs)
    _, positions = cli._bases_exclusions(load_config("cotrend"))  # noqa: SLF001
    keys = [
        k
        for k in order(needs)
        if k in needed and key_name(k) in build and status(k, bases, [work, cli._adopt_root()]) == "pending"  # noqa: SLF001
    ]
    return [(k, positions[min(t for t in needs[k] if t in positions)]) for k in keys]


def geometry():
    radius = float(load_config("cotrend")["stage2"]["cone_radius_deg"])
    return radius, float(load_config("runtime")["cotrend"]["cone_tile_deg"])


def fill():
    """Write the missing tile files of every pending CCD-sector; each field is asked for once."""
    radius, small = geometry()
    folder = cli._gate_bases_root() / "tiles"  # noqa: SLF001
    folder.mkdir(parents=True, exist_ok=True)
    todo = pending()
    say(f"{len(todo)} CCD-sectors to draw")
    fields = {}
    for key, centre in todo:
        wanted = {tile_name(t, small, key[0]): (t, key[0]) for t in tile_centres(*centre, radius, small)}
        missing = {n: t for n, t in wanted.items() if not (folder / f"{n}.parquet").is_file()}
        fields.setdefault(centre, {}).update(missing)
    say(f"{len(fields)} fields")

    def one(item):
        centre, missing = item
        if not missing:
            return
        started = time.monotonic()
        sectors = sorted({s for _, s in missing.values()})
        # The command drops every row outside the field's own cone (confirm._assemble), so only
        # the cone is asked for: a tile at its edge lacks rows that would be dropped anyway.
        every = field(centre, sectors, radius + 0.02)
        for sector in sectors:
            rows = every[every["sequence_number"].astype(int) == sector].reset_index(drop=True)
            points = SkyCoord(rows["s_ra"].to_numpy(float) * u.deg, rows["s_dec"].to_numpy(float) * u.deg)
            for name, (tile, s) in missing.items():
                if s == sector:
                    partial = folder / f"{name}.parquet.partial"
                    cut(rows, points, tile, small, sector, name).to_parquet(partial, index=False)
                    partial.replace(folder / f"{name}.parquet")
        say(f"field {centre[0]:.1f} {centre[1]:+.1f}: sectors {sectors}, {len(every)} rows, {len(missing)} tiles written, {time.monotonic() - started:.0f} s")

    # The field that the most CCD-sectors share goes first.
    with ThreadPoolExecutor(THREADS) as pool:
        list(pool.map(one, sorted(fields.items(), key=lambda f: -len(f[1]))))
    say("TILES DONE")


def verify(count):
    """Rebuild stored portal tiles of earlier folds and compare rows, values and order."""
    folder = cli._gate_bases_root() / "tiles"  # noqa: SLF001
    names = sorted(folder.glob("tile_*.parquet"))
    if not names:
        raise SystemExit("no stored tile to compare with")
    bad = 0
    for path in names[:: max(1, len(names) // count)][:count]:
        _, ra, dec, radius, sector = path.stem.split("_")
        tile, small = (float(ra), float(dec)), float(radius)
        stored = pd.read_parquet(path)
        rows = field(tile, int(sector[1:]), small + 0.02)
        points = SkyCoord(rows["s_ra"].to_numpy(float) * u.deg, rows["s_dec"].to_numpy(float) * u.deg)
        new = cut(rows, points, tile, small, int(sector[1:]), path.stem)
        a, b = stored.set_index("obsid"), new.set_index("obsid")
        same = list(a.index) == list(b.index)
        both = a.index.intersection(b.index)
        values = all((a.loc[both, c] == b.loc[both, c]).all() for c in ("tic_id", "ra_deg", "dec_deg", "sector"))
        bad += not (same and values)
        say(
            f"{path.stem}: stored {len(a)}, new {len(b)}, only stored {len(set(a.index) - set(b.index))}, "
            f"only new {len(set(b.index) - set(a.index))}, values equal {values}, same rows in the same order {same}, "
            f"types {[str(a)+"|"+str(b) for a, b in zip(stored.dtypes, new.dtypes) if a != b]}"
        )
    say("VERIFY PASSED" if not bad else f"VERIFY FAILED: {bad} tiles differ")
    raise SystemExit(1 if bad else 0)


if __name__ == "__main__":
    if sys.argv[1:2] == ["verify"]:
        verify(int(sys.argv[2]) if len(sys.argv) > 2 else 12)
    elif sys.argv[1:] == ["fill"]:
        fill()
    else:
        raise SystemExit(__doc__)
