"""What the cell of notebooks/tike_run.ipynb runs: campaigns of the queue, in the foreground.

The notebook holds one line that runs this file, so the notebook is never
edited: which campaigns to run is asked for when the cell runs. An empty
answer takes the list offered: the environment variable
``GOLGE_RUN_CAMPAIGNS`` when set, otherwise the next ``[queue] batch``
campaigns of ``[queue] series`` (``configs/exploratory.toml``) that are not
finished, so that an empty answer always continues where the queue stands.
The answer may be numbers and ranges: ``7-11``, ``7 8 9``, ``4``.

The campaigns run one after another as children of the kernel
(``scripts/p3_campaign_series.sh``), their logs printed as they are written.
Running the cell is the operator's start: it gives ``GOLGE_QUEUE_ENABLED=1``.
"""

import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

CODE = Path(__file__).resolve().parents[1]
NEWLINE = chr(10)
SHELL = "bash"


def parse(text: str) -> list[int]:
    """Return the campaign numbers of an answer such as ``7-11`` or ``7, 8 9``."""
    numbers: list[int] = []
    for word in re.split(r"[\s,;]+", text.strip()):
        if not word:
            continue
        match = re.fullmatch(r"(\d+)(?:-(\d+))?", word)
        if match is None:
            message = f"not a campaign number or a range: {word!r}"
            raise ValueError(message)
        first = int(match[1])
        last = int(match[2]) if match[2] else first
        if last < first:
            message = f"the range {word!r} runs backwards"
            raise ValueError(message)
        numbers.extend(n for n in range(first, last + 1) if n not in numbers)
    return numbers


def unfinished(campaigns: list[int]) -> list[int]:
    """Return the campaigns that are not finished, as the series runner judges it."""
    if not campaigns:
        return []
    command = [SHELL, str(CODE / "scripts" / "p3_campaign_series.sh"), "--unfinished"]
    run = subprocess.run(  # noqa: S603 - the project's own runner; it only reads
        [*command, *map(str, campaigns)], capture_output=True, text=True, check=False
    )
    if run.returncode != 0:
        return campaigns
    return [int(word) for word in run.stdout.split()]


def offered() -> str:
    """Return the list offered at the prompt: the next batch of unfinished campaigns."""
    given = os.environ.get("GOLGE_RUN_CAMPAIGNS", "").strip()
    if given:
        return given
    with (CODE / "configs" / "exploratory.toml").open("rb") as handle:
        queue = tomllib.load(handle).get("queue", {})
    series = [int(n) for n in queue.get("series", [])]
    batch = int(queue.get("batch", len(series) or 1))
    return " ".join(str(n) for n in unfinished(series)[:batch])


def main() -> int:
    """Ask for the campaigns, run them, and return the exit status of the series."""
    default = offered()
    if not default:
        sys.stdout.write(
            "every campaign of the queue is finished; give numbers to run others" + NEWLINE
        )
    answer = input(f"Campaigns{f' [{default}]' if default else ''}: ").strip() or default
    campaigns = parse(answer)
    if not campaigns:
        sys.stdout.write("no campaign given; nothing started" + NEWLINE)
        return 2
    command = [SHELL, str(CODE / "scripts" / "p3_campaign_series.sh"), *map(str, campaigns)]
    environment = {**os.environ, "GOLGE_QUEUE_ENABLED": "1"}
    run = subprocess.Popen(  # noqa: S603 - the project's own runner
        command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=environment
    )
    try:
        for line in run.stdout or ():
            sys.stdout.write(line)
            sys.stdout.flush()
    except KeyboardInterrupt:
        run.terminate()
        sys.stdout.write(
            "interrupted: the campaign that runs is being stopped; run the cell again to continue"
            + NEWLINE
        )
    status = run.wait()
    sys.stdout.write(f"campaigns {' '.join(map(str, campaigns))}: exit status {status}" + NEWLINE)
    return status


if __name__ == "__main__":
    main()
