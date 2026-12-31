"""Whether the gate record of fold 2 carries over to a later state of the repository.

The rule is the amendment of 2026-12-28 in docs/decisions/0001-scope.md, with
its additions of 2026-12-29 and 2026-12-31. The baseline is the state in the gate record, and
the ``uv.lock`` that run was installed from. ``configs/`` is compared by parsed
value and ``src/`` by file, each with the baseline's git tree, and every
difference is listed with the reason why it is allowed or refused. The record
carries over only if nothing is refused; a baseline that cannot be read
refuses. ``golge.validation.gate.require_gate`` is separate and stays strict.

Not visible here, and so not checked: part d of the rule (every machine that
searches a new campaign first passes scripts/p3_platform_equivalence.py, and
installs with ``uv sync --frozen``). ``scripts/`` is not compared: the gate
tested the search and the fits, not triage and vetting.
"""

import ast
import json
import os
import re
import shutil
import subprocess
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from golge.validation import gate

BASELINE: Mapping[str, str] = {
    "src_tree": "5b7424bb990944cfb6d237af719665a817710590",
    "configs_tree": "58d86d5d9ee915af6e03673b8fdc38f808ae3575",
    "fold_sha256": "f92d25f3032d9eb16f8efe23ddbb797397d366d78aaa4567a430c1503d2bcd0a",
    "uv_lock": "23150d6b30237211e29648d707b74b756b7cce2f",
}
# What the gate record itself holds; it does not hold the lock file.
RECORDED = ("src_tree", "configs_tree", "fold_sha256")
NEW_CAMPAIGN = re.compile(r"campaign-(2[1-9]|[3-9]\d|[1-9]\d{2,})")
QUEUE_KEYS = frozenset({"enabled", "series", "batch"})
RUNTIME_KEYS = frozenset(
    {
        # workers
        ("tglc_lists", "workers"),
        ("campaign", "workers"),
        ("campaign", "night_mode", "workers"),
        ("campaign", "night_mode", "max_workers"),
        # threads
        ("cotrend", "lookup_threads"),
        ("cotrend", "aws_threads"),
        ("cotrend", "tile_threads"),
        ("process", "blas_threads"),
        # timeouts
        ("triceratops_bridge", "ping_timeout_s"),
        ("http", "timeout_s"),
        ("mast", "connect_timeout_s"),
        ("mast", "read_timeout_s"),
        # waits
        ("http", "retry_pause_s"),
        ("network", "transient_budget_s"),
        ("network", "first_pause_s"),
        ("network", "max_pause_s"),
        ("campaign", "mast_min_interval_s"),
        ("campaign", "manifest_open_wait_s"),
        ("mast", "slot_poll_s"),
        ("mast", "tic_box_budget_s"),
    }
)
THIS_MODULE = "golge/validation/carryover.py"
CLI, COMMAND = "golge/cli.py", "export_candidates_command"
# The corrections of the addition of 2026-12-31, by file: each text of the
# baseline (it must occur once) and what stands there now. Nothing beside them.
CORRECTIONS: Mapping[str, Sequence[tuple[str, str]]] = {
    "golge/search/periodic.py": (
        (
            """            show_progress_bar=False,
        )
""",
            """            show_progress_bar=False,
        )
    # No transit fitted at any period (ADR 0001, addition of 2026-12-31).
    if not np.isfinite(result.distinct_transit_count):
        return None
""",
        ),
    ),
    CLI: (
        (
            """@app.command("explore-bases")
""",
            """# QLP files that are short at MAST and in the AWS copy, so never whole (ADR 0001,
# addition of 2026-12-31): no candidates for a cotrending basis.
UNREADABLE_QLP_FILES = ("hlsp_qlp_tess_ffi_s0057-0000000352319869_tess_v01_llc.fits",)


def _readable(rows: pd.DataFrame) -> pd.DataFrame:
    \"\"\"Return index rows (``url``) without the files the archive holds only in part.\"\"\"
    names = rows["url"].astype(str).str.rsplit("/", n=1).str[-1]
    return rows[~names.isin(UNREADABLE_QLP_FILES)]


@app.command("explore-bases")
""",
        ),
        (
            """        rows = bulk_index.lookup("QLP", [key[0]], [int(t) for t in tic["ID"]])
        rows = rows[~rows["tic_id"].astype(int).isin(exclude)]
""",
            """        rows = bulk_index.lookup("QLP", [key[0]], [int(t) for t in tic["ID"]])
        rows = _readable(rows[~rows["tic_id"].astype(int).isin(exclude)])
""",
        ),
    ),
}

type Key = tuple[str, ...]


class _Missing:
    def __repr__(self) -> str:
        return "(absent)"


MISSING = _Missing()


@dataclass(frozen=True, slots=True)
class Finding:
    """One difference from the baseline, and why it is allowed or refused."""

    where: str
    what: str
    allowed: bool
    reason: str

    def __str__(self) -> str:
        """Return the finding as one line."""
        return (
            f"{'allowed' if self.allowed else 'REFUSED'}  {self.where}: {self.what} ({self.reason})"
        )


