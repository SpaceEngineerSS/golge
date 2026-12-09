"""Write a file whole or not at all.

A step that is resumed decides what is done from the files that exist: a
star is fetched when its segments table exists, a CCD-sector is decided when
its summary or its basis exists. A process stopped in the middle of a write
(a JupyterHub server shut down for idleness, 2026-12-09) would leave a
truncated file under the final name, and the resumed step would take it for
finished work. ``replacing`` writes to ``<name>.partial`` in the same
directory and renames it over the final name when the writer has finished;
the rename is atomic on one file system. A partial file left by a stopped
process matches none of the patterns the steps read (they end in the file
type) and is overwritten by the next attempt.
"""

import contextlib
from collections.abc import Iterator
from pathlib import Path

PARTIAL_SUFFIX = ".partial"


@contextlib.contextmanager
def replacing(path: Path) -> Iterator[Path]:
    """Yield the partial path to write; rename it to ``path`` when the block ends well."""
    partial = path.with_name(path.name + PARTIAL_SUFFIX)
    try:
        yield partial
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    partial.replace(path)


def write_text(path: Path, text: str) -> None:
    """Write ``text`` (UTF-8) to ``path`` whole or not at all."""
    with replacing(path) as partial:
        partial.write_text(text, encoding="utf-8")
