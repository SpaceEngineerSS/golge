# How the last 42 stars of gate fold 2 were fetched

These scripts wrap the unchanged `scripts/p4_fold2_colab_fetch.py run`. They ran on Google Colab on 28 December 2026, when `archive.stsci.edu` answered most requests with HTTP 503 or not at all. They are kept exactly as they ran, so lint, format and type checks leave this folder out. The reasons and the comparison of the AWS files with the archive's are in the amendment of 2026-12-28 of the [gate proposal](../../docs/reports/p4-gate-v2-proposal.md).

| Stars, in order of saving | Script | What was different |
|---|---|---|
| 1 to 291 | none (the committed script) | nothing |
| 292 to 304 | `aws_first_v2.py` | TGLC files from the AWS copy of MAST first, else `archive.stsci.edu`; waits of 5 to 60 s |
| 305 to 307 | `aws_first_v3.py` | as v2, and archive files asked for ahead, six at a time |
| 308 to 333 | `aws_first_v4.py` | as v3; MAST queries and AWS files asked for ahead too; failed requests tried again later |

`aws_first_v1.py` fetched no star: its comparison with the files already saved found fewer equal files than it asked for, and it stopped. `test_aws_first_v4.py` is the test of v4.
