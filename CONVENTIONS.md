# GÖLGE conventions

These rules bind every change to this repository. When a rule conflicts with convenience, the rule wins. This file changes only on the author's explicit instruction, in a dedicated commit.

## Identity

- The project name is GÖLGE; the code identifier is `golge`.
- The name has one source: the `[project]` table in `pyproject.toml`. Everything else, including the web atlas, reads it from exported package metadata. Never type the name as a literal elsewhere in code.
- Mehmet Gümüş (https://github.com/SpaceEngineerSS, spacegumus@gmail.com) is the sole author in `pyproject.toml`, `LICENSE`, `CITATION.cff`, `.zenodo.json`, the README, the documentation, the paper and the web footer.
- No co-author lines or attribution trailers in code, comments, metadata or commits.
- AI assistance is disclosed plainly in `README.md`, `CONTRIBUTING.md` and the paper. Tool names appear nowhere else: not in code, comments or commit messages.
- License: MIT, "Copyright (c) 2026 Mehmet Gümüş". Third-party software licences and data terms are listed in `NOTICE`.

## Scope

- Search TESS FFI light curves for long-period (P > 20 d) single transits and cross-year duo-transits.
- The search sample is FFI-only stars with 10 <= Tmag <= 16 and a multi-year baseline. Every target must be FFI-only.
- An FFI-only star has never had a 2-min or 20-s target in any sector. Check this at selection time and record the query date.
- The novelty axes are: Tmag 13.5 to 16; K and M dwarfs; baselines that Hawthorn et al. (2024) did not use; stars outside prior search samples. Report a target as new territory only if it falls on at least one novelty axis.
- Never duplicate SPOC 2-min searches. No radial-velocity work. No full-sky brute-force searches. Campaigns cover 10k to 50k stars on one workstation.
- Scope decisions live in `docs/decisions/0001-scope.md`.

## Vocabulary

- Detection stages, in order: signal, TCE, candidate, vetted candidate. Use exactly these terms.
- Never label one of our detections a planet. Generic scientific usage (planet occurrence, transiting planet search) and proper names or titles of others' work are allowed.
- Outputs of the anomaly module are anomalies, never candidates.
- Never claim confirmation or statistical validation of our detections. Report FPP and NFPP as metrics.

## Scientific integrity

- Never fabricate data.
- Synthetic data exists only in tests and in injection-recovery. Every data structure that holds it carries `synthetic=True`. Every plot that shows it says "synthetic".
- Export no candidate until the validation gate defined in `configs/validation.toml` passes on the current code and configuration. Enforce this in the export path.
- Call nothing new until the novelty cross-match returns no match and the match date is recorded. The cross-match covers ExoFOP TOIs, ExoFOP CTOIs, the NASA Exoplanet Archive, the TESS EB catalog and the configured literature catalogs.
- The software prepares CTOI dossiers. Submission to ExoFOP-TESS is done by hand by the author and is never automated.
- When a requirement is scientifically wrong, outdated or ambiguous, raise it explicitly with evidence. Never work around it silently.

## Provenance and uncertainty

- Every measured physical quantity carries its uncertainty.
- Every reported value carries its provenance: data product, sector(s), product version, photometry method and retrieval UTC date.
- Detection statistics with no natural uncertainty (SDE, SNR, flags, counts) carry their definition and provenance instead.
- QLP light curves from Sector 94 on use TGLC photometry. Never count them and TGLC light curves as independent confirmations.

## Configuration

- Every threshold and tunable parameter lives in a versioned TOML file under `configs/`, annotated with its source paper or a written rationale.
- No tunable or empirical numbers in code; they live in `configs/`. Definitional constants (for example the BTJD zero point 2457000, or unit conversions) are named module-level constants with a source comment. Physical constants come from astropy.
- Every run records the hash of the configuration it used.

## Data access and storage

- Use only public, free sources that need no API keys.
- Take endpoint URLs from each service's official documentation and keep them in `configs/endpoints.toml`. Never write a URL from memory.
- A failed request raises an error that names the URL and the HTTP status.
- All catalog access goes through the versioned `CatalogRelease` adapter. Switching a catalog release is a configuration change, not a code change.
- Verify date-dependent facts (release dates, mission status, package versions) when you use them, and record the date checked.
- Verify every citation against at least one authoritative record: the Crossref DOI record, the publisher page, arXiv, or NASA ADS. Record which one was used. Tag anything unverified as UNVERIFIED. Never invent a reference.
- Downloaded data and caches live in `GOLGE_DATA_DIR`, or in the platform user cache directory when it is unset.
- Refuse a data path inside the repository. Warn when a data path is under Desktop or a OneDrive-synced folder.
- Never commit data products, FITS files or caches.

## Architecture

- Science core: the Python package `src/golge`.
- Results are stored in Parquet and queried with DuckDB. The command line uses typer.
- Campaigns are resumable and run in a process pool, with one log per target. Workers are top-level picklable functions, so they run under the spawn start method.
- Web atlas: SvelteKit with TypeScript and the static adapter, deployed to GitHub Pages. No server and no paid services. It reads exported static data only.
- TRICERATOPS runs in a separate uv environment under `envs/triceratops/`, called through a subprocess bridge with a versioned file schema. No other package gets its own environment without an ADR.

## Code

- Python 3.12, managed with uv, built with hatchling. Pin dependency versions in the lockfile.
- Prefer established, maintained libraries. Justify any reimplementation in an ADR.
- Record in an ADR any dependency that is unmaintained or incompatible with the target Python.
- Run ruff with the strict ruleset and ruff-format, and mypy --strict on `src/`. Both must be clean before every commit.
- Gate every commit on the real exit codes of ruff, mypy and pytest; never pipe test output through commands that hide the exit status.
- Test with pytest, and use hypothesis where a property matters.
- Unit tests never touch the network; they use recorded fixtures. Mark network tests and skip them by default.
- CI runs lint, type checks and unit tests on ubuntu-latest and windows-latest, on pull requests and on manual runs only.
- Library code logs through the standard `logging` module and never prints.
- Keep modules small and focused. No speculative abstraction, no dead code, no unused parameters.
- At module boundaries, physical quantities are astropy Quantities or carry a unit suffix: `period_days`, `depth_ppm`, `duration_hours`.

## Comments and docstrings

- Write Numpy-style docstrings on the public API only.
- A comment states a reason the code cannot show: a physical assumption, a citation or a quirk of a data product. Never restate what the code does.
- No banner comments, decorative separators or emoji anywhere in the repository.

## Git

- Make small commits with imperative-mood messages, written like a careful engineer's.
- Commits carry only the author's identity; no attribution trailers of any kind.
- Never change the configured git identity.
- Never push to any remote unless the author instructs it in that session.
- Never rewrite published history: no force-push, rebase or amend of pushed commits.
- Within an approved phase, commit in small steps; the phase report lists the commits.

## Design language

These rules apply to the web atlas, the documentation site and every figure. Build no UI until `docs/design/LANGUAGE.md` exists and the author has approved it.

- The concept is an observatory logbook meeting a photographic plate archive. The data is the hero; decoration is minimal.
- Banned:
  - purple, blue or teal gradients; neon glows; glassmorphism; frosted blur panels;
  - card grids built from icon, title and blurb;
  - pill buttons as the default; uniform large border radii;
  - the typefaces Inter, Space Grotesk and Poppins;
  - floating particles, generic starfield backgrounds, rendered 3D globes;
  - sparkle icons; marketing language about automation or "smart" features; hero sections with vague slogans;
  - stock illustrations and emoji;
  - motion that exists only for decoration;
  - any templated, interchangeable look.
- Colour:
  - Every colour is a design token defined as a CSS variable.
  - Light mode is off-white paper and ink black.
  - Dark mode is a warm, deep grey-brown darkroom palette, not pure black.
  - There is one accent, a hydrogen-alpha red, reserved for signals and transits.
- Typography:
  - Headings use a scholarly serif and body text a highly readable sans.
  - Every number is set in a monospace with tabular figures.
  - The final choices and their rationale go in `LANGUAGE.md`.
- Layout: a narrow editorial grid, margin notes, an article-like flow, dense tables set well, generous whitespace around figures, and numbered plate-style captions.
- Use motion only where it explains something. Always respect `prefers-reduced-motion`.
- Accessibility: WCAG AA contrast, full keyboard navigation, and alt text derived from the data.
- Figures use the project matplotlib style and only our own real data. No stock images and no default library look.
- Fonts are self-hosted from the repository with their licences included; only licences that permit redistribution (for example SIL OFL) are allowed. No third-party font CDNs.
- Third-party imagery in the atlas (sky survey cutouts) carries the acknowledgment its provider requires.
- The interface is bilingual, in English and Turkish.

## Working protocol

- Work one phase at a time, following the approved plan.
- End each phase with a report:
  - files changed;
  - test, lint and type-check results;
  - real outputs (row counts, samples, figures);
  - problems and how they were handled;
  - open questions.

  Then wait for the author's approval.
- Record architecture decisions as ADRs in `docs/decisions/`, each with context, decision and consequences.
- Documentation is in English. Operator notes in Turkish live under `docs/tr/`; reports a script writes for the operator may be in Turkish.
