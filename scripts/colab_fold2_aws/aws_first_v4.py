"""Run the fold 2 fetch with TGLC files taken from the AWS copy of MAST first.

Only the host of the bytes changes. Each file is the listed object of the same
path (golge.data.cache.aws_object), checked against its ETag and by the
fetch's own whole-file check; otherwise it comes from archive.stsci.edu as
before. The sidecar names the host used and the original address. Before the
fetch, files already saved from archive.stsci.edu are compared with AWS by
sha256; one difference stops the run. Files not on AWS wait for
archive.stsci.edu with the same 2 h budget but pauses of 5 to 60 s, not 30 to 1200 s.

Everything a star needs (its two MAST queries, its files) is asked for ahead by
a few threads; a request that fails or hangs goes to the back of its queue and
is tried again later. The unchanged script then saves the stars whose answers
are all here first, and each file still passes through the cache's own checks.
The files, their order within a star and the saved archives are the script's.
"""
import hashlib, heapq, importlib.util, itertools, json, sys, threading, time, types, zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from golge.campaign import fetch
from astroquery.mast import ObservationsClass
from golge.data import cache, mast
from golge.net import Backoff, EndpointError, bound, get, is_transient

SRC = "https://archive.stsci.edu/hlsps/tglc/"
plain = cache.fetch_url


def on_aws(url):
    return cache.aws_object("mast:HLSP/tglc/" + url[len(SRC):], url.rsplit("/", 1)[-1])


def fetch_url(product, url):
    name = url.rsplit("/", 1)[-1]
    if url.startswith(SRC) and cache._cached(cache.cache_path(product, name)) is None:
        try:
            hit = on_aws(url)
            if hit is not None:
                return cache._download(product, name, hit[0], None, hit[0],
                    check=lambda b: cache._etag_ok(b, hit[1]), mirror_of=url, patient=False)
        except (EndpointError, cache.ET.ParseError, ValueError) as error:
            print("AWS copy of", name, "failed:", error, "- using archive.stsci.edu", flush=True)
    return plain(product, url)


