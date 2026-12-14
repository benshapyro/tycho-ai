"""Where the speech model's load time goes on the processor, and what the graph
optimisation level does to it.

    uv run python tools/bench/stt_load.py              # the model Tycho uses, 3 runs each
    uv run python tools/bench/stt_load.py --runs 5

Loading took 13.7 to 15.9 s of a 16.8 s start on the maintainer's PC (26 and 27 Nov 2026),
while a synthetic int8 encoder of half the size loads in 0.5 s. This splits Tycho's own
load (``ParakeetTranscriber.load`` on the processor) into importing ONNX Runtime and
onnx-asr, each ONNX session, and the warm-up, then times the encoder's session at each
graph optimisation level, and from a graph saved after optimising (what a load cache
would read). Every variant runs in a process of its own, after one untimed read so the
disk cache is warm for all of them; the encoder's output on one fixed input is compared
with today's, so a faster load that changes what's heard shows as ``differs``.

Processor only: it never touches the graphics card or presses a key. Its threads are
Tycho's (``cpu_threads``), so it competes with a running game like Tycho does: run it
with the game closed.
"""

import argparse
import importlib
import json
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

LEVELS = ("all", "extended", "basic", "none", "saved")
"""``saved``: the graph ``extended`` wrote, loaded with no optimisation."""


def main() -> int:
    parser = argparse.ArgumentParser(description="Where the speech model's load time goes.")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--child", help=argparse.SUPPRESS)
    parser.add_argument("--saved", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.child == "tycho":
        print(json.dumps(_tycho_load()))
        return 0
    if args.child:
        print(json.dumps(_encoder(args.child, args.saved)))
        return 0

    saved = Path(tempfile.mkdtemp()) / "encoder.optimised.onnx"
    _child("extended", saved)  # untimed: warms the disk cache and writes the saved graph
    print(f"Tycho's load on the processor, {args.runs} runs, each in its own process:")
    parts: dict[str, list[float]] = {}
    for _ in range(args.runs):
        for name, seconds in _child("tycho", saved).items():
            parts.setdefault(name, []).append(seconds)
    for name, times in parts.items():
        print(f"  {name:28} {statistics.median(times):6.2f} s")
    print("\nThe encoder's session by graph optimisation level:")
    reference = None
    for level in LEVELS:
        runs = [_child(level, saved) for _ in range(args.runs)]
        seconds = statistics.median(r["seconds"] for r in runs)
        output = runs[0]["output"]
        reference = output if reference is None else reference
        same = "same output" if output == reference else "DIFFERS"
        print(f"  {level:10} {seconds:6.2f} s   {same}")
    return 0


def _child(what: str, saved: Path) -> dict[str, float]:
    done = subprocess.run(  # noqa: S603 - this script, with fixed arguments
        [sys.executable, __file__, "--child", what, "--saved", str(saved)],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(done.stdout.strip().splitlines()[-1])


def _folder() -> Path:
    from tycho import paths
    from tycho.stt import PARAKEET_V2, ModelStore

    return ModelStore(paths.models_dir()).folder(PARAKEET_V2)


def _tycho_load() -> dict[str, float]:
    """``ParakeetTranscriber.load(folder, "cpu")``, in its parts."""
    times: dict[str, float] = {}
    started = time.perf_counter()
    importlib.import_module("onnx_asr")
    ort: Any = importlib.import_module("onnxruntime")

    times["import onnxruntime, onnx-asr"] = time.perf_counter() - started
    from tycho.stt.parakeet import ParakeetTranscriber

    sessions = _timing_sessions(ort, times)
    at = time.perf_counter()
    transcriber = ParakeetTranscriber._open(_folder(), "cpu")  # pyright: ignore[reportPrivateUsage]
    times["sessions (all)"] = time.perf_counter() - at
    sessions.undo()
    at = time.perf_counter()
    transcriber._warm_up()  # pyright: ignore[reportPrivateUsage]
    times["warm-up (1 s of silence)"] = time.perf_counter() - at
    times["total"] = time.perf_counter() - started
    return times


class _Undo:
    def __init__(self, ort: Any, original: Any) -> None:
        self._ort, self._original = ort, original

    def undo(self) -> None:
        self._ort.InferenceSession = self._original


def _timing_sessions(ort: Any, times: dict[str, float]) -> _Undo:
    """Times each ``InferenceSession`` onnx-asr makes, by its file's name."""
    original = ort.InferenceSession

    def timed(path: object, *args: object, **kwargs: object) -> object:
        at = time.perf_counter()
        made = original(path, *args, **kwargs)
        times[f"  session {Path(str(path)).name}"] = time.perf_counter() - at
        return made

    ort.InferenceSession = timed  # onnx-asr calls it as ``rt.InferenceSession``
    return _Undo(ort, original)


def _encoder(level: str, saved: Path | None) -> dict[str, object]:
    """The int8 encoder's session at one level, and its output on a fixed input."""
    import numpy as np

    from tycho.stt.parakeet import cpu_threads

    ort: Any = importlib.import_module("onnxruntime")
    ort.set_default_logger_severity(3)
    levels = ort.GraphOptimizationLevel
    options = ort.SessionOptions()
    options.intra_op_num_threads = cpu_threads()
    path = _folder() / "encoder-model.int8.onnx"
    if level == "saved":
        if saved is None or not saved.exists():
            raise SystemExit("No saved graph: the extended run writes it first")
        path, options.graph_optimization_level = saved, levels.ORT_DISABLE_ALL
    else:
        named = {"all": "ALL", "extended": "EXTENDED", "basic": "BASIC", "none": "DISABLE_ALL"}
        word = named[level]
        options.graph_optimization_level = getattr(
            levels, f"ORT_ENABLE_{word}" if word != "DISABLE_ALL" else "ORT_DISABLE_ALL"
        )
        if level == "extended" and saved is not None and not saved.exists():
            options.optimized_model_filepath = str(saved)
    at = time.perf_counter()
    session = ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
    seconds = time.perf_counter() - at
    features = np.random.default_rng(0).standard_normal((1, 128, 300)).astype(np.float32)
    feeds = {"audio_signal": features, "length": np.array([300], dtype=np.int64)}
    out = np.asarray(session.run(None, feeds)[0], dtype=np.float64)
    checksum = float(np.round(out.sum(), 3))
    return {"seconds": seconds, "output": checksum}


if __name__ == "__main__":
    raise SystemExit(main())
