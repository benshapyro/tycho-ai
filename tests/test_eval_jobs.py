"""The brain eval's cases side by side (tools/bench/eval_jobs.py): each job is the eval in
a process of its own, the first alone until its brain is warm."""

import asyncio
import importlib.util
import textwrap
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _jobs() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "eval_jobs_under_test", ROOT / "tools" / "bench" / "eval_jobs.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_each_job_gets_the_runs_arguments_and_its_own() -> None:
    jobs = _jobs()
    argv = ["--keybinds", "k.json", "--jobs", "8", "--adapter-check", "--tag", "trade"]
    got = jobs.job_argv(argv, 2, 8, Path("out/job2.json"), "2026-12-14T15:00:00", ["--no-web"])
    assert got == [
        "--keybinds",
        "k.json",
        "--tag",
        "trade",
        "--no-web",
        "--shard",
        "2/8",
        "--child-out",
        str(Path("out/job2.json")),
        "--started",
        "2026-12-14T15:00:00",
    ]
    assert "--jobs" not in jobs.job_argv(["--jobs=4"], 0, 4, Path("o"), "t", [])


JOB = textwrap.dedent(
    """
    import json, sys
    from pathlib import Path
    args = sys.argv[1:]
    k = int(args[args.index("--shard") + 1].split("/")[0])
    out = Path(args[args.index("--child-out") + 1])
    print("header from job", k, flush=True)
    if k == 0:
        (out.parent / "warm").write_text("yes")
        print("EVAL JOB READY", flush=True)
    warm = (out.parent / "warm").exists()  # the others start only once job 0 is warm
    out.write_text(json.dumps({"job": k, "started_warm": warm}))
    """
)


def test_the_first_job_warms_up_alone_then_the_rest_run(tmp_path: Path) -> None:
    jobs = _jobs()
    script = tmp_path / "job.py"
    script.write_text(JOB, "utf-8")
    outs = [tmp_path / f"job{k}.json" for k in range(4)]
    argvs = [jobs.job_argv([], k, 4, out, "t", []) for k, out in enumerate(outs)]
    found, header = asyncio.run(jobs.run_jobs(script, argvs, outs))
    assert [f["job"] for f in found] == [0, 1, 2, 3]
    assert all(f["started_warm"] for f in found)
    assert header == "header from job 0\n"


def test_a_job_that_fails_stops_the_run_with_what_it_said(tmp_path: Path) -> None:
    jobs = _jobs()
    script = tmp_path / "job.py"
    script.write_text("import sys\nprint('no key', flush=True)\nsys.exit(3)\n", "utf-8")
    outs = [tmp_path / "job0.json"]
    with pytest.raises(SystemExit, match="no key"):
        asyncio.run(jobs.run_jobs(script, [jobs.job_argv([], 0, 1, outs[0], "t", [])], outs))
