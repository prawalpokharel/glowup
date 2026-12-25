"""Undo and repair can always finish, and the Terminal step never makes a
change that cannot be taken back.
"""
from __future__ import annotations

import os
import plistlib
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

from conftest import CUSTOM_ZSHRC, make_custom_zshrc, make_terminal_prefs
from glowup import prefs
from glowup.engine import KEPT_DIR, Engine
from glowup.planner import build_plan
from glowup.prefs import MAX_ARGUMENT_BYTES, DefaultsPrefs
from glowup.terminals import TerminalApp, terminal_app
from glowup.themes import THEMES
from test_assets_and_terminals import ORIGINAL_SETTINGS, _scratch_plist, _terminal_plan, needs_defaults
from test_cli import run
from test_trust import apply, entry_for, rewrite_record

ROOT = Path(__file__).resolve().parents[1]
EXTRA = b"export ADDED_LATER=1\n"


# ---- a missing backup never leaves undo stuck ------------------------------------


@pytest.mark.parametrize("command", ["undo", "repair"])
def test_backups_deleted_and_file_edited_still_finishes(home, env, capsys, command):
    make_custom_zshrc(home)
    apply(env)
    shutil.rmtree(home / ".glowup" / "backups")
    with open(home / ".zshrc", "ab") as handle:
        handle.write(EXTRA)
    code, out, err = run([command], capsys)
    assert code == 0, out + err
    assert "could not be put back" not in out and "saved original was missing" in out
    assert (home / ".zshrc").read_bytes() == CUSTOM_ZSHRC + EXTRA      # only glowup's lines are gone
    assert not (home / ".glowup").exists()
    assert run(["status"], capsys)[1].startswith("glowup is not set up")


def test_backups_deleted_and_file_deleted_still_finishes(home, env, capsys):
    make_custom_zshrc(home)
    make_terminal_prefs(home)
    apply(env)
    shutil.rmtree(home / ".glowup" / "backups")
    (home / ".zshrc").unlink()
    code, out, _ = run(["undo"], capsys)
    assert code == 0 and "nothing to bring back" in out
    assert not (home / ".zshrc").exists() and not (home / ".glowup").exists()


def test_backups_deleted_and_settings_damaged_still_finishes(home, env, capsys):
    make_terminal_prefs(home)
    apply(env)
    shutil.rmtree(home / ".glowup" / "backups")
    plist = home / "Library" / "Preferences" / "com.apple.Terminal.plist"
    plist.write_bytes(b"not a settings file")
    code, out, _ = run(["undo"], capsys)
    assert code == 0 and "left as it is" in out
    assert plist.read_bytes() == b"not a settings file" and not (home / ".glowup").exists()


def test_repair_with_an_intact_record_does_the_undo(home, env, capsys):
    make_custom_zshrc(home)
    apply(env)
    code, out, _ = run(["repair"], capsys)
    assert code == 0 and "All undone." in out
    assert (home / ".zshrc").read_bytes() == CUSTOM_ZSHRC


def test_repair_blocked_by_a_linked_kept_folder_says_so_plainly(home, env, capsys, tmp_path):
    away = tmp_path / "away"
    away.mkdir()
    make_custom_zshrc(home)
    apply(env)
    (home / ".glowup" / "mine.txt").write_text("my notes")
    (home / ".glowup" / "manifest.json").write_text("{ not json")
    os.symlink(str(away), home / KEPT_DIR)
    code, out, err = run(["repair"], capsys)
    assert code == 1
    assert "unexpected" not in out + err and "remove the link" in out
    assert list(away.iterdir()) == [] and (home / ".glowup" / "mine.txt").read_text() == "my notes"
    (home / KEPT_DIR).unlink()
    assert run(["repair"], capsys)[0] == 0
    assert (home / KEPT_DIR / "mine.txt").read_text() == "my notes" and not (home / ".glowup").exists()


# ---- restored permissions ---------------------------------------------------------


