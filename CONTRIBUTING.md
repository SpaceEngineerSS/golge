# Contributing

Thank you for looking at GÖLGE. Every change follows [CONVENTIONS.md](CONVENTIONS.md); read it before changing anything. The rules that matter most:

- No threshold or rule of the search or the triage changes after results are seen. A new rule is pre-registered first, in a report committed before the data it judges are read ([docs/preregistrations.md](docs/preregistrations.md)).
- No detection is called a planet. The stages are signal, TCE, candidate and vetted candidate.
- Every threshold lives in `configs/` with its source or rationale. Every endpoint URL lives in `configs/endpoints.toml`, taken from the service's own documentation.
- Unit tests never touch the network and use synthetic data or the recorded fixtures.

## Set up

Python 3.12 and [uv](https://docs.astral.sh/uv/) are required.

```bash
git clone https://github.com/SpaceEngineerSS/golge.git
cd golge
uv sync --frozen
uv run pre-commit install
```

Data goes to `GOLGE_DATA_DIR`, or to the platform user cache directory when it is unset. Put it outside the repository and outside any synced folder.

## Run the checks

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest
```

The commit hook runs the same checks plus a guard against data, caches and secrets (`scripts/check_repository_files.py`). Tests that need the network are marked `network`, those that use the separate TRICERATOPS environment `integration`; both are skipped by default (`uv run pytest -m network`).

## Propose a change

1. Open an issue first for anything beyond a small fix, so the approach can be agreed.
2. Work on a branch. Make small commits with imperative-mood messages.
3. Open a pull request using the template: what changed, why, and how it was tested. CI runs lint, type checks and the unit tests on Ubuntu and Windows.
4. Record an architecture decision as an ADR in `docs/decisions/`.

## AI assistance

The code, the analysis scripts and much of the documentation of this repository were written with AI tools. The author reviewed every change, checked every result, figure and reference, and takes full responsibility for the content. Contributions written with AI tools are welcome on the same terms: you must understand, test and stand behind what you submit.
