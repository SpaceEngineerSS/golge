# Contributing

All work follows [CONVENTIONS.md](CONVENTIONS.md). Read it before changing anything.

## Setup

```
uv sync
uv sync --project envs/triceratops
uv run pre-commit install
```

Downloaded data goes to the directory named by `GOLGE_DATA_DIR`, or to the platform user cache directory when it is unset. Set it to a local path outside the repository and outside any synced folder.

## Checks

```
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest
uv run python scripts/smoke_numpy2.py
```

Tests that need the network are marked `network`; tests that run the isolated environment are marked `integration`. Both are skipped by default and run with `uv run pytest -m network` or `uv run pytest -m integration`.

## Workflow

Work proceeds one phase at a time. Each change lands as a small commit with an imperative-mood message. Architecture decisions are recorded in `docs/decisions/`.
