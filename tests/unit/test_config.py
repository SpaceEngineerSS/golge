import re
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from golge.config import config_files, config_hash, hash_mapping, load_toml

_values = st.one_of(
    st.integers(),
    st.text(),
    st.booleans(),
    st.floats(allow_nan=False, allow_infinity=False),
)
_mappings = st.dictionaries(st.text(min_size=1), _values, max_size=8)


@given(_mappings)
def test_hash_ignores_key_order(mapping: dict[str, Any]) -> None:
    reordered = dict(reversed(list(mapping.items())))
    assert hash_mapping(mapping) == hash_mapping(reordered)


@given(_mappings, _mappings)
def test_hash_distinguishes_different_content(a: dict[str, Any], b: dict[str, Any]) -> None:
    if a != b:
        assert hash_mapping(a) != hash_mapping(b)


def test_hash_ignores_comments_and_formatting(tmp_path: Path) -> None:
    first = tmp_path / "a" / "search.toml"
    second = tmp_path / "b" / "search.toml"
    first.parent.mkdir()
    second.parent.mkdir()
    first.write_text("x = 1\ny = 'two'\n", encoding="utf-8")
    second.write_text("# comment\ny   =   'two'\n\nx = 1\n", encoding="utf-8")
    assert config_hash([first]) == config_hash([second])


def test_hash_depends_on_file_name(tmp_path: Path) -> None:
    first = tmp_path / "a.toml"
    second = tmp_path / "b.toml"
    first.write_text("x = 1\n", encoding="utf-8")
    second.write_text("x = 1\n", encoding="utf-8")
    assert config_hash([first]) != config_hash([second])


def test_empty_set_has_defined_hash() -> None:
    assert config_hash([]) == hash_mapping({})


def test_duplicate_names_are_rejected(tmp_path: Path) -> None:
    first = tmp_path / "a" / "same.toml"
    second = tmp_path / "b" / "same.toml"
    for path in (first, second):
        path.parent.mkdir()
        path.write_text("x = 1\n", encoding="utf-8")
    with pytest.raises(ValueError, match=re.escape("same.toml")):
        config_hash([first, second])


def test_load_toml_and_listing(tmp_path: Path) -> None:
    (tmp_path / "b.toml").write_text("k = 2\n", encoding="utf-8")
    (tmp_path / "a.toml").write_text("k = 1\n", encoding="utf-8")
    (tmp_path / "notes.txt").write_text("ignored", encoding="utf-8")
    files = config_files(tmp_path)
    assert [p.name for p in files] == ["a.toml", "b.toml"]
    assert load_toml(files[0]) == {"k": 1}


def test_missing_config_dir_lists_nothing(tmp_path: Path) -> None:
    assert config_files(tmp_path / "absent") == []
