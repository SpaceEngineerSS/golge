"""Does tic_box_budget_s change a campaign's stars? With the unchanged configuration (900 s): the field's TIC rows
as golge asks for them, against the rows from the small cones and against the campaign's stored selection."""
import logging, os, sys, time
os.environ["GOLGE_DATA_DIR"] = "/content/pretic"
logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s")
import numpy as np, pandas as pd
from golge.config import load_config
from golge.catalog.tic import tic_from_config
rt, ex = load_config("runtime")["mast"], load_config("exploratory")
print("tic_box_budget_s", rt["tic_box_budget_s"], flush=True)
lo, hi = float(ex["targets"]["tmag_min"]), float(ex["targets"]["tmag_max"])
def same(a, b):
    a = a.reset_index(drop=True); b = b.reset_index(drop=True)
    if list(a.columns) != list(b.columns) or len(a) != len(b): return f"DIFFERENT shape {a.shape} {b.shape}"
    bad = []
    for c in a.columns:
        x, y = a[c], b[c]
        if pd.api.types.is_numeric_dtype(x) and pd.api.types.is_numeric_dtype(y):
            ok = np.array_equal(x.to_numpy(float, na_value=np.nan), y.to_numpy(float, na_value=np.nan), equal_nan=True)
        else:
            ok = x.astype(str).tolist() == y.astype(str).tolist()
        if not ok: bad.append(c)
    return "IDENTICAL" if not bad else f"DIFFERENT columns {bad}"
for n in [int(x) for x in sys.argv[1:]]:
    f = ex["fields"][f"campaign-{n}"]; tic = tic_from_config(); t = time.time()
    a = tic.bright_cone(float(f["ra"]), float(f["dec"]), float(f["radius_deg"]), (lo, hi)).to_pandas(); took = time.time() - t
    b = tic._bright_cone_from_cones((float(f["ra"]), float(f["dec"]), float(f["radius_deg"])), (lo, hi), float(rt["tic_cone_tile_deg"])).to_pandas()
    s = pd.read_parquet(f"/content/golge-data/campaigns/campaign-{n}/selection.parquet")
    print(f"campaign-{n}: {len(a)} rows, unchanged setting {took:.0f} s; against cones: {same(a, b)}; tested stars in the stored selection "
          f"{len(s)}: {'SAME STARS' if set(a['ID'].astype(int)) == set(s['tic_id'].astype(int)) else 'DIFFERENT STARS'}", flush=True)
print("DONE", flush=True)
