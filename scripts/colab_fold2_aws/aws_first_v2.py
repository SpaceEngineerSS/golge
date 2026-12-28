"""Run the fold 2 fetch with TGLC files taken from the AWS copy of MAST first.

Only the host of the bytes changes. Each file is the listed object of the same
path (golge.data.cache.aws_object), checked against its ETag and by the
fetch's own whole-file check; otherwise it comes from archive.stsci.edu as
before. The sidecar names the host used and the original address. Before the
fetch, files already saved from archive.stsci.edu are compared with AWS by
sha256; one difference stops the run. Files not on AWS wait for
archive.stsci.edu with the same 2 h budget but pauses of 5 to 60 s, not 30 to 1200 s.
"""
import hashlib, json, runpy, sys, time, zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from golge.campaign import fetch
from golge.data import cache
from golge.net import Backoff, EndpointError, get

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


if __name__ == "__main__":
    compare(Path(sys.argv[1]))
    vars(fetch)["fetch_url"] = fetch_url
    vars(cache)["network_backoff"] = lambda: Backoff(7200.0, 5.0, 60.0)
    sys.argv = ["scripts/p4_fold2_colab_fetch.py", "run", *sys.argv[1:]]
    runpy.run_path(sys.argv[0], run_name="__main__")