def holds(findings: Sequence[Finding]) -> bool:
    """Return whether the record carries over: nothing is refused."""
    return all(f.allowed for f in findings)


def carry_over(
    record_path: Path, repo: Path, baseline: Mapping[str, str] = BASELINE
) -> list[Finding]:
    """Return every difference between ``repo`` as it is on disk and the baseline.

    An empty list means the same record, configuration and code. The files are
    not compared when the record itself is refused.
    """
    try:
        findings = _record(record_path, baseline)
        if holds(findings):
            findings += _configs(repo, baseline["configs_tree"])
            findings += _source(repo, baseline["src_tree"])
            findings += _lock(repo, baseline["uv_lock"])
        if holds(findings):
            findings += _fold(record_path, repo)
    except gate.GateError as error:
        return [Finding("baseline", "not compared", allowed=False, reason=str(error))]
    return findings


def _record(path: Path, baseline: Mapping[str, str]) -> list[Finding]:
    """Return what is wrong with the gate record itself."""
    if not path.is_file():
        return [Finding("gate record", str(path), allowed=False, reason="no such file")]
    record = json.loads(path.read_text(encoding="utf-8"))
    if record.get("passed") is not True:
        return [Finding("gate record", "passed", allowed=False, reason="the gate did not pass")]
    state = record.get("state", {})
    return [
        Finding("gate record", key, allowed=False, reason="not the record the rule was written for")
        for key in RECORDED
        if state.get(key) != baseline[key]
    ]


def _fold(path: Path, repo: Path) -> list[Finding]:
    """Return a finding when the record's fold hash is not the configured one."""
    record = json.loads(path.read_text(encoding="utf-8"))
    text = (repo / "configs" / "validation.toml").read_text(encoding="utf-8")
    frozen = tomllib.loads(text)["folds"]["fold_sha256"]
    if frozen[int(record["fold"])] == record["state"]["fold_sha256"]:
        return []
    return [Finding("gate record", "fold_sha256", allowed=False, reason="the fold hash differs")]


def _lock(repo: Path, blob: str) -> list[Finding]:
    """Return a finding when ``uv.lock`` is not the file of the gate run (part e of the rule)."""
    if not (repo / "uv.lock").is_file():
        return [
            Finding("uv.lock", "missing", allowed=False, reason="the library versions are fixed")
        ]
    if _git(repo, "hash-object", "uv.lock").decode("ascii").strip() == blob:
        return []
    return [
        Finding("uv.lock", "file changed", allowed=False, reason="the library versions are fixed")
    ]


def _git(repo: Path, *arguments: str) -> bytes:
    """Return the output of a git command that reads ``repo``'s objects."""
    git = shutil.which("git")
    if git is None:
        msg = "git not found"
        raise gate.GateError(msg)
    # A pre-commit hook exports GIT_DIR and GIT_INDEX_FILE; drop them, as gate.tree_hash does.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    done = subprocess.run(  # noqa: S603 - fixed git arguments
        [git, *arguments], cwd=repo, env=env, check=False, capture_output=True
    )
    if done.returncode != 0:
        detail = done.stderr.decode("utf-8", "replace").strip()[:200]
        msg = f"git {' '.join(arguments)} failed in {repo}: {detail}"
        raise gate.GateError(msg)
    return done.stdout


def _files(repo: Path, tree: str) -> dict[str, tuple[str, str]]:
    """Return (mode, blob) by path for a git tree."""
    out = {}
    for entry in _git(repo, "ls-tree", "-r", "-z", "--full-tree", tree).split(b"\0"):
        if entry:
            meta, path = entry.decode("utf-8").split("\t", 1)
            mode, _, blob = meta.split(" ")
            out[path] = (mode, blob)
    return out


def _changed(repo: Path, folder: str, tree: str) -> list[tuple[str, str | None, str | None]]:
    """Return (path, baseline text, current text) of every file that differs.

    A text is None where the file does not exist. A file whose mode alone
    changed is listed too.
    """
    current = gate.tree_hash(repo, folder)
    old, new = _files(repo, tree), _files(repo, current)
    return [
        (path, _text(repo, old.get(path)), _text(repo, new.get(path)))
        for path in sorted(old.keys() | new.keys())
        if old.get(path) != new.get(path)
    ]


def _text(repo: Path, entry: tuple[str, str] | None) -> str | None:
    return None if entry is None else _git(repo, "cat-file", "blob", entry[1]).decode("utf-8")


def _configs(repo: Path, tree: str) -> list[Finding]:
    """Compare ``configs/`` with the baseline by parsed value (part a of the rule)."""
    findings = []
    for name, old, new in _changed(repo, "configs", tree):
        where = f"configs/{name}"
        if old is None or new is None:
            what = "file added" if old is None else "file removed"
            findings.append(Finding(where, what, allowed=False, reason="the files are fixed"))
            continue
        try:
            before, after = tomllib.loads(old), tomllib.loads(new)
        except tomllib.TOMLDecodeError as error:
            findings.append(Finding(where, "not readable", allowed=False, reason=str(error)))
            continue
        findings += _values(name, before, after)
    return findings


