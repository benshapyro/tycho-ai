"""Running the brain eval's cases side by side (``tycho_eval.py --jobs``).

Each job is the eval itself in a process of its own, on every Nth case (``--shard k/N``),
so nothing a case touches is shared: its scratch fleet, settings, notes and history,
the look-ups' counters and the cost log are each job's own, exactly as in a run of one.
The first job starts alone and the rest wait for it to say it's ready (its look-ups
loaded and the brain's cache written), so files on disk the look-ups keep are written
once, and every other job reads the cache. Each job writes what it found to a JSON file
and its traces to a file of its own, and ``tycho_eval`` joins them in the cases' order.
"""

import asyncio
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

READY = "EVAL JOB READY"
"""What a job prints once its brain is warm, so the others start."""

ONE_JOB_ONLY = ("--adapter-check", "--jobs", "--shard", "--child-out", "--started")
"""Options the parent sets for each job itself; ``--jobs`` and the job's options take a value."""


def job_argv(
    argv: Sequence[str], k: int, n: int, out: Path, started: str, extra: Sequence[str]
) -> list[str]:
    """The eval's own arguments for job ``k`` of ``n``: the run's, less the options
    only the parent may give, plus the job's."""
    kept: list[str] = []
    skip = False
    for arg in argv:
        if skip:
            skip = False
            continue
        name = arg.split("=", 1)[0]
        if name in ONE_JOB_ONLY:
            skip = "=" not in arg and name != "--adapter-check"
            continue
        kept.append(arg)
    return [*kept, *extra, "--shard", f"{k}/{n}", "--child-out", str(out), "--started", started]


async def run_jobs(
    script: Path, argvs: Sequence[list[str]], outs: Sequence[Path]
) -> tuple[list[dict[str, Any]], str]:
    """Run each job, the first alone until it's ready. Returns what each wrote, in the
    jobs' order, and the first job's lines before it was ready (the run's header)."""

    async def start(argv: list[str]) -> asyncio.subprocess.Process:
        return await asyncio.create_subprocess_exec(
            sys.executable,
            str(script),
            *argv,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )

    first = await start(argvs[0])
    assert first.stdout is not None  # noqa: S101 - PIPE was asked for
    header: list[str] = []
    while line := (await first.stdout.readline()).decode("utf-8", "replace"):
        if line.strip() == READY:
            break
        header.append(line.rstrip("\r\n") + "\n")  # Windows' line ends, printed once
    rest = [await start(argv) for argv in argvs[1:]]
    results = await asyncio.gather(*(p.communicate() for p in [first, *rest]))
    for i, (process, (output, _)) in enumerate(zip([first, *rest], results, strict=True)):
        if process.returncode != 0:
            said = "".join(header) if i == 0 else ""
            said += output.decode("utf-8", "replace")
            raise SystemExit(f"Eval job {i} stopped ({process.returncode}):\n{said[-3000:]}")
    found = [json.loads(out.read_text("utf-8")) for out in outs]
    return found, "".join(header)
