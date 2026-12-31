"""Tests of the gate record's carry-over rule (ADR 0001, amendment of 2026-12-28)."""

import json
import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest
from typer.testing import CliRunner

from golge import cli
from golge.config import load_config
from golge.validation import carryover, gate

FOLD = "f" * 64
OLD = [f"campaign-{n}" for n in range(1, 21)]
FIELD = '[fields.{name}]\nra = {ra}\ndec = 37.5\nradius_deg = 2.5\nring = 8\nflag = ""\n'
CLI_TEXT = '''"""Commands."""

LIMIT = 1


@app.command("export-candidates")
def export_candidates_command() -> None:
    """Export."""
    print(LIMIT)


def other() -> int:
    return LIMIT
'''
FILES = {
    "configs/search.toml": "# threshold\n[single]\nsnr_threshold = 11.2\nseason = 60\n",
    "configs/validation.toml": f'[folds]\nfold_sha256 = ["a", "b", "{FOLD}"]\n[gate]\nlevel = 0.8\n',
    "configs/runtime.toml": (
        "[campaign]\nworkers = 2\nmast_min_interval_s = 1.0\n[disk]\nraw_budget_gb = 20.0\n"
        "[mast]\ntic_box_budget_s = 900.0\ntic_cone_tile_deg = 0.4\n"
    ),
    "configs/exploratory.toml": (
        f"[field_rule]\nmin_seasons = 2\nearlier_campaigns = {json.dumps(OLD)}\n"
        "[queue]\nenabled = false\nseries = [19, 20]\nbatch = 5\nmin_free_disk_gb = 25\n"
        + "".join(FIELD.format(name=n, ra=60.0) for n in OLD)
    ),
    "src/golge/cli.py": CLI_TEXT,
    "src/golge/search.py": "THRESHOLD = 1\n",
    "uv.lock": "version = 1\n",
}
NEW = [f"campaign-{n}" for n in range(21, 29)]


class Copy:
    """A small repository whose first state is the baseline of a gate record."""

    def __init__(self, root: Path, baseline: dict[str, str]) -> None:
        self.repo, self.record = root / "repo", root / "gate_record.json"
        self.baseline = dict(baseline)
        self.write_record(passed=True)

    def write_record(self, *, passed: bool) -> None:
        state = {"config_hash": "c", **self.baseline}
        gate.write_record(self.record, state, 2, 3, {"passed": passed})

    def edit(self, name: str, old: str, new: str) -> None:
        path = self.repo / name
        text = path.read_text(encoding="utf-8")
        assert text.count(old) == 1
        path.write_text(text.replace(old, new), encoding="utf-8", newline="\n")

    def add(self, name: str, text: str) -> None:
        with (self.repo / name).open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(text)

    def add_campaigns(self) -> None:
        name = "configs/exploratory.toml"
        self.edit(name, json.dumps(OLD), json.dumps(OLD + NEW))
        self.edit(name, "series = [19, 20]", "series = [21, 22, 23, 24, 25, 26, 27, 28]")
        self.add(name, "".join(FIELD.format(name=n, ra=270.0) for n in NEW))

    def check(self) -> list[carryover.Finding]:
        return carryover.carry_over(self.record, self.repo, self.baseline)


@pytest.fixture(scope="module")
def template(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict[str, str]]:
    """Return the repository in its baseline state, made once; every test copies it."""
    repo = tmp_path_factory.mktemp("carryover") / "repo"
    for name, text in FILES.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    git = shutil.which("git")
    assert git is not None
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run([git, "init", "-q", str(repo)], check=True, env=env)  # noqa: S603 - fixed
    trees = {f"{folder}_tree": gate.tree_hash(repo, folder) for folder in ("src", "configs")}
    lock = subprocess.run(  # noqa: S603 - fixed
        [git, "hash-object", "uv.lock"], cwd=repo, env=env, check=True, capture_output=True
    )
    return repo, {**trees, "fold_sha256": FOLD, "uv_lock": lock.stdout.decode().strip()}


@pytest.fixture
def copy(tmp_path: Path, template: tuple[Path, dict[str, str]]) -> Copy:
    shutil.copytree(template[0], tmp_path / "repo")
    return Copy(tmp_path, template[1])


def test_the_unchanged_state_carries_over(copy: Copy) -> None:
    assert copy.check() == []


def test_a_changed_comment_is_no_difference(copy: Copy) -> None:
    copy.edit("configs/search.toml", "# threshold", "# the single-event threshold")
    assert copy.check() == []


