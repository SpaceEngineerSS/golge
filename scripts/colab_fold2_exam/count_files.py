"""Files received per fold 2 star against the files expected (names only)."""
import json, os, re, sys, zipfile
from collections import Counter
from pathlib import Path
import pandas as pd
F = Path(sys.argv[1]); sel = pd.read_parquet(Path(os.environ["GOLGE_DATA_DIR"]) / "campaigns/gate/selection.parquet").set_index("tic_id")
L = pd.read_parquet(F / "fold2/tglc_target_lists.parquet"); L = L[L.listed]
todo = [int(t) for t, _ in json.loads((F / "fold2/todo.json").read_text())["stars"]]
def version(u): return "script" if u < "2026-12-28T10:50" else "v2" if u < "2026-12-28T12:02" else "v3" if u < "2026-12-28T12:10" else "v4"
diff = Counter(); total = want = 0
for t in todo:
    with zipfile.ZipFile(F / f"out-fold2/stars/tic{t}.zip") as z: rec = json.loads(z.read("record.json"))
    names = [f["path"] for f in rec["files"]]; got = {p: {int(re.search(r"[_-]s(\d{4})[-_]", n)[1]) for n in names if n.startswith(p.lower() + "/")} for p in ("QLP", "TESS-SPOC", "TGLC")}
    exp = {p: set(map(int, s)) for p, s in json.loads(sel.loc[t, "products"]).items()}
    listed = set(map(int, L[L.tic_id == t].sector)); total += len(names); want += sum(map(len, exp.values())) + len(listed)
    for p in ("QLP", "TESS-SPOC", "TGLC"):
        e = exp.get(p, set()) | (listed if p == "TGLC" else set())
        for s in sorted(e - got[p]): print(f"missing  TIC {t} {p} sector {s} ({version(rec['saved_utc'])}, {'listed for TGLC' if s in listed and p == 'TGLC' else 'in the selection'})"); diff["missing", p, version(rec["saved_utc"])] += 1
        for s in sorted(got[p] - e): print(f"extra    TIC {t} {p} sector {s} ({version(rec['saved_utc'])})"); diff["extra", p, version(rec["saved_utc"])] += 1
    if len(names) != len(set(names)): print("duplicate name", t)
print("files", total, "expected", want, dict(diff))
