import time, sys, warnings
warnings.simplefilter("ignore")
from astroquery.mast import Catalogs as C
def go(n, g):
    t = time.time()
    try: r = len(g())
    except Exception as e: r = type(e).__name__ + " " + str(e)[:110]
    print(n, round(time.time() - t, 1), r, flush=True)
go("0.05 cone old field", lambda: C.query_region("186.0048 59.692", radius="0.05 deg", catalog="TIC"))
go("0.05 cone new field", lambda: C.query_region("270.0 23.07", radius="0.05 deg", catalog="TIC"))
go("0.4 cone old field", lambda: C.query_region("186.0048 59.692", radius="0.4 deg", catalog="TIC"))
go("by id", lambda: C.query_criteria(catalog="Tic", ID=[261136679]))
go("small box", lambda: C.query_criteria(catalog="Tic", ra=[135, 135.05], dec=[67.5, 67.55], Tmag=[9, 12.5]))