@pytest.mark.parametrize("mode", [0, 0o044, 0o7000])
def test_a_record_cannot_lock_you_out_of_your_own_file(home, env, capsys, mode):
    make_custom_zshrc(home)
    apply(env)
    rewrite_record(home, lambda data: entry_for(data, ".zshrc").update(mode=mode), reseal=True)
    assert run(["undo"], capsys)[0] == 0
    assert stat.S_IMODE((home / ".zshrc").stat().st_mode) & 0o600 == 0o600
    assert (home / ".zshrc").read_bytes() == CUSTOM_ZSHRC


# ---- the Terminal step on a scratch settings file ---------------------------------


def _cleanup(target):
    subprocess.run([DefaultsPrefs.DEFAULTS, "delete", target], capture_output=True, check=False)


def _engine(env, target):
    return Engine(env, prefs_backend="defaults", scratch_plist=target)


@needs_defaults
def test_undo_deletes_only_its_own_profile_entry(home, env, tmp_path, monkeypatch):
    """No other profile is written back: the only writes are glowup's own keys."""
    target = _scratch_plist(tmp_path, ORIGINAL_SETTINGS)
    calls = []
    real = prefs.run_tool
    monkeypatch.setattr(prefs, "run_tool", lambda argv: (calls.append(list(argv)), real(argv))[1])
    try:
        _engine(env, target).apply(_terminal_plan(target, THEMES["tokyo"]))
        calls.clear()
        report = _engine(env, target).undo()
        assert report.ok
        assert DefaultsPrefs(target).read() == ORIGINAL_SETTINGS
        writes = [c for c in calls if c[0] == prefs.PLISTBUDDY or c[1] in ("write", "delete")]
        assert [prefs.PLISTBUDDY, "-c", 'Delete :"Window Settings":"Glowup Tokyo"', target] in writes
        for call in writes:
            assert "Mine" not in " ".join(call) and '"Window Settings"' not in call[2:3] or call[0] == prefs.PLISTBUDDY
            assert not (call[1:2] == ["write"] and call[3] == "Window Settings"), call   # the list is never rewritten
    finally:
        _cleanup(target)


@needs_defaults
def test_undo_works_when_the_profile_list_grew_huge_after_apply(home, env, tmp_path):
    target = _scratch_plist(tmp_path, ORIGINAL_SETTINGS)
    try:
        _engine(env, target).apply(_terminal_plan(target, THEMES["tokyo"]))
        # Written straight into the scratch file: far too big for a command-line argument.
        with open(target, "rb") as handle:
            data = plistlib.load(handle)
        data["Window Settings"]["Huge"] = {"name": "Huge", "Blob": b"\x07" * 1_500_000}
        subprocess.run([DefaultsPrefs.DEFAULTS, "import", target, "-"], input=plistlib.dumps(data), check=True)
        assert prefs.value_size(DefaultsPrefs(target).read()["Window Settings"]) > MAX_ARGUMENT_BYTES
        report = _engine(env, target).undo()
        assert report.ok, [line.outcome for line in report.lines]
        after = DefaultsPrefs(target).read()
        assert "Glowup Tokyo" not in after["Window Settings"]
        assert after["Window Settings"]["Huge"]["Blob"] == b"\x07" * 1_500_000
        assert after["Default Window Settings"] == "Basic"
    finally:
        _cleanup(target)


@needs_defaults
def test_apply_skips_terminal_when_the_profile_list_is_already_huge(home, env, tmp_path):
    settings = dict(ORIGINAL_SETTINGS)
    settings["Window Settings"] = dict(settings["Window Settings"], Huge={"name": "Huge", "Blob": b"\x07" * 700_000})
    target = _scratch_plist(tmp_path, settings)
    try:
        engine = _engine(env, target)
        engine.apply(_terminal_plan(target, THEMES["tokyo"]))
        assert any("left alone" in notice and "Glowup Tokyo.terminal" in notice for notice in engine.notices)
        assert DefaultsPrefs(target).read() == settings
        report = _engine(env, target).undo()
        assert report.ok and DefaultsPrefs(target).read() == settings
    finally:
        _cleanup(target)


