"""Ask MAST and AWS ahead for what the basis step will need, several CCD-sectors at once.

``golge gate-bases`` handles one CCD-sector after the other, and within it asks
MAST for the product list of 200 observations at a time: 30 s to several
minutes each on 2026-12-28, 8 to 10 times per CCD-sector, for files that then
download in 20 s. This script repeats the command's own draw (same functions,
exclusions and seeds) for the next CCD-sectors, so that the product lists
(``memo``) and the light-curve files (golge's own checked cache) are there when
the unchanged command asks. It writes no basis, no header lookup and no
decision. If it missed something, the command asks MAST itself.

The product list of a QLP observation is its one ``_llc.fits`` file, whose MAST
directory follows from the TIC ID and the sector. The list is read from the
listing of that directory in the AWS Open Data copy; an observation whose
directory does not hold exactly one such file is asked of MAST. ``check``
compares the lists made this way with MAST's own answers.

Usage: python scripts/p4_fold2_ahead.py run     (while p4_fold2_tiles.py fill runs)
       python scripts/p4_fold2_ahead.py check   (needs the tiles of some CCD-sectors)
"""
import hashlib
import os
import pickle
import sys
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
from astropy.table import Table

AT_ONCE, TRIES, LISTERS = 3, 6, 16
CHUNK = 200  # golge.cotrend.sample._fetch_obsids
S3 = "{http://s3.amazonaws.com/doc/2006-03-01/}"


def directory(tic, sector):
    """Return the MAST directory of a star's QLP files in one sector, under HLSP/."""
    t = f"{int(tic):016d}"
    return f"qlp/s{int(sector):04d}/{t[:4]}/{t[4:8]}/{t[8:12]}/{t[12:]}"


def listed(row):
    """Return (obsid, data URI, file name) of a star-sector's one light curve on AWS, or None."""
    from golge.config import load_config
    from golge.data.cache import endpoint
    from golge.net import RetryPolicy, get

    obsid, tic, sector = row
    place = directory(tic, sector)
    http = load_config("runtime")["http"]
    body = get(
        endpoint("aws", "bucket"),
        params={"list-type": "2", "prefix": f"{endpoint('aws', 'hlsp_prefix')}{place}/"},
        timeout_s=float(http["timeout_s"]),
        retry=RetryPolicy.from_config(http),
    )
    keys = [item.findtext(f"{S3}Key") or "" for item in ET.fromstring(body).iter(f"{S3}Contents")]
    names = [k.rsplit("/", 1)[-1] for k in keys if k.endswith(("_llc.fits", "_lc.fits"))]
    return (str(obsid), f"mast:HLSP/{place}/{names[0]}", names[0]) if len(names) == 1 else None


def from_listing(rows, ask):
    """Return the product rows of observations (tic_id, sector, obsid); ``ask`` MAST for the rest."""
    todo = list(zip(rows["obsid"].astype(str), rows["tic_id"], rows["sector"], strict=True))
    with ThreadPoolExecutor(LISTERS) as pool:
        found = list(pool.map(listed, todo))
    rest = [row[0] for row, answer in zip(todo, found, strict=True) if answer is None]
    out = [answer for answer in found if answer is not None]
    if rest:
        out += [(str(r["obsID"]), str(r["dataURI"]), str(r["productFilename"])) for r in ask(rest)]
    return Table(rows=out, names=["obsID", "dataURI", "productFilename"], dtype=[str, str, str]), len(rest)


def place_of(obsids):
    """Return the file that keeps the product list of these observations, in this order."""
    folder = Path(os.environ["GOLGE_EXAM_PRODUCTS"])
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{hashlib.sha256(','.join(map(str, obsids)).encode()).hexdigest()}.pkl"


def memo(ask):
    """Return ``ask(obsids)`` kept on disk under the list's sha256."""

    def wrapped(obsids):
        path = place_of(obsids)
        if path.is_file():
            return pickle.loads(path.read_bytes())  # noqa: S301 - written below
        found = ask(obsids)
        keep(path, found)
        return found

    return wrapped


def keep(path, found):
    """Write a product list whole or not at all."""
    partial = path.with_name(f"{path.name}.{os.getpid()}.partial")
    partial.write_bytes(pickle.dumps(found))
    partial.replace(path)


