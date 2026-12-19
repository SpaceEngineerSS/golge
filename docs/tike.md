# Running on TIKE

The campaigns of this survey, the vetting and the follow-up ran on TIKE, STScI's time-series JupyterHub at https://timeseries.science.stsci.edu, beside the MAST data. The development machine was a Windows workstation; TIKE ran the same code under Linux.

## Why TIKE

A campaign reads tens of thousands of light-curve files from MAST. On TIKE they come from the archive's own cloud copy, and the work no longer depends on one home connection and one desktop. The move is described in [reports/p3-tike-probe.md](reports/p3-tike-probe.md) and [reports/p3-linux-port.md](reports/p3-linux-port.md). The platform-equivalence check showed that Linux and Windows give the same search outputs ([reports/p3-platform-equivalence.md](reports/p3-platform-equivalence.md)).

## Permission

Before the long runs the operator asked the STScI MAST Archive Help Desk whether this use of TIKE is allowed.

- **The request (9 December 2026).** Runs of about 2,000 stars each, reading 10,000 to 30,000 light-curve files per run from the public S3 bucket, on up to 4 cores, for 3 to 8 hours, a few runs a week. The request also named TGLC light curves, which the survey did not use in the end.
- **The answer (14 December 2026, ticket INC0228902).** The workflow is permitted. Develop on small instances and deploy to larger ones when ready. Monitor the servers so that none keeps running after its jobs end, in addition to TIKE's own culler. The Medium server (4 cores) is appropriate. TIKE plans a credit model, so long-term compute may move to the Fornax science platform.

## How code reaches TIKE

There is no git checkout on TIKE. `scripts/make_kit.sh` writes `golge-code.tar.gz`, a `git archive` of one commit with an `ARCHIVE_COMMIT` file naming it; the scripts read the commit from that file, and so does the validation gate (an archive install hashes like a checkout of the same commit). `scripts/linux_install.sh` installs the locked environment. The operator's step-by-step notes for each kit, in Turkish, are in [tr/tike-talimat.md](tr/tike-talimat.md).

## What comes back

TIKE keeps the outputs. `scripts/tike_pack_back.sh` packs the small reports and tables for the development machine; `scripts/tike_pack_paper.sh` packs what the survey paper needs ([../paper/TIKE-FILES.md](../paper/TIKE-FILES.md)).

## Limits

A server stops about 30 minutes after the last browser activity, and a detached job does not survive it; there is no scheduler. A campaign is resumed with `scripts/p3_campaign_continue.sh <N>`, which starts whatever is neither running nor finished.
