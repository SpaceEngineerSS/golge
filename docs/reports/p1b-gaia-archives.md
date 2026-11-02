# Gaia DR3 at ESA and at ARI Heidelberg: Phase 1b comparison

- Date: 2026-11-02
- Script: `scripts/compare_gaia_archives.py`
- Fixtures: `tests/fixtures/gaia/` (ESA retrieved 2026-11-02T19:50:35Z, ARI 2026-11-02T19:52:13Z)

## Why

The Gaia ESA Archive closes from 25 November 2026, 12:00 CET, until it reopens with Gaia DR4 on 2 December 2026 (ESA Gaia news, 8 October 2026). The ESA data-access page lists the partner data centres that serve the full Gaia releases: AIP, ARI, ASI SSDC, CDS and the Flatiron Institute. ARI's TAP service (`https://gaia.ari.uni-heidelberg.de/tap`) serves `gaiadr3.gaia_source` and `gaiadr3.dr2_neighbourhood` without an account, so it is the configured fallback (`configs/catalogs.toml`). This comparison checks whether the two services give the same answers for the queries GÖLGE makes.

## Sample

The 100 stars of the Phase 1b pilot selection, using their TIC v8.2 Gaia DR2 identifiers. Both services were sent the same ADQL:
- `dr2_neighbourhood` rows for the DR2 identifiers;
- `gaia_source` rows for the best DR3 match of each;
- the TAP_SCHEMA column metadata of both tables.

## Results

| Check | Result |
|---|---|
| `dr2_neighbourhood` rows | 105 at both, for 100 DR2 sources (5 sources have two DR3 candidates) |
| `dr2_source_id`, `angular_distance`, `magnitude_difference` | identical (maximum absolute difference 0) |
| Best DR3 match per DR2 source | identical for all 100 |
| `gaia_source` rows | 100 at both |
| `ra`, `dec`, `parallax`, `parallax_error`, `pmra`, `pmdec`, `phot_g_mean_mag`, `bp_rp`, `ruwe` | identical (maximum absolute difference 0, no null mismatches) |
| Column names of both tables | identical sets (no column present at only one service) |
| Units and UCDs of the 15 columns used | identical, except that ARI's UCD for `source_id` adds `meta.main` |
| Declared datatypes | named differently by each service, with the same widths: ESA `float`, `long`, `boolean`; ARI `real`, `bigint`, `smallint` |

One difference matters to code. `proper_motion_propagation` is a boolean at ESA and a 0/1 smallint at ARI. `golge.catalog.gaia.normalise_neighbours` converts it to boolean, so results do not depend on which archive answered. The fixture tests in `tests/unit/test_gaia.py` check this, and check that the two archives give the same matches and values.

## Availability during Phase 1b

The ESA archive returned HTTP 503 for the first matching attempt (19:45Z). It then answered the comparison queries (19:50Z). From about 19:55Z it returned 503 to every synchronous query, including a five-row query, while its VOSI availability endpoint reported "service is accepting queries".

During that period the pilot's DR3 matching was run through ARI (`golge match-gaia --endpoint gaia_ari`): 100 of 100 matched. ESA answered again by about 20:17Z. The matching was then repeated through ESA, the configured primary, with the same result: 100 of 100 matched, 5 with two candidates. The selection records which archive served each match (`gaia_endpoint`).

## Conclusion

For the queries GÖLGE makes, ARI Heidelberg returns the same Gaia DR3 content as the ESA archive, with one type difference that the code normalises. Switching `[gaia].endpoint` in `configs/catalogs.toml` to `gaia_ari` is safe for the 25 November to 2 December closure and for any other ESA outage.