class _Done:
    def __init__(self, returncode=0, stdout=b""):
        self.returncode, self.stdout, self.stderr = returncode, stdout, b""


def test_delete_entry_falls_back_when_the_settings_system_still_has_the_entry(tmp_path, monkeypatch):
    """A stand-in for `defaults` that ignores what PlistBuddy did to the file."""
    store = {"Window Settings": {"Glowup Tokyo": {"a": 1}, "Mine": {"b": 2}}}
    scratch = tmp_path / "scratch.plist"
    scratch.write_bytes(plistlib.dumps(store))
    calls = []

    def fake(argv):
        calls.append(list(argv))
        if argv[0] == prefs.PLISTBUDDY:
            return _Done()
        if argv[1] == "export":
            return _Done(stdout=plistlib.dumps(store))
        if argv[1] == "write":
            store[argv[3]] = plistlib.loads(argv[4].encode())
        return _Done()

    monkeypatch.setattr(prefs, "run_tool", fake)
    monkeypatch.setattr(prefs.os.path, "exists", lambda path: True)
    assert DefaultsPrefs("scratch", scratch).delete_entry("Window Settings", "Glowup Tokyo") == "list"
    assert store == {"Window Settings": {"Mine": {"b": 2}}}
    assert calls[0][0] == prefs.PLISTBUDDY


@pytest.mark.parametrize("result, expected", [(0, True), (1, False), (2, None), (OSError("no pgrep"), None)])
def test_running_terminal_is_detected_through_the_tool_runner(monkeypatch, result, expected):
    def fake(argv):
        assert list(argv) == [prefs.PGREP, "-x", "Terminal"]
        if isinstance(result, Exception):
            raise result
        return _Done(returncode=result)

    monkeypatch.setattr(prefs, "run_tool", fake)
    assert prefs.terminal_running() is expected


def test_the_advice_depends_on_whether_terminal_is_open():
    theme = THEMES["tokyo"]
    step = TerminalApp().next_step
    assert "is open right now" in step(theme, True) and "Cmd-Q" in step(theme, True)
    assert "not open right now" in step(theme, False) and "Cmd-Q" not in step(theme, False)
    assert "if it is open" in step(theme, None)
    for running in (True, False, None):
        assert 'open ~/.glowup/"Glowup Tokyo.terminal"' in step(theme, running)
    assert terminal_app.build_profile(theme)["name"] == "Glowup Tokyo"


def test_a_test_folder_run_never_asks_what_is_running(home, env, capsys, no_subprocess):
    make_terminal_prefs(home)
    code, out, _ = run(["--theme", "tokyo", "--yes"], capsys)
    assert code == 0 and "if it is open" in out
    code, out, _ = run(["undo"], capsys)
    assert code == 0 and "If Terminal is open" in out


# ---- nothing internal ships ---------------------------------------------------------


def test_no_internal_notes_in_the_tree():
    words = ["re" + "view", "block" + "er", "round " + "2", "round " + "3", "name " + "check", "maintain" + "er"]
    skip = {".git", ".venv", "dist", "build", "plugins", "__pycache__", ".pytest_cache"}
    found = []
    for folder, names, files in os.walk(ROOT):
        names[:] = [name for name in names if name not in skip and not name.endswith(".egg-info")]
        for name in files:
            path = Path(folder) / name
            if path.suffix not in (".py", ".md", ".zsh", ".toml", ".json", ".txt", ".cfg", ""):
                continue
            try:
                text = path.read_text().lower()
            except (UnicodeDecodeError, OSError):
                continue
            for line in text.splitlines():
                if any(word in line for word in words) and "render_pre" + "views" not in line:
                    found.append(f"{path.relative_to(ROOT)}: {line.strip()[:80]}")
    assert not found, found
    assert not (ROOT / "README.md").read_text().lstrip().startswith("<!--")


def test_readme_shows_the_exact_zshrc_block():
    from glowup.targets import ZSHRC_BODY, make_block

    assert make_block(ZSHRC_BODY) in (ROOT / "README.md").read_text()
