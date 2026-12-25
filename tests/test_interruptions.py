"""Stop glowup at every single write point, with every stop signal, and check undo.

For each point N in an apply (and separately in an undo) the command is run
in a fresh copy of a lived-in fake home and stopped at point N:

* SIGKILL cannot be caught, so the process just dies. A following
  `glowup undo` must restore the home byte for byte and must not leave any
  stray file behind.
* SIGINT, SIGHUP and SIGTERM are caught. An apply must roll itself back
  before exiting. An undo must run to completion.
"""
from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from conftest import make_everything, snapshot

REPO = Path(__file__).resolve().parents[1]
DRIVER = str(Path(__file__).with_name("killpoint_driver.py"))
SIGNALS = ["KILL", "INT", "HUP", "TERM"]
pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")


def _environment(home: Path, decoy: Path) -> dict:
    return {
        "GLOWUP_HOME": str(home),
        "HOME": str(decoy),
        "GLOWUP_PLATFORM": "darwin",
        "NO_COLOR": "1",
        "TERM_PROGRAM": "Apple_Terminal",
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "PYTHONPATH": str(REPO / "src"),
        # Apple's own Python keeps its bytecode cache under $HOME/Library/Caches.
        # That is the interpreter, so it is switched off to keep the decoy check strict.
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def _run(arguments, home, decoy):
    return subprocess.run(
        [sys.executable, *arguments], env=_environment(home, decoy),
        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120,
    )


def _glowup(home, decoy, *arguments):
    return _run(["-m", "glowup", *arguments], home, decoy)


def _driver(home, decoy, point, sig, *arguments):
    return _run([DRIVER, str(point), sig, *arguments], home, decoy)


def _copy(source: Path, dest: Path) -> Path:
    shutil.copytree(source, dest, symlinks=True)
    return dest


class Templates:
    """A pristine home, the same home with glowup applied, and how many write points each command has."""

    def __init__(self, root: Path):
        self.root = root
        self.decoy = root / "decoy"
        self.decoy.mkdir()
        self.before_dir = root / "before"
        self.before_dir.mkdir()
        make_everything(self.before_dir)
        self.before = snapshot(self.before_dir)

        counting = _copy(self.before_dir, root / "count-apply")
        done = _driver(counting, self.decoy, 0, "KILL", "--theme", "tokyo", "--yes")
        assert done.returncode == 0, done.stderr
        self.apply_points = int(re.search(r"TICKS=(\d+)", done.stdout).group(1))
        self.applied_dir = counting  # now a home with glowup applied

        counting = _copy(self.applied_dir, root / "count-undo")
        done = _driver(counting, self.decoy, 0, "KILL", "undo")
        assert done.returncode == 0, done.stderr
        self.undo_points = int(re.search(r"TICKS=(\d+)", done.stdout).group(1))
        assert snapshot(counting) == self.before

    def fresh(self, name: str, applied: bool) -> Path:
        return _copy(self.applied_dir if applied else self.before_dir, self.root / name)


@pytest.fixture(scope="module")
def templates(tmp_path_factory):
    made = Templates(tmp_path_factory.mktemp("killpoints"))
    yield made
    assert list(made.decoy.iterdir()) == [], "something was written outside GLOWUP_HOME"


def _each_point(total, work):
    with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 2)) as pool:
        failures = [problem for problem in pool.map(work, range(1, total + 1)) if problem]
    assert not failures, f"{len(failures)} of {total} points failed:\n" + "\n".join(failures[:10])


def _differences(home: Path, before: dict) -> str:
    after = snapshot(home)
    names = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    return ", ".join(names[:8])


def test_there_are_many_write_points(templates):
    # A guard against the hook being silently disconnected.
    assert templates.apply_points > 60 and templates.undo_points > 30
    print(f"\nPOINTS apply={templates.apply_points} undo={templates.undo_points}")