def test_adding_campaigns_21_to_28_carries_over(copy: Copy) -> None:
    copy.add_campaigns()
    findings = copy.check()
    assert carryover.holds(findings)
    # Five keys for each of eight fields, the earlier campaigns and the series.
    assert len(findings) == 42


@pytest.mark.parametrize(
    ("name", "old", "new"),
    [
        ("configs/exploratory.toml", "enabled = false", "enabled = true"),
        ("configs/exploratory.toml", "batch = 5", "batch = 3"),
        ("configs/runtime.toml", "workers = 2", "workers = 4"),
        ("configs/runtime.toml", "mast_min_interval_s = 1.0", "mast_min_interval_s = 0.5"),
        ("configs/runtime.toml", "tic_box_budget_s = 900.0", "tic_box_budget_s = 1.0"),
        ("src/golge/cli.py", "    print(LIMIT)", "    print(LIMIT + 1)"),
    ],
)
def test_what_the_rule_allows(copy: Copy, name: str, old: str, new: str) -> None:
    copy.edit(name, old, new)
    findings = copy.check()
    assert len(findings) == 1
    assert carryover.holds(findings)


def test_the_module_of_the_check_itself_is_allowed(copy: Copy) -> None:
    path = copy.repo / "src" / carryover.THIS_MODULE
    path.parent.mkdir(parents=True)
    path.write_text("NEW = 1\n", encoding="utf-8")
    findings = copy.check()
    assert [f.where for f in findings] == [f"src/{carryover.THIS_MODULE}"]
    assert carryover.holds(findings)


EXPLORATORY = "configs/exploratory.toml"
FIRST_FIELD = "[fields.campaign-1]\nra = 60.0"
REFUSED: dict[str, Callable[[Copy], None]] = {
    "a threshold in search.toml": lambda c: c.edit("configs/search.toml", "11.2", "11.1"),
    "a value of another type": lambda c: c.edit("configs/search.toml", "= 60", "= 60.0"),
    "a value added to search.toml": lambda c: c.add("configs/search.toml", "extra = 1\n"),
    "a value in validation.toml": lambda c: c.edit("configs/validation.toml", "0.8", "0.7"),
    "a field of an earlier campaign": lambda c: c.edit(
        EXPLORATORY, FIRST_FIELD, FIRST_FIELD.replace("60.0", "61.0")
    ),
    "a removed earlier campaign": lambda c: c.edit(EXPLORATORY, '"campaign-3", ', ""),
    "a new name not at the end": lambda c: c.edit(
        EXPLORATORY, '"campaign-3", ', '"campaign-31", "campaign-3", '
    ),
    "an unknown key in a new field": lambda c: c.add(
        EXPLORATORY, FIELD.format(name="campaign-21", ra=270.0) + "stars = 3000\n"
    ),
    "a field table that is not a new campaign": lambda c: c.add(
        EXPLORATORY, FIELD.format(name="campaign-021", ra=270.0)
    ),
    "another value of the queue": lambda c: c.edit(
        EXPLORATORY, "min_free_disk_gb = 25", "min_free_disk_gb = 5"
    ),
    "another value of the field rule": lambda c: c.edit(
        EXPLORATORY, "min_seasons = 2", "min_seasons = 1"
    ),
    "the disk budget in runtime.toml": lambda c: c.edit("configs/runtime.toml", "20.0", "40.0"),
    "the size of the TIC cones": lambda c: c.edit(
        "configs/runtime.toml", "tic_cone_tile_deg = 0.4", "tic_cone_tile_deg = 0.2"
    ),
    "a removed worker count": lambda c: c.edit("configs/runtime.toml", "workers = 2\n", ""),
    "a file that is not TOML": lambda c: c.add("configs/search.toml", "= broken\n"),
    "a new configuration file": lambda c: (
        (c.repo / "configs/new.toml").write_text("a = 1\n") and None
    ),
    "a removed configuration file": lambda c: (c.repo / "configs/search.toml").unlink(),
    "a changed src file": lambda c: c.edit("src/golge/search.py", "= 1", "= 2"),
    "a second new module": lambda c: (c.repo / "src/golge/new.py").write_text("A = 1\n") and None,
    "cli.py outside the command": lambda c: c.edit("src/golge/cli.py", "LIMIT = 1", "LIMIT = 2"),
    "the command's signature": lambda c: c.edit(
        "src/golge/cli.py", "export_candidates_command()", "export_candidates_command(x: int)"
    ),
    "a changed uv.lock": lambda c: c.edit("uv.lock", "version = 1", "version = 2"),
    "a missing uv.lock": lambda c: (c.repo / "uv.lock").unlink(),
    "a failed record": lambda c: c.write_record(passed=False),
    "a missing record": lambda c: c.record.unlink(),
}


