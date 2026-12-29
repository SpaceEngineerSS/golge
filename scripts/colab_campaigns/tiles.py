"""Fetch the TIC cones of coming campaigns ahead of time with the project's own code; tiles.py K OF"""
import os, sys, time
from pathlib import Path
k, of = int(sys.argv[1]), int(sys.argv[2])
os.environ["GOLGE_DATA_DIR"] = f"/content/pre{k}"
from golge.catalog.tic import TICv82, tic_from_config
real, spots, tic = TICv82._tile, [], tic_from_config()
TICv82._tile = lambda s, a, b, c: (spots.append((a, b, c)), [])[1]
for ra, dec, r in [(135, 67.5, 3.5), (270, 22.5, 2.0), (255, 37.5, 3.0), (225, 30.0, 4.0)]:
    tic.region_tiled(float(ra), dec, r, 0.4)
rest = []
for ra, dec, r in [(195, 60.0, 4.0), (165, 67.5, 3.5)]:
    n = len(spots); tic.region_tiled(float(ra), dec, r, 0.4); rest.append(spots[n:]); del spots[n:]
have = Path("/content/golge-data/cache/tic_tiles"); out = Path(f"/content/pre{k}/cache/tic_tiles")
name = lambda s: f"{s[0]:.6f}_{s[1]:+.6f}_{s[2]:.3f}.ecsv"
if k == 0:
    for s in [s for s in rest[0] if (have / name(s)).is_file()][:3]:
        real(tic, *s); same = (out / name(s)).read_bytes() == (have / name(s)).read_bytes()
        print("check", name(s), "IDENTICAL" if same else "DIFFERENT", flush=True)
todo = [s for pair in zip(rest[0][::-1], rest[1][::-1]) for s in pair][:300] + spots
print(len(todo), "cones in all", flush=True)
for i, s in enumerate(todo[k::of]):
    pause = 30
    while not (have / name(s)).is_file():
        try:
            real(tic, *s); os.link(out / name(s), have / name(s))
        except FileExistsError:
            pass
        except Exception as e:
            print(time.strftime("%H:%M:%S", time.gmtime()), i, "waiting", type(e).__name__, flush=True)
            time.sleep(pause); pause = min(pause * 2, 240)
    if i % 10 == 0:
        print(time.strftime("%H:%M:%S", time.gmtime()), i, flush=True)
print("DONE", flush=True)