def test_sigkill_at_every_apply_point_then_undo_restores_everything(templates):
    def work(point):
        home = templates.fresh(f"apply-KILL-{point}", applied=False)
        killed = _driver(home, templates.decoy, point, "KILL", "--theme", "tokyo", "--yes")
        if killed.returncode != -signal.SIGKILL:
            return f"point {point}: expected to be killed, got exit {killed.returncode}"
        undo = _glowup(home, templates.decoy, "undo")
        if undo.returncode != 0:
            return f"point {point}: undo failed: {undo.stdout[-300:]}{undo.stderr[-300:]}"
        diff = _differences(home, templates.before)
        if diff:
            return f"point {point}: home differs after undo ({diff}); undo said: {undo.stdout[-200:]}"
        shutil.rmtree(home)
        return ""

    _each_point(templates.apply_points, work)


@pytest.mark.parametrize("sig", ["INT", "HUP", "TERM"])
def test_caught_signal_at_every_apply_point_rolls_back_by_itself(templates, sig):
    def work(point):
        home = templates.fresh(f"apply-{sig}-{point}", applied=False)
        stopped = _driver(home, templates.decoy, point, sig, "--theme", "tokyo", "--yes")
        if stopped.returncode != 130:
            return f"point {point}: expected exit 130, got {stopped.returncode}: {stopped.stderr[-300:]}"
        diff = _differences(home, templates.before)
        if diff:
            return f"point {point}: home differs after the rollback ({diff})"
        shutil.rmtree(home)
        return ""

    _each_point(templates.apply_points, work)


def test_sigkill_at_every_undo_point_then_undo_again_restores_everything(templates):
    def work(point):
        home = templates.fresh(f"undo-KILL-{point}", applied=True)
        killed = _driver(home, templates.decoy, point, "KILL", "undo")
        if killed.returncode != -signal.SIGKILL:
            return f"point {point}: expected to be killed, got exit {killed.returncode}"
        again = _glowup(home, templates.decoy, "undo")
        if again.returncode != 0:
            return f"point {point}: second undo failed: {again.stdout[-300:]}{again.stderr[-300:]}"
        diff = _differences(home, templates.before)
        if diff:
            return f"point {point}: home differs ({diff}); undo said: {again.stdout[-200:]}"
        status = _glowup(home, templates.decoy, "status")
        if "not set up" not in status.stdout:
            return f"point {point}: status disagrees: {status.stdout[-200:]}"
        shutil.rmtree(home)
        return ""

    _each_point(templates.undo_points, work)


@pytest.mark.parametrize("sig", ["INT", "HUP", "TERM"])
def test_caught_signal_at_every_undo_point_does_not_stop_the_undo(templates, sig):
    def work(point):
        home = templates.fresh(f"undo-{sig}-{point}", applied=True)
        done = _driver(home, templates.decoy, point, sig, "undo")
        if done.returncode != 0 or "All undone" not in done.stdout:
            return f"point {point}: exit {done.returncode}: {done.stdout[-200:]}{done.stderr[-200:]}"
        diff = _differences(home, templates.before)
        if diff:
            return f"point {point}: home differs ({diff})"
        shutil.rmtree(home)
        return ""

    _each_point(templates.undo_points, work)


@pytest.mark.parametrize("sig", [signal.SIGHUP, signal.SIGTERM, signal.SIGINT])
def test_real_signals_from_outside_at_scattered_moments(templates, sig):
    """Not simulated: another process sends the signal while glowup runs."""
    for attempt in range(8):
        home = templates.fresh(f"outside-{sig.name}-{attempt}", applied=False)
        process = subprocess.Popen(
            [sys.executable, "-m", "glowup", "--theme", "tokyo", "--yes"],
            env=_environment(home, templates.decoy), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        time.sleep(0.03 + 0.03 * attempt)
        process.send_signal(sig)
        _, errors = process.communicate(timeout=120)
        # Python itself can be interrupted while it is still starting up, before
        # any glowup code has been loaded. It then exits 1 with its own traceback.
        startup = process.returncode == 1 and "KeyboardInterrupt" in errors and "glowup" not in errors
        if process.returncode == 0:      # it finished before the signal arrived
            assert _glowup(home, templates.decoy, "undo").returncode == 0
        else:
            assert process.returncode in (130, -sig) or startup, (process.returncode, errors)
            if process.returncode != 130:    # died before the handlers were installed
                assert _glowup(home, templates.decoy, "undo").returncode == 0
        assert _differences(home, templates.before) == ""
        shutil.rmtree(home)
