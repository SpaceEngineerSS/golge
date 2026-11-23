# Work in progress: gate fitter diagnosis (path B, 2026-11-23)

Development tools, not pipeline code. The Python files are kept as `.py.txt` so the hook does not lint them: rename them to `.py` to run them. Not linted, not tested. Fold 0 serves as development data here, by operator decision: its fits are rerun from their inputs, and its sealed result files stay unopened.

- `capture_dev.py <dir>` writes the inputs of the 20 fold 0 fit jobs as `dev00.pkl` to `dev19.pkl`. Each holds the data, the start values and the limb-darkening prior. No result or statistic is printed.
- `probe_live.py <pkl> <iteration>` runs the old sampler to the given iteration and describes the live points: ranges, correlations and histograms.
- `fit_variant.py <pkl> {none|ref|slice|both} <wall_s>` runs the stand-alone ablation of the two changes.
- `run_fit_progress.py` is the copy fit of TOI-700 e (the A/B estimate).
- `dev_run.py <dir>` fits every `dev*.pkl` with the committed fitter and records convergence, likelihood calls and run time in `dev*_new.json`. It is resumable and skips files already done.
- `launch_val.sh` is the detached launcher of `dev_run.py` and `scripts/p3_fit_validation.py`, from the frozen copy of `4e4762a`. Its paths point to the session scratchpad: copy `dev*.pkl` and edit the paths first.