def compare(folder):
    report = folder / "aws_check_fold2.json"
    if report.is_file() and json.loads(report.read_text()).get("passed"):
        return
    if report.is_file():
        report.replace(folder / "aws_check_fold2_first.json")
    stars, rows = sorted((folder / "out-fold2" / "stars").glob("tic*.zip")), []
    for star in stars[:: max(1, len(stars) // 70)]:
        with zipfile.ZipFile(star) as archive:
            for name in archive.namelist():
                if name.endswith(".provenance.json"):
                    side = json.loads(archive.read(name))
                    if side["source_url"].startswith(SRC):
                        rows.append((side["source_url"], side["sha256"]))
        if len(rows) >= 500:
            break
    same, different, absent = 0, [], []

    def one(row):
        hit = on_aws(row[0])
        return hit and hashlib.sha256(get(hit[0], timeout_s=60.0)).hexdigest() == row[1]

    with ThreadPoolExecutor(8) as pool:
        for (url, _), equal in zip(rows, pool.map(one, rows)):
            if equal is None:
                absent.append(url)
            elif equal:
                same += 1
            else:
                different.append(url)
    passed = same >= 200 and not different
    report.write_text(json.dumps({"written_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "same": same, "different": different, "not_on_aws": absent, "passed": passed}, indent=1))
    print("AWS check:", same, "same,", len(different), "different,", len(absent), "not on AWS (sectors",
          *sorted({u.split("/tglc/s")[1][:4] for u in absent}), "):",
          "PASSED" if passed else "STOPPED", flush=True)
    if not passed:
        raise SystemExit(3)


WAIT, BUDGET_S = Backoff(7200.0, 5.0, 60.0), 7200.0
LANES = {"mast": 3, "aws": 8, "archive": 6}  # requests at a time
KEEP = Path(__file__).resolve().parent / "ahead"  # archive bytes, kept for a restart
BODY, HIT, QUERY, PRODUCTS = {}, {}, {}, {}
plain_aws, plain_query, plain_products = cache.aws_object, mast.product_observations, mast.light_curve_products


class Client(threading.local):
    """A MAST client per thread, giving up on a silent answer after 90 s, not 300 s."""

    def __init__(self):
        self.it = ObservationsClass()
        bound(self.it._session, 30.0, 90.0)


class Ahead:
    def __init__(self):
        self.lock, self.count = threading.Lock(), itertools.count()
        self.heaps, self.open, self.gave_up = {lane: [] for lane in LANES}, Counter(), set()

    def add(self, lane, tic, work):
        with self.lock:
            self.open[tic] += 1
            heapq.heappush(self.heaps[lane], (0.0, next(self.count), 0, None, tic, work))

    def serve(self, lane):
        while True:
            with self.lock:
                heap = self.heaps[lane]
                job = heapq.heappop(heap) if heap and heap[0][0] <= time.monotonic() else None
            if job is None:
                time.sleep(0.2)
                continue
            _, _, tries, first, tic, work = job
            first = first or time.monotonic()
            try:
                work()
            except Exception as error:
                again = lane == "mast" or is_transient(error)
                if again and time.monotonic() - first < BUDGET_S:
                    due = time.monotonic() + min(60.0, 5.0 * 2**tries)
                    with self.lock:
                        heapq.heappush(heap, (due, next(self.count), tries + 1, first, tic, work))
                    print(f"later: {lane}, TIC {tic}, try {tries + 1}: {type(error).__name__} {str(error)[:60]}", flush=True)
                    continue
                print(f"gave up ahead: {lane}, TIC {tic}: {str(error)[:200]}", flush=True)
                self.gave_up.add(tic)
            with self.lock:
                self.open[tic] -= 1

    def query(self, tic):
        table = plain_query(tic)
        if any(str(name) != str(tic) for name in (table["target_name"] if len(table) else [])):
            raise RuntimeError("the answer is for another star")
        rows = plain_products(table) if len(table) else []
        if len(rows) and not {str(p) for p in rows["parent_obsid"]} <= {str(o) for o in table["obsid"]}:
            raise RuntimeError("the products are for another star")
        for row in rows:
            self.file(tic, str(row["dataURI"]), str(row["productFilename"]), None)
        PRODUCTS[id(table)] = rows
        QUERY[tic] = table

    def file(self, tic, uri, name, url):
        def from_aws():
            hit = HIT[uri, name] = plain_aws(uri, name)
            if hit is not None:
                BODY[hit[0]] = get(hit[0], timeout_s=60.0)
            elif url is not None:
                self.add("archive", tic, from_archive)

        def from_archive():
            kept = KEEP / hashlib.sha256(url.encode()).hexdigest()
            if not kept.is_file():
                KEEP.mkdir(exist_ok=True)
                part = kept.with_suffix(".part")
                part.write_bytes(get(url, timeout_s=120.0))
                part.replace(kept)
            BODY[url] = kept.read_bytes()

        self.add("aws", tic, from_aws)


def cache_get(url, **options):
    body = None if options.get("params") else BODY.pop(url, None)
    return get(url, **options) if body is None else body


def products(table):
    rows = PRODUCTS.get(id(table))
    return plain_products(table) if rows is None else rows


class ReadyFirst(list):
    """The script's list of stars; its own thread is given the ready ones first."""

    def __iter__(self):
        if threading.current_thread() is not threading.main_thread():
            yield from super().__iter__()
            return
        left = [star for star in super().__iter__() if star[0] not in self.session.stars]
        yield from [star for star in super().__iter__() if star not in left]
        while left:
            self.session.check()
            ready = [s for s in left if not self.ahead.open[s[0]]]
            good = [s for s in ready if s[0] not in self.ahead.gave_up]
            if good or len(ready) == len(left):
                star = (good or ready)[0]
                left.remove(star)
                yield star
            else:
                time.sleep(0.5)


def load(path):
    spec = importlib.util.spec_from_file_location("p4_fold2_colab_fetch", path)
    script = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = script
    spec.loader.exec_module(script)
    plain_download = script.download

    def download(session, urls):
        ahead, stars = Ahead(), session.plan.todo
        for tic, _ in stars:
            if tic not in session.stars:
                ahead.add("mast", tic, lambda tic=tic: ahead.query(tic))
                for _, url in urls.get(tic, []):
                    ahead.file(tic, "mast:HLSP/tglc/" + url[len(SRC):], url.rsplit("/", 1)[-1], url)
        for lane, threads in LANES.items():
            for _ in range(threads):
                threading.Thread(target=ahead.serve, args=(lane,), daemon=True).start()
        session.plan.todo = ReadyFirst(stars)
        session.plan.todo.session, session.plan.todo.ahead = session, ahead
        try:
            plain_download(session, urls)
        finally:
            session.plan.todo = stars

    script.download = download
    return script


def patch():
    client = Client()
    vars(mast)["Observations"] = types.SimpleNamespace(
        query_criteria=lambda **k: client.it.query_criteria(**k),
        get_product_list=lambda table: client.it.get_product_list(table))
    vars(mast)["network_backoff"] = lambda: Backoff(0.0, 5.0, 60.0) if threading.current_thread() is not threading.main_thread() else WAIT
    vars(mast)["product_observations"] = lambda tic: QUERY[tic] if tic in QUERY else plain_query(tic)
    vars(mast)["light_curve_products"] = products
    vars(cache).update(aws_object=lambda uri, name: HIT[uri, name] if (uri, name) in HIT else plain_aws(uri, name),
                       network_backoff=lambda: WAIT, get=cache_get)
    vars(fetch)["fetch_url"] = fetch_url


if __name__ == "__main__":
    compare(Path(sys.argv[1]))
    patch()
    sys.argv = ["scripts/p4_fold2_colab_fetch.py", "run", *sys.argv[1:]]
    raise SystemExit(load(sys.argv[0]).main())
