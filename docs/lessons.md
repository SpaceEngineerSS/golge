# Lessons for the next pre-registration

Weaknesses of the rules that results have shown. They are recorded here and
**not** changed in the rules already in force: a rule changes only through a
new pre-registration, committed before the data it judges are read
([preregistrations.md](preregistrations.md)). Each entry says what showed it,
what the weakness is, and what a rule for it would have to decide.

## 2026-12-20: events at short gaps inside an orbit (triage edge rule)

**Shown by.** TIC 284992028 (campaign 17), which the vetting rules keep as a
candidate after T6 was run again (`docs/reports/p3-review-2026-12-19.md`;
paper, Section 6). Its event at BTJD 3266.59 begins about 50 minutes after the
end of a 0.21-d gap in Sector 72; the star varies by about 5 % with a 3.31-d
period, and the search's detrending turns the rise after the gap into a dip
of about 6 ppt in both products.

**Weakness.** The edge rule (`configs/exploratory.toml [triage.edge]`) removes
an event within `edge_days` (0.45 d) plus half its duration of the start or
end of a stretch of data, but it ends a stretch only at a gap longer than
`gap_days` (0.5 d, the masks' orbit gap). Sectors from the second extended
mission on have shorter gaps every few days (0.21 d in Sector 72, at BTJD
3266.35, 3273.00 and 3279.33). The triage measured this event 4.4 d from an
edge; it lies 0.035 d after such a gap, and meets the same edge of the
detrending window as an event at an orbit's end.

**A rule would have to fix.** What counts as a gap (a step between cadences
longer than some multiple of the cadence or of the event's duration, rather
than a fixed 0.5 d); the distance
from it, in days or in event durations, inside which an event is removed or
flagged; and whether a star's variability amplitude enters.

## 2026-12-20: T3 fits without data before ingress or after egress

**Shown by.** The same star. T3 fitted the TESS-SPOC flux within ±4 durations
of the event, but the gap left data only from 0.03 d before the mid-time on.
With no flux before ingress the fit laid a deep transit over the whole window
and let its quadratic baseline follow the rise: duration 0.25 to 1.42 d and
radius 0.64 to 5.7 R_Jup (68 %). T3 passed because the 2.5th percentile of the
radius, 0.08 R_Jup, lies below the 2 R_Jup limit, not because the fit
constrained the companion. The TCE's 1.25-h duration needs an impact parameter
above 1 at the star's TIC density for every period from 1 to 3000 d.

**Weakness.** T3 (`golge.vetting.shape`, `scripts/p3_vetting.py fit_data`)
does not check that its window holds flux on both sides of the event, and a
PASS on the radius's lower percentile does not require the fit to constrain
the radius at all.

**A rule would have to fix.** The least out-of-event coverage on each side
(cadences, or a share of the window) below which T3 is inconclusive; and
whether a PASS also needs the radius posterior to be narrower than some width
or the fitted duration to agree with the TCE's.

## 2026-12-20: T3 passes on the lower radius percentile alone

**Shown by.** The third review of the survey paper, reading TIC 284992028 and
TIC 171516986 together. T3 passes when the 2.5th percentile of the companion's
radius is below 2 R_Jup. The wider the posterior, the lower that percentile:
an unconstrained fit (TIC 284992028, radius 0.64 to 5.7 R_Jup at 68 %) passes
more easily than a well-measured one of the same median.

**Weakness.** The rule rewards a poorly constrained fit. Its pass says that a
planet-sized companion is allowed, not that the data favour one.

**A rule would have to fix.** That a PASS also needs a constrained posterior:
for example an upper bound on the width of the radius's 95 % interval, or on
its ratio to the median, below which the fit counts as constraining; wider
posteriors give INCONCLUSIVE.

## 2026-12-20: T6 depends on a live SIMBAD query

**Shown by.** TIC 284992028. In the first vetting run SIMBAD did not answer,
T6 was inconclusive and the verdict was "TCE, vetting inconclusive"; run again
with SIMBAD answering, T6 passed and the star became a candidate. Nothing about
the star changed between the runs, only the service's availability. The fourth
review of the survey paper raised it.

**Weakness.** T6 queries SIMBAD (and the other catalogues) at the time it
runs, so a verdict can depend on when the vetting was run and on what the
catalogue held that day, and a run cannot be repeated exactly.

**A rule would have to fix.** Either an archived snapshot of the catalogues
(SIMBAD, VSX, the TESS eclipsing-binary catalogue) taken before the vetting,
with its date and checksum recorded, against which T6 judges; or a fail-closed
retry rule: how many retries over how long, and that a test whose service
still does not answer is recorded as not run, with the verdict withheld until
it is run, rather than decided by the other tests.

## 2026-12-20: the repeating rule removes a three-transit candidate

**Shown by.** TIC 207363637 (campaign 7), CTOI 207363637.01 (Salinas et al. 2025,
doi:10.1093/mnras/staf347). The search found three single events on it, at BTJD
1922.92, 2687.50 and 3382.61, 8.0 to 8.3 ppt deep; their separations, 764.58
and 695.11 d, are in the ratio 11 : 10 and give a period of 69.509 d (or an
integer fraction of it), the three pairings agreeing to 0.004 d. The period is
derived from the event times and not validated; the CTOI entry, as read on
2026-11-02, lists none. Its TCEs were set aside as a known object, but the
repeating rule would have set them too: the star has three events. Raised by
the final checks of the survey paper before its second Zenodo version.

**Weakness.** The repeating rule treats any star with three or more events as
a likely variable or eclipsing binary. A long-period planet that transits three
times in a star's data meets that rule, and the rate limit, which counts such a
star as not found, inherits the blind spot.

**A rule would have to fix.** A candidate class for three (or more) events of
consistent depth and duration whose separations share a period within a stated
tolerance, kept apart from variables; and a limit that counts those stars as
found.
