"""Build the per-sector file indexes ahead of the campaign, several at once (project code, shorter waits)."""
import json, os, shutil, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
MAIN = Path("/content/golge-data"); os.environ["GOLGE_DATA_DIR"] = "/content/idx-data"
sys.path.insert(0, "/content/golge/src")
from golge.campaign.explore import regular_sectors
from golge.config import load_config
from golge.data import bulk_index as b, tglc_lists as t
from golge.net import Backoff
for m in (b, t):
    if hasattr(m, "network_backoff"): vars(m)["network_backoff"] = lambda: Backoff(7200.0, 3.0, 12.0)
def ready(p, s):
    f = MAIN / "catalogs/bulk_index" / b.TABLES[p] / f"s{s:04d}.parquet"
    return f, f.is_file() and f.with_suffix(".json").is_file()
def one(job):
    p, s, url = job; f, done = ready(p, s)
    if done: return
    t0 = time.time(); r = b.build_index(p, s, url); g = b.index_path(p, s); f.parent.mkdir(parents=True, exist_ok=True)
    if not ready(p, s)[1]:
        for x in (".parquet", ".json"):
            n = f.with_name(f.stem + x + ".ahead"); shutil.copy2(g.with_suffix(x), n); n.replace(f.with_suffix(x))
    print(time.strftime("%H:%M:%S"), p, s, r["light_curves"], f"{time.time() - t0:.0f}s", flush=True)
names = sys.argv[1:] or ["campaign-21"]
sec = sorted({int(s) for n in names for s in json.loads((MAIN / f"campaigns/{n}/field_sectors.json").read_text())["sectors"]})
sec = regular_sectors(sec, load_config("selection")["baseline"]["non_regular_sectors"]); jobs = []
with ThreadPoolExecutor(2) as ex: pages = dict(zip(b.TABLES, ex.map(b.page_links, b.TABLES)))
for p in ("TESS-SPOC", "QLP"): jobs += [(p, s, pages[p][s]) for s in reversed(sec) if s in pages[p]]
print("sectors", sec, "to build", sum(not ready(p, s)[1] for p, s, _ in jobs), flush=True)
with ThreadPoolExecutor(5) as ex:
    for f in [ex.submit(one, j) for j in jobs]:
        try: f.result()
        except Exception as e: print("FAILED", repr(e)[:200], flush=True)
print("INDEXES DONE", flush=True)
