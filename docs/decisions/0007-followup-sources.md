# 0007. Follow-up sources: a pointing tool, a PRF reader and four archives

- Status: Proposed (for the operator)
- Date: 2026-12-19
- Author: Mehmet Gümüş

## Context

The follow-up of one vetted single event (`docs/reports/p3-vetting.md`, Part D) needs three things the project did not have. First, the sectors TESS will observe. Second, a pixel response model to split a dip between two stars 0.67 pixel apart. Third, ground and space archive light curves. CONVENTIONS asks for established, maintained libraries, an ADR for any reimplementation, and only public sources without accounts or keys. All facts below were checked on 2026-12-19.

## Decision

- **`tess-point` 0.9.5.post1** (PyPI, MIT licence, released 2026-09-10; pure Python on numpy, astropy and scipy) is added to the dependencies and the lockfile. It is the TESS mission's pointing tool and holds the pointings of Sectors 1 to 134. Sector dates are read at run time from HEASARC's sector table with the existing parser (`scripts/record_sector_table.py`). `configs/tess_sectors.toml` keeps only finished sectors and is not rewritten: campaign selection reads it.
- **The SPOC PRF models are read by our own code** (`src/golge/followup/prf.py`), following the MAST README of `missions/tess/models/prf_fitsfiles`: supersampled images, bilinear interpolation between grid models. The maintained reader `lkprf` 1.2.0 requires numpy < 2, and this project runs numpy 2.5.
- **ASAS-SN through its documented HTTP API (Sky Patrol V3), not a client library.** The Sky Patrol V2 service and its `skypatrol` client were retired on 2026-12-01. The client is GPL-3; the project took no new GPL dependency for a service it can reach over HTTP. (Note of 2026-12-19: the project is MIT since then, and two earlier dependencies, batman-package and leo-vetter, are GPL-3.0 and installed separately; NOTICE.) The V3 HTTP API answers anonymous requests (cone search, light curves, Gaia DR4 epoch photometry); its daily allowance for anonymous use is far above one star.
- **SuperWASP** from its public DR1 archive at CERIT. **ZTF** from IRSA's light-curve API. **Gaia DR3 epoch photometry** through `astroquery.gaia` DataLink, as ESA documents. **ATLAS forced photometry is not used:** it requires registration and sign-in.

## Consequences

- One new dependency, pinned in `uv.lock`. `scripts/linux_install.sh` installs it with the rest (`uv sync --frozen`).
- The PRF reader carries its own unit tests (synthetic models) and is accurate to the README's 1 to 5 % between grid points. A wrong pixel-coordinate convention would show as a large fitted shift, which is reported.
- Endpoints are recorded in `configs/endpoints.toml` with the page each came from. A service that does not answer is named in the output and the step goes on without it.
