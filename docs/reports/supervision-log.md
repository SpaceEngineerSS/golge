# Supervision log: ADR 0005 confirm chain

Operator away from 2026-11-14; checks every 2 hours. Times UTC. Chain log:
`%LOCALAPPDATA%\golge\Cache\runs\p3_confirm.log`.

- 2026-11-14T10:55Z Check: no chain or golge process alive; newest tile 10:08:28Z; no FAILED line in the log. No reboot (last boot 03:00Z); at 10:09:54Z Windows installed and reconfigured a service, consistent with an application update that restarted the session's process tree. The chain had been started with `Start-Process` from inside that tree and was killed with it.
- 2026-11-14T10:56Z Action: relaunched through WMI (`Win32_Process.Create`); the chain's parent is now `WmiPrvSE.exe`, outside the session, so a session or app restart no longer stops it. Chain start 10:56:27Z (repo 22c806b): preflight ok (90 keys), c00 and c00b skipped, stale `cotrend/run.lock` moved aside, c01 resumed at 181 tiles (+12 since 09:56Z before the stop). Same code and configuration; nothing pre-registered touched.
- 2026-11-14T11:07Z Verified after relaunch: tiles 181 -> 193 in 10.8 min (newest 11:07:00Z), golge workers 19516 and 15888 at Idle priority, no failure line.
- 2026-11-14T11:10Z Parallel work on branch `p3-gate` (worktree `golge-gate`): `37f575f` mypy --strict now covers `scripts/` (32 errors fixed); `fdf840b` background-coincidence flag on TCEs (vetting only, TCE schema 5). Not merged: merges wait for the chain.
