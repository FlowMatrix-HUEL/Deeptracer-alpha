from __future__ import annotations

import ast
import io
import json
import os
import sys
import tracemalloc
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from time import perf_counter

from pyinstrument import Profiler
from pyinstrument.renderers import HTMLRenderer


_OUTPUT_LIMIT = 64_000


class LimitedBuffer(io.StringIO):
    def write(self, value: str) -> int:
        remaining = _OUTPUT_LIMIT - self.tell()
        if remaining <= 0:
            return 0
        return super().write(value[:remaining])


def profile_script(path: Path) -> dict:
    code = path.read_text(encoding="utf-8")
    configured_interval = os.getenv("DEEPTRACER_PYINSTRUMENT_INTERVAL_SECONDS")
    if configured_interval:
        pyinstrument_interval = float(configured_interval)
    else:
        tree = ast.parse(code)
        nodes = list(ast.walk(tree))
        has_imports = any(isinstance(node, (ast.Import, ast.ImportFrom)) for node in nodes)
        if len(nodes) <= 800:
            # Short snippets often finish before a coarse sampler fires once.
            # A fine interval keeps their flame graph and hotspot rows usable.
            pyinstrument_interval = 0.00002
        else:
            pyinstrument_interval = 0.0005 if has_imports else 0.0002
    pyinstrument_max_samples = max(
        1,
        int(os.getenv("DEEPTRACER_PYINSTRUMENT_MAX_SAMPLES", "2000")),
    )
    pyinstrument_profiler = Profiler(interval=pyinstrument_interval)
    output = LimitedBuffer()
    peak_bytes = 0
    duration_ms = 0.0
    profile_rows: list[dict] = []
    memory_rows: list[dict] = []
    pyinstrument_html = ""
    pyinstrument_sample_count = 0
    error_message = None
    cwd = os.getcwd()
    parent_text = str(path.parent)
    globals_dict = {
        "__file__": str(path),
        "__name__": "__main__",
        "__package__": None,
        "__cached__": None,
    }

    try:
        sys.path.insert(0, parent_text)
        os.chdir(path.parent)
        compiled = compile(code, str(path), "exec")
        tracemalloc.start()
        start = perf_counter()
        with redirect_stdout(output), redirect_stderr(output):
            pyinstrument_profiler.start()
            try:
                exec(compiled, globals_dict)
            except BaseException as exc:
                error_message = f"{type(exc).__name__}: {exc}"
            finally:
                pyinstrument_profiler.stop()
        duration_ms = (perf_counter() - start) * 1000
        _, peak_bytes = tracemalloc.get_traced_memory()
        snapshot = tracemalloc.take_snapshot()
        memory_rows = _memory_rows(snapshot, peak_bytes, path)
        if pyinstrument_profiler.last_session is not None:
            session = pyinstrument_profiler.last_session
            if session.sample_count > pyinstrument_max_samples and session.duration:
                target_interval = max(
                    pyinstrument_interval,
                    session.duration / pyinstrument_max_samples,
                )
                session = session.resample(target_interval)
            # PyInstrument installs its own profile hook, which replaces
            # cProfile while running. Derive the hotspot rows from the same
            # sampling session instead of running a second, conflicting
            # profiler over the user's code.
            profile_rows = _profile_rows_from_session(session, path)
            # A sampling session can contain only worker/PyInstrument frames
            # when a very short script ends before the first real sample.
            # Reporting those as user hotspots would be misleading, so treat
            # the run as unsampled instead of rendering an unrelated tree.
            if profile_rows:
                pyinstrument_sample_count = session.sample_count
                pyinstrument_html = HTMLRenderer().render(
                    session
                )
    except BaseException as exc:
        error_message = f"{type(exc).__name__}: {exc}"
    finally:
        if tracemalloc.is_tracing():
            tracemalloc.stop()
        if sys.path and sys.path[0] == parent_text:
            sys.path.pop(0)
        os.chdir(cwd)

    return {
        "duration_ms": duration_ms,
        "peak_mb": peak_bytes / (1024 * 1024) if peak_bytes else 0.0,
        "profile_rows": profile_rows,
        "memory_rows": memory_rows,
        "pyinstrument_html": pyinstrument_html,
        "pyinstrument_sample_count": pyinstrument_sample_count,
        "stdout": output.getvalue(),
        "error": error_message,
    }


def _profile_rows_from_session(session, path: Path) -> list[dict]:
    """Turn a PyInstrument session tree into the hotspot rows used by the UI.

    Frames for the analyzed file are aggregated by (function, definition
    line). Module-level frames are only used when the file exposes no
    function frames, because their cumulative time would always top the list.
    """

    root = session.root_frame() if session is not None else None
    if root is None:
        return []

    try:
        target = path.resolve()
    except OSError:
        target = path

    function_rows: dict[tuple[str, int | None], dict] = {}
    module_rows: dict[tuple[str, int | None], dict] = {}

    def same_file(filename: str | None) -> bool:
        if not filename:
            return False
        try:
            return Path(filename).resolve() == target
        except OSError:
            return False

    def walk(frame) -> None:
        if frame.is_synthetic:
            return
        if same_file(frame.file_path):
            bucket = module_rows if frame.function == "<module>" else function_rows
            key = (frame.function, frame.line_no)
            row = bucket.get(key)
            if row is None:
                row = {
                    "label": frame.function,
                    "line": frame.line_no,
                    "calls": 0,
                    "total_ms": 0.0,
                    "self_ms": 0.0,
                }
                bucket[key] = row
            row["calls"] += 1
            row["total_ms"] += frame.time * 1000
            row["self_ms"] += frame.total_self_time * 1000
        for child in frame.children:
            walk(child)

    walk(root)
    rows = list(function_rows.values()) or list(module_rows.values())
    rows.sort(key=lambda item: item["total_ms"], reverse=True)
    return rows[:5]


def _memory_rows(
    snapshot: tracemalloc.Snapshot,
    peak_bytes: float,
    path: Path,
) -> list[dict]:
    rows = []
    for stat in snapshot.statistics("lineno")[:6]:
        frame = stat.traceback[0]
        try:
            same_file = Path(frame.filename).resolve() == path.resolve()
        except OSError:
            same_file = False
        if not same_file:
            continue
        rows.append(
            {
                "label": f"第 {frame.lineno} 行",
                "value": round(
                    (stat.size / peak_bytes * 100) if peak_bytes else 0.0,
                    1,
                ),
                "size_kb": round(stat.size / 1024, 1),
            }
        )
    return rows[:4]


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: execution_worker.py <python-file>")
    result = profile_script(Path(sys.argv[1]).resolve())
    sys.__stdout__.write(json.dumps(result, ensure_ascii=False))
    sys.__stdout__.flush()


if __name__ == "__main__":
    main()
