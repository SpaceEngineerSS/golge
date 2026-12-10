# The stalled target selection of campaign 5: an unanswered TIC query without a timeout (2026-12-10)

**Label: exploratory, validation incomplete.** Branch `linux-port`. The search code, its thresholds and every configuration file that enters the search hash are unchanged; the changes are in the network layer and in `configs/runtime.toml` (operational, outside the hash). Nothing was run on TIKE from here.

## 1. What happened

On TIKE (kit `f2aafea`) `explore-select` of campaign 5 wrote `field_sectors.json`, built its indexes, took a MAST slot and then waited: 70 minutes in the first run and 5.5 minutes in the second, with no line in its log, no retry and no failure (operator's observation).

**Reproduced on the development machine** (Windows, 2026-12-10, 09:39Z to 09:48Z) with the same call and configuration, `tic_from_config().bright_cone(270, +30, 2.0, (10.0, 13.5))`: no answer in more than eight minutes. The stack of the blocked call, dumped every two minutes and identical each time (shortened):

```
ssl.py                      read
http/client.py              _read_status          <- waiting for the first line of the answer
urllib3/connectionpool.py   _make_request
requests/sessions.py        request
astroquery/query.py:77      request               <- timeout=self.timeout, which is None
astroquery/query.py:372     _request
astroquery/mast/discovery_portal.py:183  _request <- no timeout argument is passed
astroquery/mast/collections.py:471       query_criteria_async
golge/mast_limit.py         run                   <- holds the MAST slot
golge/net.py                retry_transient
golge/catalog/tic.py        bright_cone
```

## 2. Which request, and why `timeout_s` did not bound it

- **The request** is the filtered TIC query of the target selection: `Catalogs.query_criteria(catalog="Tic", ra=[..], dec=[..], Tmag=[..])`, one POST to the MAST portal (`Mast.Catalogs.Filtered.Tic`), made by astroquery 0.4.11.
- **No timeout exists on that path.** astroquery's MAST classes (`PortalAPI._request`, `ServiceAPI._request`) call their HTTP session without a timeout, and `requests` then waits without limit for the first byte. astroquery's own `timeout` setting (600 s) is only compared with the elapsed time *after* a response has arrived, so it cannot end a request that gets none.
- **`[http] timeout_s = 300` never applied here.** It is passed by `golge.net.get` to plain downloads (index files, light curves, the S3 listing). Queries made through astroquery did not read it.
- **The retry never fired** because nothing failed: `retry_transient` retries an error, and a read that waits forever raises none.

## 3. The field is not too large

The guess of an oversized query does not hold:

- **The same query for campaign 4's field did not answer either** on 2026-12-10 (more than eight minutes), and neither did a filtered box of **0.05 deg** (read timeout after 60 s, twice, at 09:49Z and 10:14Z). On 2026-12-09 campaign 4's query answered on TIKE within the 192 s of its selection.
- At the same times a **cone** query of 0.02 deg answered in 3 s and a **filtered query by identifier** in 3 s. So what does not answer is the filtered query with ranges on position and magnitude, whatever its size. Why, on MAST's side, is not known here.
- **Row counts.** Campaign 4: 5,735 TIC rows in the cone (operator's log). Campaign 5: **about 4,000 to 4,900 rows in its cone, an estimate, fewer than campaign 4** (its cone is 12.6 square degrees against 28.3). The estimate is from cones of 0.4 deg read here: one at the centre holds 10,474 TIC rows of all magnitudes, 196 of them in Tmag 10 to 13.5 (390 per square degree); seven at the field's western edge hold 1,108 in range (315 per square degree). The exact number is not known: the query that would give it does not answer, and the read through cones was not completed here (section 5).

## 4. The fix

1. **A read timeout that applies** (`golge.net.DefaultTimeout`, `bound`; `golge.mast_limit.bound_clients`). An HTTP adapter gives every request that carries no timeout a connect and a read limit; `limited()`, through which every MAST query of the package already passes, mounts it on the sessions of astroquery's `Catalogs`, `Observations` and `Tesscut`. `configs/runtime.toml [mast] connect_timeout_s = 30`, `read_timeout_s = 300`. The read limit is the longest silence between two pieces of an answer; the portal answers a running query with a short status, so a healthy request is not silent for minutes.
2. **A logged retry.** A timeout is a transient failure: `retry_transient` logs each failed try as a warning and retries with the `[network]` pauses, and logs "giving up" when its time is used. A step that ends so fails with the timeout in its log, which the chain classifies as a network failure and retries three times, 30 minutes apart.
3. **No tiling of the filtered query**, because its size is not the cause (section 3). Instead, **a second way to the same rows**: when the filtered query has given no answer for `[mast] tic_box_budget_s = 900` (three tries), `bright_cone` reads the field through the cone service in cones of `tic_cone_tile_deg = 0.4` (`region_tiled`: each cone under the existing limiter, retried, and kept on disk so that a resumed selection repeats no query) and applies the magnitude range locally. The log says which way was used. About fifty times more rows travel than are kept, so it is slow (about a minute per cone) and stays the second choice.
4. **Preflight:** the chain's preflight now requires the `[mast]` keys.

### Is the second way the same selection?

Checked against the stored selection of campaign 3, whose 6,009 rows came from the filtered query on 2026-12-06 (exploratory check, scripts in `<data>/runs/session_scripts_20261210/`):

- in three cones of 0.39 deg at different places of that field, the stars in Tmag 10 to 13.5 from the cone service are **the same 145, 149 and 118 TIC identifiers** as the stored rows there, none more and none fewer;
- for 155 stars, all 19 kept columns (`configs/catalogs.toml [tic] columns`) are **equal value for value**, missing values included, between the cone service and the filtered query by identifier.

Not checked: a whole field both ways on the same day (the filtered query does not answer).

## 5. End to end here

`explore-select` of campaign 5 from commit `0c334f2`, in a scratch data directory built from the kit's data archive (nothing of it is in the real data directory):

- 09:58Z start; the same field sectors as on TIKE (26, 40, 52, 53, 79, 80); the twelve indexes built by 10:21Z;
- 10:21:27Z the filtered query; **10:26:28Z, 10:31:58Z and 10:37:59Z: a read timeout after exactly 300 s each time, each logged as a warning**, the last with "failed after 993 s of retries ... giving up";
- 10:37:59Z "TIC box query gave no answer ...; reading the field from cones of 0.40 deg"; seven cones read and kept by 10:44Z, about 50 s each;
- **then the run was stopped by the session host, which was short of memory** (not a failure of the run, which held 360 MB). It was not started again. About 58 of some 65 cones and the rest of the selection were **not run here**: the complete selection through the cone way is not demonstrated end to end. The kept cones are on disk and a rerun would continue from them.

The log is kept as `<data>/runs/session_scripts_20261210/select_campaign5_scratch.log`.

## 6. The same unbounded call on the fetch and bases paths

Yes: every astroquery call had it. All of them pass through `limited()` and are bounded by the same change.

| Path | Call | Before | Now |
|---|---|---|---|
| select | TESScut sector lookup (`mast.observed_ccds`) | no timeout | bounded, retried |
| select | TIC filtered box (`tic.bright_cone`) | no timeout | bounded, retried, then cones |
| fetch | HLSP observation and product list queries (`mast.product_observations`, `light_curve_products`) | no timeout | bounded, retried |
| bases | QLP observations of a field (`cotrend.sample.field_candidates`), product lists (`_products`) | no timeout | bounded, retried |
| bases | TIC cones (`tic.region_tiled`), TIC by identifier (`fetch_by_ids`) | no timeout | bounded, retried |
| all | plain downloads (`net.get`: indexes, light curves from AWS and MAST, S3 listing, target lists), `content_length` | 300 s (`[http] timeout_s`) | unchanged |

Outside the chain, two helper scripts call astroquery directly without the limiter (`scripts/p3_aws_check.py`, `scripts/record_fixtures.py`); they are not bounded and are run by hand only.

## 7. Tests

`tests/unit/test_mast_timeout.py`, against a local socket that accepts connections and never sends a byte:

- a session given the default timeout raises a read timeout within the limit, and a timeout the caller passes is kept;
- `bright_cone` through the real astroquery client pointed at that socket ends as a transient error within the limit, with the retries, the switch to cones and "giving up" in the log;
- with the filtered query silent and a synthetic cone service, `bright_cone` returns exactly the stars inside the radius and the magnitude range (both ends included, missing magnitudes left out), sorted by identifier.

## 8. Open points

1. **Why the filtered query does not answer** is MAST's side and unknown; if it is a fault there, it may be worth one line to the help desk with the times above.
2. **The read limit bounds silence, not the whole answer:** a server that sends a byte now and then is bounded only by astroquery's own 600 s check between portal polls. Not seen so far.
3. **The cone way costs about an hour per field** on the development machine; on TIKE, next to the archive, the plain downloads were three times faster, the queries were not measured.
4. `explore-select` still accepts an empty TIC answer (`open-questions.md`); unchanged here. `region_tiled` likewise keeps a cone that came back empty as empty; a cone of 0.4 deg over all magnitudes is never empty in truth, so a guard there would be cheap and is proposed, not made.
5. **The complete selection through cones was not run to its end** (section 5); its first full run will be on TIKE.