def _values(name: str, before: Mapping[str, Any], after: Mapping[str, Any]) -> list[Finding]:
    """Return a finding for every value that differs between two parsed files."""
    old, new = _leaves(before), _leaves(after)
    field_keys = {k for table in before.get("fields", {}).values() for k in table}
    findings = []
    for key in sorted(old.keys() | new.keys()):
        was, now = old.get(key, MISSING), new.get(key, MISSING)
        if _same(was, now):
            continue
        reason = _why_allowed(name, key, was, now, field_keys)
        what = f"{'.'.join(key)}: {_short(was)} -> {_short(now)}"
        findings.append(
            Finding(
                f"configs/{name}",
                what,
                allowed=reason is not None,
                reason=reason or "not a value that may differ",
            )
        )
    return findings


def _leaves(table: Mapping[str, Any], prefix: Key = ()) -> dict[Key, Any]:
    """Return every value of nested tables by its key path; an empty table is a value."""
    out: dict[Key, Any] = {}
    for key, value in table.items():
        if isinstance(value, dict) and value:
            out |= _leaves(value, (*prefix, key))
        else:
            out[*prefix, key] = value
    return out


def _same(a: object, b: object) -> bool:
    """Return whether two parsed values are equal and of the same type (1, 1.0, true differ)."""
    if type(a) is not type(b):
        return False
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(map(_same, a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    return a == b


def _short(value: object, limit: int = 60) -> str:
    text = repr(value)
    return text if len(text) <= limit else f"{text[: limit // 2]} ... {text[-limit // 2 :]}"


def _why_allowed(name: str, key: Key, was: object, now: object, field_keys: set[str]) -> str | None:
    """Return why the rule allows a changed value, or None."""
    if name == "runtime.toml":
        numbers = all(isinstance(v, int | float) and not isinstance(v, bool) for v in (was, now))
        return (
            "worker count, thread count, timeout or wait"
            if key in RUNTIME_KEYS and numbers
            else None
        )
    if name != "exploratory.toml":
        return None
    match key:
        case ("fields", campaign, field) if NEW_CAMPAIGN.fullmatch(campaign):
            return "field of a new campaign" if was is MISSING and field in field_keys else None
        case ("field_rule", "earlier_campaigns"):
            return "new campaigns appended" if _appended(was, now) else None
        case ("queue", field) if field in QUEUE_KEYS:
            return "queue" if type(was) is type(now) else None
    return None


def _appended(was: object, now: object) -> bool:
    """Return whether ``now`` is ``was`` with new campaign names after it, each once."""
    if not isinstance(was, list) or not isinstance(now, list) or now[: len(was)] != was:
        return False
    added = now[len(was) :]
    return len(set(map(str, now))) == len(now) and all(
        isinstance(n, str) and NEW_CAMPAIGN.fullmatch(n) for n in added
    )


def _source(repo: Path, tree: str) -> list[Finding]:
    """Compare ``src/`` with the baseline by file (part b of the rule)."""
    findings = []
    for path, old, new in _changed(repo, "src", tree):
        what = "file added" if old is None else "file removed" if new is None else "file changed"
        reason = None
        if path == THIS_MODULE and new is not None:
            reason = "the module of this check"
        elif path == CLI and old is not None and new is not None and _only_command(old, new):
            reason = f"only the body of {COMMAND} differs"
        elif path in CORRECTIONS and old is not None and new is not None:
            corrected = _corrected(old, CORRECTIONS[path])
            if corrected == new:
                reason = "the correction of 2026-12-31"
            elif corrected is not None and path == CLI and _only_command(corrected, new):
                reason = f"the correction of 2026-12-31 and the body of {COMMAND}"
        findings.append(
            Finding(
                f"src/{path}",
                what,
                allowed=reason is not None,
                reason=reason or "the code is not the code the gate tested",
            )
        )
    return findings


def _corrected(text: str, changes: Sequence[tuple[str, str]]) -> str | None:
    """Return a baseline file with its corrections, None when a text does not occur once."""
    for old, new in changes:
        if text.count(old) != 1:
            return None
        text = text.replace(old, new)
    return text


def _only_command(old: str, new: str) -> bool:
    """Return whether two versions of cli.py are the same outside the export command's body."""
    before, after = _outside(old), _outside(new)
    return before is not None and before == after and old != new


def _outside(text: str) -> tuple[list[str], list[str]] | None:
    """Return the lines before and after the export command's body, or None if it is not clear."""
    try:
        module = ast.parse(text)
    except SyntaxError:
        return None
    found = [n for n in module.body if isinstance(n, ast.FunctionDef) and n.name == COMMAND]
    if len(found) != 1 or found[0].end_lineno is None:
        return None
    first = found[0].body[0]
    lines = text.split("\n")
    # The body must begin on a line of its own, or the signature would escape the comparison.
    if lines[first.lineno - 1][: first.col_offset].strip():
        return None
    return lines[: first.lineno - 1], lines[found[0].end_lineno :]
