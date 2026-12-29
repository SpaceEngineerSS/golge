# Notes on fetching many TESS light curves from MAST

What made our downloads fast or slow, with the numbers we measured. It was seen on 28 and 29 December 2026, from a Google Colab machine and on days when MAST was slow, mostly once per case. Measure again before relying on a number. Written with the help of an AI assistant; the scripts are in `scripts/colab_fold2_exam/`, `scripts/colab_fold2_aws/` and `scripts/colab_campaigns/`.

## Short version

1. Take HLSP files from the AWS Open Data copy, not from MAST. Check each file's ETag.
2. For large catalogue questions, use the TAP service's queue (`/async`), not a direct query (`/sync`).
3. Ask one question for many sectors, not one question per sector.
4. If one item hangs, go on with the others and come back to it.
5. For whole campaigns of stars, build a local index from the bulk download scripts, several scripts at once, with short waits between tries.
6. Before using a shortcut, compare it with MAST's own answer on a sample. Fix the limits of that comparison first.

## 1. Which stars were observed in a field: use the TAP queue

The question: all QLP observations of some sectors within 2 deg of a position. The table is `dbo.obspointing`, at `https://mast.stsci.edu/vo-tap/api/v0.1/caom`.

| Way of asking | Time |
|---|---|
| MAST portal, 19 to 31 small cones for one sector | 75 to 140 s per cone, about 40 min per CCD-sector in all |
| TAP `/sync`, the field in boxes | often HTTP 504 after 60 s; smaller boxes and repeats did not reliably help |
| TAP `/async`, a field with 4 sectors in one query | 40 s, 35,504 rows |
| TAP `/async`, a field with 11 sectors in one query | 55 s, 19,295 rows |

- MAST cuts a direct query off after 60 s. A queued one is not cut off: send it with `PHASE=RUN`, read `<job>/phase` until it says `COMPLETED`, then read `<job>/results/result`.
- The queue is not always fast. Four other fields sent at the same time had no answer after 10 minutes, so keep working on the fields you have.
- The queue cuts an answer at 100,000 rows. One field asked for 10 sectors at once came back with exactly that number.
- When whole fields hung in the queue (no answer after 30 minutes), boxes of 1 deg, also sent to the queue, answered in 10 to 30 s each.
- Many direct queries at once made things worse. We sent up to six and got almost nothing back.
- `sequence_number IN (a, b, c)` took 5 s where `sequence_number = a` took 29 s for the same box. Asking for three sectors and dropping two can be faster than asking for one.
- The answer always carried an `OVERFLOW` status, also when it was complete. Do not trust the status; compare the number of rows with a separate `COUNT(*)`.
- To reproduce a portal cone search from these rows, keep every star whose footprint circle (`s_region`, radius about 0.0011 deg) touches the cone, and sort by `objID`. The rows, their order and their values were then the same as the stored portal answers in every tile we compared.

## 2. Which file belongs to an observation: read the AWS listing

Asking MAST for the product list of 200 observations took 30 s to several minutes, and some requests timed out after 300 s. For QLP the directory follows from the TIC ID and the sector:

`mast/hlsp/qlp/s{sector:04d}/{tic[0:4]}/{tic[4:8]}/{tic[8:12]}/{tic[12:16]}/` in the bucket `stpubdata`, with the TIC ID padded to 16 digits.

List that directory and take the one `_llc.fits` file. If there is not exactly one, ask MAST. In eight sectors, 100 observations each, the lists were the same as MAST's.

## 3. The files themselves: AWS first, MAST as fallback

- 200 QLP files took about 20 s with 8 connections.
- The TGLC files we compared were byte-identical where AWS had them (314 the same, 0 different). 112 were not on AWS (sectors 53, 54 and 55), so the fallback is needed.

## 4. Do not let one slow item stop the rest

- Ask for the next stars' lists and files while the current star is being processed.
- When a request fails, put it at the end of the queue and go on. Our last 26 stars took about 10 minutes this way; before, single stars had held everything up for hours.
- Waits of 5 to 60 s between tries were enough. Ours had been 30 s to 20 min.
- Save every finished piece at once, so a restart loses nothing. On Colab we copy what changed in the last 10 minutes to Google Drive as one archive: single small files are slow to write there.

## 5. Thousands of stars: a local index from the bulk scripts (29 December)

MAST's pages for QLP and TESS-SPOC (`archive.stsci.edu/hlsp/qlp`, `/hlsp/tess-spoc`) link one bulk download script per sector. A script has one line per light curve, with the TIC ID in the file name and the full address. Turned into a table once, it answers "which files does this star have" for any number of stars without asking MAST again. One sector holds up to 1.9 million QLP light curves.

- **The fault we met:** `archive.stsci.edu` answered HTTP 503 to about half of our requests (3 of 6 in a small test), in a normal browser too. A refusal took 31 s to arrive; a good answer mostly came in under a second.
- **What was slow:** one script after the other, six byte ranges each, with a wait after every failure that started at 30 s and doubled. After about 10 minutes, 3 of 18 scripts were done.
- **What helped:** a second process that fetched five scripts at a time and waited only 3 to 12 s between tries. The other 15 were done in about 7 minutes, 1.5 to 5 minutes each. With random refusals, many short tries win over few long ones. Five at once was enough; more would only load a server that is already struggling.
- **How it stayed safe:** the helper used the project's own functions, worked in its own folder, and moved a table into place only when it was whole. The main program was not stopped or changed. It found the finished tables at its next step.
- **After that, MAST was hardly needed:** the light curves came from the AWS copy, about 100 stars per minute over 9 sectors, QLP and TESS-SPOC together.
- Build the tables of the next fields while the current one is being fetched or searched.

**The star catalogue is a separate service, and it can fail on its own.** On 29 December MAST's TIC box query (a range in RA, Dec and magnitude) timed out, and for about half an hour every TIC query failed. Reading a field from small cones of 0.4 deg instead, fetched ahead of the campaign by three processes, avoided the wait. Three cones were compared with the ones the main program had fetched and were byte-identical (`scripts/colab_campaigns/tiles.py`). A box and a circle are not quite the same field, though: in two of six fields our box missed stars at the edge that the cones held, 3 and 1.

## 6. Moving a computation to another machine

- Line endings: a hash of a CSV file made on Windows (CR LF) differs on Linux (LF). Fix the line ending explicitly before hashing.
- `max(set(x), key=x.count)` can choose a different value at a tie in every new Python process, because the order of a set of strings changes. Sort first.
- Nested-sampling fits do not repeat exactly on another machine, even with the same seed. Compare the difference between machines with the difference between two seeds on one machine. In 17 fits, 4 (24 %) moved by more than 0.2 sigma between machines, and 24 % of the pairs did so between seeds on one machine. Our limit of 0.2 sigma was therefore too strict for this sampler setting (400 live points), and we should have measured that before setting it.

## What did not work

Cutting the area into ever smaller boxes for direct queries, short timeouts with quick repeats, more parallel direct queries, and a `CONTAINS(POINT, CIRCLE)` direct query. They cost us about 40 minutes. We should have looked for the 60 s limit and the queue first.