def main(step):
    import p4_fold2_tiles as tiles

    from golge import cli, net
    from golge.config import load_config
    from golge.cotrend import sample
    from golge.cotrend.confirm import cone_rows, split_roles, tile_centres
    from golge.cotrend.stage2 import find_stars
    from golge.cotrend.stream_bases import key_name
    from golge.data import cache, mast

    waits = net.Backoff(7200.0, 5.0, 60.0)
    for module in (cache, mast, sample):
        vars(module)["network_backoff"] = lambda: waits
    plain = vars(sample)["_products"]
    ask = lambda obsids: sample._with_retries(lambda: plain(obsids))  # noqa: E731, SLF001
    vars(sample)["_products"] = memo(plain)
    cotrend, runtime = load_config("cotrend"), load_config("runtime")
    cfg = {**cotrend["study"], **cotrend["confirm"]}
    pause = float(runtime["campaign"]["mast_min_interval_s"])
    threads = int(runtime["cotrend"]["aws_threads"])
    need = int(cfg["basis_cap"]) + int(cfg["retention_stars"])
    radius, small = tiles.geometry()
    folder = cli._gate_bases_root() / "tiles"  # noqa: SLF001
    ready = Path(os.environ["GOLGE_EXAM_READY"])
    ready.mkdir(parents=True, exist_ok=True)
    exclude, _ = cli._bases_exclusions(cotrend)  # noqa: SLF001

    def lists(rows):
        """Keep the product list of every chunk that ``_fetch_obsids`` will ask for."""
        unique = rows.drop_duplicates("obsid")
        for start in range(0, len(unique), CHUNK):
            part = unique.iloc[start : start + CHUNK]
            path = place_of(list(part["obsid"].astype(str)))
            if not path.is_file():
                found, asked = from_listing(part, ask)
                keep(path, found)
                if asked:
                    tiles.say(f"  {asked} of {len(part)} observations asked of MAST")

    def headers(batch):
        """Return the placements ``header_ccds`` will find, without recording them."""
        lists(batch)
        files = sample._fetch_obsids(list(batch["obsid"].astype(str)), pause, threads)  # noqa: SLF001
        rows = [sample._header_placement(p) for p in files.values()]  # noqa: SLF001
        return pd.DataFrame([r[:4] for r in rows], columns=["tic_id", "sector", "camera", "ccd"])

    def stored(ra, dec, small_radius, sector):
        return pd.read_parquet(folder / f"{tiles.tile_name((ra, dec), small_radius, sector)}.parquet")

    def draw(key, centre):
        rows = cone_rows(centre, radius, small, lambda a, d, r: stored(a, d, r, key[0]))
        rows = rows[~rows["tic_id"].astype(int).isin(exclude)]
        chosen = find_stars(
            rows[["tic_id", "ra_deg", "dec_deg", "sector", "obsid"]],
            {key: need}, headers, float(cfg["lookup_factor"]), int(cfg["seed"]),
        )
        plan = split_roles(chosen, int(cfg["retention_stars"]), int(cfg["seed"]) + 1)
        if int((plan["role"] == "basis").sum()) >= int(cfg["basis_min"]):
            lists(plan)
            sample.fetch_sample(plan, pause, threads)
        return len(plan)

    def ahead(item):
        key, centre = item
        name = key_name(key)
        started = time.monotonic()
        note = "gave up, the command asks itself"
        for attempt in range(TRIES):
            try:
                note = f"{draw(key, centre)} stars ready"
                break
            except Exception as error:  # noqa: BLE001 - a file released meanwhile, or the network
                tiles.say(f"  {name} try {attempt + 1}: {type(error).__name__} {str(error)[:90]}")
                time.sleep(3.0)
        tiles.say(f"{name}: {note}, {time.monotonic() - started:.0f} s")
        (ready / name).touch()

    if step == "check":
        done, bad = set(), 0
        for path in sorted(folder.glob("tile_*.parquet")):
            rows = pd.read_parquet(path)
            sector = int(path.stem.rsplit("_s", 1)[1])
            if sector in done or len(rows) < CHUNK // 2:
                continue
            done.add(sector)
            part = rows.drop_duplicates("obsid").sample(CHUNK // 2, random_state=sector)
            mine, asked = from_listing(part, ask)
            real = ask(list(part["obsid"].astype(str)))
            a, b = ({(str(r["obsID"]), str(r["dataURI"]), str(r["productFilename"])) for r in t} for t in (mine, real))
            bad += a != b
            tiles.say(f"sector {sector}: {len(part)} observations, listing {len(a)} ({asked} asked of MAST), "
                      f"MAST {len(b)}, only one side {len(a ^ b)} {sorted(a ^ b)[:2]}")
            if len(done) == 8:
                break
        tiles.say("PRODUCT CHECK " + ("PASSED" if done and not bad else "FAILED"))
        raise SystemExit(bool(bad) or not done)
    def whole(item):
        key, centre = item
        names = [tiles.tile_name(t, small, key[0]) for t in tile_centres(*centre, radius, small)]
        return all((folder / f"{n}.parquet").is_file() for n in names)

    # Whichever CCD-sector has its tiles goes next; a slow field holds up only its own.
    waiting, jobs = tiles.pending(), []
    with ThreadPoolExecutor(AT_ONCE) as pool:
        while waiting:
            for item in [w for w in waiting if whole(w)]:
                waiting.remove(item)
                jobs.append(pool.submit(ahead, item))
            time.sleep(1.0)
        for job in jobs:
            job.result()
    tiles.say("AHEAD DONE")


if __name__ == "__main__":
    if sys.argv[1:] not in (["run"], ["check"]):
        raise SystemExit(__doc__)
    main(sys.argv[1])
