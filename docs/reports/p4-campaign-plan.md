# Campaign plan from 21 on

**Label: exploratory, validation incomplete.** Approved by the author as a plan on 2026-12-20; nothing here has been run. The TIKE kit is built and installed only after gate fold 2 has passed. It plans the second stage of the survey: about 50,000 searched stars, under [pre-registration 2](../preregistration-2.md), after gate version 2 ([proposal](p4-gate-v2-proposal.md)).

**Note, 2026-12-29.** The text below is the plan as approved on 2026-12-20. Since then:
- Gate version 2 passed on fold 2 on 2026-12-28, with limits ([Part B](p4-gate-v2-proposal.md)). Its record carries over to these campaigns only under the rule of [ADR 0001](../decisions/0001-scope.md), amendment of 2026-12-28.
- The eight fields of section 2 are in `configs/exploratory.toml`, with `[queue] enabled = false`. Their values were checked against the queue file, and none overlaps an earlier campaign or another of the eight. No star has been drawn, so the data archive of the kit holds no selections of campaigns 21 to 28 yet (section 4).
- Where the campaigns run, on TIKE or on Google Colab, is decided after a small trial (decided the same day: Colab, section 6).
- The known-object tables were refreshed on 2026-12-29 (ExoFOP TOIs and CTOIs, NASA Exoplanet Archive, TESS EBs, Hawthorn et al. 2024). Stage 1 used the set of 2026-11-02, kept in `<data>/known-stage1-20261102/`.
- The retention step of section 3 is not built.

**Second note, 2026-12-29: campaigns 28 to 64.** The author's decision of this day, **made after the stage-1 triage of campaigns 21 to 27 had been read** ([the run](p4-campaign-21-27-run.md)), and committed before any data of campaign 28 on were read. The aim is as many stars as possible.
- **Campaign 28 is no longer a reserve; it runs.** All 36 remaining fields that pass the field rule ([field queue report](p3-campaign-queue-fields.md), "44 fields pass", places 9 to 44) become campaigns 29 to 64, 2,000 stars each, in the order of the queue. They were checked in that order against every earlier field, as the requeue script does: none overlaps, so none was skipped.
- **No field is picked or dropped by hand, and none because of a result.** The run stops early only for a technical reason, for a service that stays down, or when the compute budget ends. It then stops after a whole campaign, and a note here says which campaigns ran.
- **The survey's rate limit uses all campaigns that ran,** whatever they show, because the decision was made with the stage-1 triage of campaigns 21 to 27 known.
- **Places 29 to 44 (campaigns 49 to 64) lie inside the ecliptic band** (|β| < 20°), where asteroids and scattered light are more frequent. They run last and are also reported separately.
- The expected eligible stars per field are 2,066 to 2,871, or 3,322 in one; the report calls these upper estimates, so some fields may hold fewer than 2,000. A short field is searched with the stars it has.
- Where this note and sections 1, 2 and 5 differ, the note holds. Section 6 is rewritten for Colab.

**Third note, 2026-12-31: the rest of the fields, campaigns 65 to 108.** The author's decision of this day, **made after the triage and the first vetting verdicts of campaigns 21 to 64 had been read**, and committed before any light curve of these stars was read. Campaigns 28 to 36 and 38 to 64 were searched on 2026-12-29 and 2026-12-30 (72,000 stars; 86,000 with campaigns 21 to 27); campaign 37 waits for a file that is broken in the archive. No field of the ranking is left. The aim is unchanged: as many stars as possible.
- **Which stars.** The 44 fields hold 150,341 eligible stars, of which each campaign drew 2,000 at random. Of the 62,477 not drawn, 31,368 have since helped to build a cotrending basis or to test one, and stay held out as before, because a basis can remove part of the transit of a star it was built from. **The other 31,109 are searched, all of them; none is picked or dropped.**
- **How.** Campaign N + 44 has the field of campaign N. `scripts/p4_rest_select.py` takes its stars from the stored evaluation of campaign N, so no eligibility test is repeated or changed; it stands in for the step `explore-select`. Every later step, rule and threshold is unchanged. There is no campaign 81 (1,463 stars, which wait with campaign 37) and no campaign 82 (campaign 38 left no star), so **42 campaigns search 29,646 stars.**
- **Order and stop.** In the order of the numbers, with the same reasons to stop as in the second note. A note here says which campaigns ran.
- **The rate limit uses these campaigns too,** whatever they show, together with campaigns 21 to 64.
- **Known limitation.** Some of these campaigns are small (the smallest have fewer than 200 stars). A CCD-sector with fewer than `[bases] min_stars` = 100 campaign stars gets no new basis, and the test for events at the same time on other stars has fewer stars to compare with, so more false signals can pass the triage. The number of survivors per star is therefore not compared between the two groups.

