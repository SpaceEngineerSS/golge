import logging
from pathlib import Path

import pytest

from golge.paths import ENV_VAR, DataDirError, find_repo_roots, resolve_data_dir


@pytest.fixture
def layout(tmp_path: Path) -> dict[str, Path]:
    home = tmp_path / "home"
    repo = tmp_path / "work" / "repo"
    for directory in (home / "Desktop", home / "OneDrive", repo / "src", tmp_path / "data"):
        directory.mkdir(parents=True)
    (repo / "CONVENTIONS.md").write_text("", encoding="utf-8")
    (repo / "pyproject.toml").write_text("", encoding="utf-8")
    return {
        "home": home,
        "repo": repo,
        "default": tmp_path / "cache" / "golge",
        "data": tmp_path / "data",
    }


def _resolve(env: dict[str, str], layout: dict[str, Path]) -> Path:
    return resolve_data_dir(
        env,
        default=layout["default"],
        repo_roots=[layout["repo"]],
        desktop_dirs=[layout["home"] / "Desktop"],
    )


def test_env_set_is_used(layout: dict[str, Path]) -> None:
    assert _resolve({ENV_VAR: str(layout["data"])}, layout) == layout["data"].resolve()


def test_env_unset_falls_back_to_default(layout: dict[str, Path]) -> None:
    assert _resolve({}, layout) == layout["default"].resolve()


def test_empty_env_value_falls_back_to_default(layout: dict[str, Path]) -> None:
    assert _resolve({ENV_VAR: "  "}, layout) == layout["default"].resolve()


def test_onedrive_env_path_warns(layout: dict[str, Path], caplog: pytest.LogCaptureFixture) -> None:
    target = layout["home"] / "OneDrive" / "golge"
    env = {ENV_VAR: str(target), "OneDrive": str(layout["home"] / "OneDrive")}
    with caplog.at_level(logging.WARNING, logger="golge.paths"):
        path = _resolve(env, layout)
    assert path == target.resolve()
    assert "OneDrive" in caplog.text
    assert str(target.resolve()) in caplog.text


def test_onedrive_named_component_warns_without_env(
    layout: dict[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    target = layout["home"] / "OneDrive - Example" / "golge"
    with caplog.at_level(logging.WARNING, logger="golge.paths"):
        _resolve({ENV_VAR: str(target)}, layout)
    assert "OneDrive" in caplog.text


def test_desktop_path_warns(layout: dict[str, Path], caplog: pytest.LogCaptureFixture) -> None:
    target = layout["home"] / "Desktop" / "golge-data"
    with caplog.at_level(logging.WARNING, logger="golge.paths"):
        path = _resolve({ENV_VAR: str(target)}, layout)
    assert path == target.resolve()
    assert "Desktop" in caplog.text
    assert str(target.resolve()) in caplog.text


def test_plain_path_does_not_warn(
    layout: dict[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="golge.paths"):
        _resolve({ENV_VAR: str(layout["data"])}, layout)
    assert caplog.text == ""


def test_path_inside_repo_is_refused(layout: dict[str, Path]) -> None:
    target = layout["repo"] / "data"
    with pytest.raises(DataDirError) as excinfo:
        _resolve({ENV_VAR: str(target)}, layout)
    assert excinfo.value.path == target.resolve()
    assert str(target.resolve()) in str(excinfo.value)


def test_repo_root_found_from_nested_path(layout: dict[str, Path]) -> None:
    assert find_repo_roots([layout["repo"] / "src"]) == [layout["repo"].resolve()]


def test_no_repo_root_outside_repo(layout: dict[str, Path]) -> None:
    assert find_repo_roots([layout["data"]]) == []