@pytest.mark.parametrize("change", REFUSED.values(), ids=REFUSED.keys())
def test_what_the_rule_refuses(copy: Copy, change: Callable[[Copy], None]) -> None:
    # The campaigns alone carry over (tested above), so the change is what refuses.
    copy.add_campaigns()
    change(copy)
    assert not carryover.holds(copy.check())


@pytest.mark.parametrize(("change", "what"), [("edit", "file changed"), ("unlink", "missing")])
def test_only_the_lock_file_is_reported_when_it_differs(copy: Copy, change: str, what: str) -> None:
    lock = copy.repo / "uv.lock"
    if change == "edit":
        copy.add("uv.lock", "extra = 1\n")
    else:
        lock.unlink()
    (finding,) = copy.check()
    assert (finding.where, finding.what, finding.allowed) == ("uv.lock", what, False)


def test_the_lock_file_of_the_rule_is_the_tested_one() -> None:
    assert carryover.BASELINE["uv_lock"] == "23150d6b30237211e29648d707b74b756b7cce2f"


def test_a_baseline_that_cannot_be_read_refuses(copy: Copy) -> None:
    copy.baseline["src_tree"] = "0" * 40
    copy.write_record(passed=True)
    (finding,) = copy.check()
    assert not finding.allowed
    assert "ls-tree" in finding.reason


def test_a_record_of_another_state_refuses(copy: Copy) -> None:
    other = {**copy.baseline, "fold_sha256": "e" * 64}
    assert not carryover.holds(carryover.carry_over(copy.record, copy.repo, other))


def test_a_changed_fold_hash_refuses(copy: Copy) -> None:
    copy.baseline["fold_sha256"] = "e" * 64
    copy.write_record(passed=True)
    assert "the fold hash differs" in str(copy.check()[-1])


def _export(data: Path, monkeypatch: pytest.MonkeyPatch, state: dict[str, str]) -> tuple[int, str]:
    monkeypatch.setenv("GOLGE_DATA_DIR", str(data))
    root = cli._gate_root()  # noqa: SLF001 - where gate-report writes the record
    root.mkdir(parents=True, exist_ok=True)
    gate.write_record(root / "gate_record.json", state, 2, 3, {"passed": True})
    result = CliRunner().invoke(cli.app, ["export-candidates"])
    return result.exit_code, result.output


def test_the_export_says_which_check_held(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GOLGE_DATA_DIR", str(tmp_path))
    digest = cli._validation_digest(cli._gate_root(), "observed")  # noqa: SLF001
    fold_sha = str(load_config("validation")["folds"]["fold_sha256"][2])
    current = gate.state(Path(cli.__file__).resolve().parents[2], digest, fold_sha)
    code, text = _export(tmp_path, monkeypatch, current)
    assert code == 0
    assert "exact state" in text

    other = {**current, "src_tree": "0" * 40}
    allowed = carryover.Finding("configs/x.toml", "a", allowed=True, reason="new campaign")
    monkeypatch.setattr(carryover, "carry_over", lambda *_: [allowed])
    code, text = _export(tmp_path, monkeypatch, other)
    assert code == 0
    assert "carries over" in text

    refused = carryover.Finding("configs/x.toml", "a", allowed=False, reason="a threshold")
    monkeypatch.setattr(carryover, "carry_over", lambda *_: [allowed, refused])
    code, text = _export(tmp_path, monkeypatch, other)
    assert code == 3
    assert "refusing to export" in text
    assert "a threshold" in text


def test_the_corrections_of_31_december_are_the_only_other_change_of_the_code() -> None:
    root = Path(__file__).resolve().parents[2]
    found = carryover._source(root, carryover.BASELINE["src_tree"])  # noqa: SLF001 - part b of the rule
    assert {f.where for f in found if "correction" in f.reason} == {
        "src/golge/cli.py",
        "src/golge/search/periodic.py",
    }
    assert carryover.holds(found)


def test_a_change_beside_a_correction_is_refused() -> None:
    path = "golge/search/periodic.py"
    old = "".join(before for before, _ in carryover.CORRECTIONS[path])
    new = carryover._corrected(old, carryover.CORRECTIONS[path])  # noqa: SLF001 - the comparison itself
    assert new is not None
    assert "isfinite" in new
    assert carryover._corrected(old + old, carryover.CORRECTIONS[path]) is None  # noqa: SLF001 - the text must occur once
