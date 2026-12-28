"""Build six bases of earlier folds again on this machine and compare them with the stored ones.

Written after fold 2's bases were built (12 of 26 passed the retention test, against about three in
four before) and before any fold 2 star was searched. The CCD-sectors are chosen by rule, not by
hand: for each cadence (sectors up to 26, 27 to 55, from 56) the first CCD-sector by name that the
development machine gave a basis, and the first that it refused after a measurable retention test.
The stars and their roles are those of the stored plan; the files are fetched again; the functions
are those of ``golge gate-bases``. Limits, written before the run: the same decision, every median
retention loss within 1e-4 (absolute), the same time stamps, and basis vectors equal within 1e-4
of their largest value, up to their sign.

It also prints how often each camera passed before and now, for information.

Usage (GOLGE_DATA_DIR = the test copy, GOLGE_EXAM_PRODUCTS set): python scripts/p4_fold2_bases_check.py
"""
import json, os, sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import p4_fold2_ahead as ahead  # noqa: E402

LIMIT = 1e-4


def main():
    from golge import cli
    from golge.campaign.store import campaign_dir
    from golge.config import load_config, search_config_hash
    from golge.cotrend import sample
    from golge.cotrend.confirm import basis_job
    from golge.data.compact import write_ccd_sector
    from golge.paths import data_dir

    work = cli._gate_bases_root()
    cotrend, runtime = load_config("cotrend"), load_config("runtime")
    cfg, apply_cfg = {**cotrend["study"], **cotrend["confirm"]}, cotrend["apply"]
    stored = campaign_dir(apply_cfg["bases_campaign"]) / apply_cfg["bases_dir"]
    pause, threads = float(runtime["campaign"]["mast_min_interval_s"]), int(runtime["cotrend"]["aws_threads"])
    plain = vars(sample)["_products"]
    vars(sample)["_products"] = ahead.memo(plain)

    def summaries(root):
        return {f.name[: -len("_summary.json")]: json.loads(f.read_text()) for f in sorted((root / "retention").glob("*_summary.json"))}

    old = {k: s for k, s in summaries(work).items() if (work / "retention" / f"{k}_plan.parquet").is_file() and s.get("retention_measurable")}
    exam = Path("/content/exam/data") / work.relative_to(data_dir())
    now = {k: s for k, s in summaries(exam).items() if k not in summaries(work)}
    for name, group in (("before", old), ("fold 2", now)):
        t = pd.DataFrame([(s["camera"], bool(s["basis"])) for s in group.values()], columns=["camera", "basis"])
        print(name, len(t), {int(c): f"{int(g['basis'].sum())} of {len(g)}" for c, g in t.groupby("camera")}, flush=True)
    chosen = []
    for lo, hi in ((1, 26), (27, 55), (56, 999)):
        for want in (True, False):
            chosen += [k for k, s in old.items() if lo <= s["sector"] <= hi and bool(s["basis"]) == want][:1]
    print("chosen by rule:", chosen, flush=True)
    out, bad = data_dir() / "bases_check", 0
    for name in chosen:
        s = old[name]
        key = (int(s["sector"]), int(s["camera"]), int(s["ccd"]))
        plan = pd.read_parquet(work / "retention" / f"{name}_plan.parquet")
        unique = plan.drop_duplicates("obsid")
        for start in range(0, len(unique), ahead.CHUNK):
            part = unique.iloc[start : start + ahead.CHUNK]
            ahead.keep(ahead.place_of(list(part["obsid"].astype(str))), ahead.from_listing(part, lambda o: sample._with_retries(lambda: plain(o)))[0])
        got = sample.fetch_sample(plan, pause, threads).dropna(subset=["path"])
        basis, kept = (got[got["role"] == r].sort_values("tic_id") for r in ("basis", "retention"))
        compact = write_ccd_sector(key, [cli._provenance_of(str(p)) for p in [*basis["path"], *kept["path"]]], out / "compact")
        new = basis_job({"sector": key[0], "camera": key[1], "ccd": key[2], "basis_paths": [str(p) for p in basis["path"]],
                         "retention_paths": [str(p) for p in kept["path"]], "compact": [str(c) for c in compact], "cfg": cfg,
                         "out_dir": str(out / "retention"), "bases_dir": str(out / "bases"), "config_hash": search_config_hash(), "run_id": None})
        a, b = s["retention"]["median_loss"], new["retention"]["median_loss"]
        loss = max((abs(a[h] - b[h]) for h in a), default=0.0) if set(a) == set(b) else float("inf")
        ok = bool(s["basis"]) == bool(new["basis"]) and s["n_basis"] == new["n_basis"] and loss <= LIMIT
        worst = 0.0
        if s["basis"] and new["basis"]:
            with np.load(stored / f"{name}.npz") as p, np.load(out / "bases" / f"{name}.npz") as q:
                same = np.array_equal(p["time"], q["time"], equal_nan=True) and p["vectors"].shape == q["vectors"].shape
                x, y = p["vectors"], q["vectors"]
                if same:
                    x, y = (v if v.shape[0] <= v.shape[1] else v.T for v in (x, y))
                    worst = max(min(np.nanmax(abs(u - w)), np.nanmax(abs(u + w))) / np.nanmax(abs(u)) for u, w in zip(x, y, strict=True))
                ok = ok and same and worst <= LIMIT
        bad += not ok
        print(f"{name}: basis {s['basis']}/{new['basis']}, stars {s['n_basis']}/{new['n_basis']}, losses {({h: round(v, 5) for h, v in a.items()})}, "
              f"largest loss difference {loss:.2e}, largest vector difference {worst:.2e}: {'ok' if ok else 'DIFFERS'}", flush=True)
    print("BASES CHECK " + ("PASSED" if chosen and not bad else f"FAILED: {bad}"))
    raise SystemExit(bool(bad) or not chosen)


if __name__ == "__main__":
    main()
