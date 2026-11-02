# 0002. Python 3.12 compatibility dependencies

- Status: Accepted
- Date: 2026-11-02
- Author: Mehmet Gümüş

## Context

CONVENTIONS.md requires an ADR for any dependency that is incompatible with the target Python. ADR 0001 also asks Phase 1 to show that the main stack works under numpy 2.

With the locked main environment (Python 3.12.15, numpy 2.5.4, Windows), the first import check gave:

- `batman-package` 2.5.3: `ModuleNotFoundError: No module named 'distutils'`. It comes from `batman/openmp.py`, line 2: `from distutils.ccompiler import new_compiler`. Python 3.12 removed `distutils` from the standard library (PEP 632).
- `juliet` 2.2.10: the same error, because juliet imports batman.
- `radvel` 1.6.7, a juliet dependency: `ModuleNotFoundError: No module named '_curses'`. It comes from `radvel/mcmc.py`, line 5: `import curses`. CPython on Windows ships no `_curses` extension.

Neither failure involves numpy. Every compiled extension in the stack imported under numpy 2.5.4, including celerite 0.4.3 and george 0.4.4.

## Decision

Add two dependencies to the main environment, instead of patching or forking either package:

- `setuptools` (84.2.1 at the time of locking). Its distutils compatibility layer provides `distutils` on Python 3.12, which lets batman import.
- `windows-curses` (2.4.2), on Windows only. It provides `_curses`, which lets radvel import.

The numpy 2 target stays. The numpy < 2 fallback described in ADR 0001 is not triggered by these failures.

## Consequences

- Both dependencies exist only to satisfy import-time statements in upstream code. Remove them when batman and radvel stop importing `distutils` and `curses` at module level.
- radvel's curses code is used only by its own MCMC progress display, which GÖLGE does not call.
- The smoke script (`scripts/smoke_numpy2.py`) imports both packages on every CI run, so a regression in either workaround shows up immediately.