**Fourth note, 2026-12-31: which campaigns ran, and the stars still left.** Written after the triage of campaigns 65 to 108 had been read.
- **Campaigns 65 to 80 and 83 to 108 were searched on 2026-12-31** with the code `a14e00a`: 29,645 of 29,646 stars. One star of campaign 100 (TIC 248781013) stops the search every time. The rounds of that campaign therefore ended as failed, and its first look and triage were run by hand on the other 795 stars. Campaign 107 (139 stars) has no promoted event, so there was nothing to triage. With stage 1 and campaigns 21 to 64 that makes **153,311 searched stars.**
- **Left: 3,464 stars**, behind two faults of the code: campaign 37 (2,000), the rest of its field (up to 1,463) and that one star. The author's decision of this day is to correct both faults under the addition of 2026-12-31 in [ADR 0001](../decisions/0001-scope.md) and, if its test passes, to search them all.
- **Campaign 81** is the rest of campaign 37's field, by the rule of the third note. It is selected after campaign 37's bases are built, so stars of those bases are held out and it may hold fewer than 1,463.
- Every rule and threshold is unchanged. The rate limit uses these campaigns too, whatever they show.
- **Done the same day (13:58 UTC), with the code `bd58a1d`:** the star of campaign 100, 1,998 of the 2,000 stars of campaign 37 (the light-curve files of two stayed incomplete) and all 1,463 of campaign 81. No star of campaign 81 had to be held out for the bases of 37. **All fields are searched: 156,637 stars** (37,666 in stage 1, 118,971 in campaigns 21 to 108). *Corrected on 2027-01-01: this line first said 156,773 and 119,107, which counted 2,000 stars for campaign 38; its field held 1,864. The numbers now come from the `search_status.parquet` files of the campaigns. No other result used the wrong count.*

## 1. How many campaigns

Stage 1 searched 37,666 stars in 19 campaigns (2,000 drawn per campaign; campaign 14's field held only 1,667 eligible stars). Reaching 50,000 needs about 12,334 more stars: **7 campaigns of 2,000 (21 to 27), plus one reserve (28)** in case a field comes out short, as campaign 14 did. That gives 51,666 with 7 full campaigns, or 53,666 with all 8.

## 2. Which fields

The fields come from the 44 that pass the field rule on the 15° × 7.5° grid (`p3_campaign_requeue_20261218_b.json`; [field queue report](p3-campaign-queue-fields.md)). None has been used. The rule's ranking (fewest no-basis decisions, most sectors; the ecliptic band |β| < 20° last) fixes the order. The plan takes the queue as ranked and does not pick by hand:

| Campaign | Queue place | RA, Dec | Radius (°) | β (°) | Sectors centre / ring | Expected eligible |
|---|---|---|---|---|---|---|
| 21 | 1 | 270, +37.5 | 2.5 | 60.9 | 7 / 9 | 2,794 |
| 22 | 2 | 165, +67.5 | 3.5 | 53.9 | 7 / 11 | 2,132 |
| 23 | 3 | 195, +60 | 4.0 | 57.8 | 7 / 10 | 2,276 |
| 24 | 4 | 135, +67.5 | 3.5 | 47.7 | 6 / 10 | 2,500 |
| 25 | 5 | 270, +22.5 | 2.0 | 45.9 | 5 / 6 | 2,505 |
| 26 | 6 | 255, +37.5 | 3.0 | 59.7 | 5 / 8 | 2,436 |
| 27 | 7 | 225, +30 | 4.0 | 44.6 | 5 / 6 | 2,340 |
| 28 (reserve) | 8 | 315, +22.5 | 2.0 | 37.7 | 4 / 5 | 3,376 |

All eight lie outside the ecliptic band, so none falls in the region where the triage's same-time and EB rules were hardest to apply.

**Caveats from the field report:**
- Fields 2, 3 and 4 exceed 8 sectors on their ring, and 2, 3, 4, 6 and 8 exceed a third of 30-minute CCD-sectors on it. The rule tests only the centre.
- These fields therefore cost more search time and more no-basis QLP sectors. Fields 22 to 24 will be the slowest.
- Field 22's expectation (2,132) is close to 2,000, so it could come out short.
- Before the kit is made, each field is checked against `earlier_campaigns` in order: each added campaign joins that list, so a later field that overlaps an earlier one of this plan is skipped and the next in the queue taken (the requeue script does this).

## 3. Run time and disk on TIKE

**Time.** From the chain logs of campaigns 12 to 20, after the fetch fix (`7c902a4`, `fd40e0f`), a campaign takes 2 to 4.5 h on the Medium server (4 vCPU, 15 GiB), most of it in search, which grows with the number of light-curve files. Campaigns 4 and 20, with 18,000 to 20,000 files, took 4.4 to 4.7 h.

Fields 21 to 24 have more sectors and more 30-minute data than most of stage 1, so the estimate is:
- **3.5 to 5 h each for 21 to 24;**
- **2.5 to 3.5 h each for 25 to 28.**
- **About 25 to 35 h in all,** in two sessions:
  - campaigns 21 to 25, about 17 to 22 h;
  - campaigns 26 to 28, about 8 to 11 h.

**Disk.** About 0.4 GB of tables per sector of 2,000 stars, plus 0.3 GB of search output and reports per campaign. With 5 to 11 sectors, that is about 2.5 to 5 GB per campaign and **20 to 35 GB for all eight**, plus the 20 GB cap of the raw cache.

**TIKE disk, checked by the author on 2026-12-20:** `quota -s` reports no per-user quota, and home is a shared network file system of 8.0 EB, 1 % used. So 20 to 35 GB fits. Because the disk is shared, each campaign's intermediate files are cleaned up after it, inside the golge data directory only. The retention step (drop the points tables of stars with no promoted TCE, about 90 % of the volume) is built for that purpose before the kit.

## 4. What changes in the kit

- **Code:** the rules of pre-registration 2 that act on TIKE are A1 (edge v2) and A3 (known objects).
  - Both are triage columns. The triage runs after the search, on the development machine, from the downloaded previews, so they do not change the search on TIKE.
  - A2, A4, A5 and A6 act in the triage and the vetting, also on the development machine.
  - The kit's search code is therefore the stage-1 search with only the gate fixes added. The configuration hash changes, because `exploratory.toml` gains campaigns 21 to 28 and the new rule values.
- **Data archive:**
  - the known-object tables are refreshed (ExoFOP, NASA Exoplanet Archive, TESS EBs), with dates recorded;
  - the selections of campaigns 21 to 28;
  - any new bases.
- **Config:** `[fields.campaign-21]` to `[fields.campaign-28]`, those numbers appended to `earlier_campaigns`, and `[queue] series = [21, …, 28]`, `batch = 5`.

## 5. Order

1. **Pre-registration 2:** the author approves the document; implement the rules; measure their costs on development data (Part B); adopt or fall back as it says; commit. *Development machine.*
2. **Gate version 2:** the author approves the proposal; restore the fixes; check them on fold 1; write the host-overlap count; commit; run fold 2 once; report. *Development machine.*
3. **Stage-2 configuration:** add campaigns 21 to 28; refresh the known-object tables; build the retention rule or confirm the quota; make the kit. *Development machine.*
4. **TIKE session 1:** campaigns 21 to 25.
5. **TIKE session 2:** campaigns 26 to 28.
6. **Triage, vetting and limit** under pre-registration 2, on the downloaded results; the paper's next version. *Development machine.*

Campaigns start only after step 2, whatever the gate's result: a failed gate keeps the label "exploratory", as now, but does not stop the survey.

## 6. Where the campaigns run: Google Colab

*Rewritten 2026-12-29. Campaign 21 was the trial, on Colab instead of TIKE; the TIKE steps that stood here are in this file's history (`df49066`).*

1. **A kit of the commit that holds the fields** (`scripts/make_kit.sh`), copied to Google Drive. `scripts/colab_campaigns/camp.sh` names the kit's folder, sha256 values and commit; they are changed for each kit.
2. **Install and check the machine:** `camp.sh setup`, then `camp.sh equiv`. No campaign starts on a machine that has not passed the platform check ([ADR 0001](../decisions/0001-scope.md), amendment of 2026-12-28, part d).
3. **Run:** `sup.sh 28 29 ...` in the order of the queue, with `camp.sh saver` beside it. A restarted machine continues from Drive (`camp.sh setup`, `camp.sh restore`); finished steps are skipped.
4. **Settings:** only values the carry-over rule names may differ from the repository's. They include `[mast] tic_box_budget_s` since the second addition of 2026-12-29.
5. **Triage and vetting,** also on Colab, where the light curves are: `scripts/p4_campaign_triage.sh <N>`, then `scripts/p4_vetting.sh <TIC>...`, under [pre-registration 2](../preregistration-2.md).

**Time.** Campaigns 21 to 27 took 6 h 16 min in all on 8 cores and 50 GB, overlapping: 54 min per campaign on average. At that rate 37 campaigns take about 33 h. Fields 29 to 64 have mostly fewer sectors, which shortens the search; a service that is down lengthens it.
