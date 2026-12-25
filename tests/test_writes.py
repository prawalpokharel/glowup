"""Where glowup may write, and what a damaged folder can make it do.

Every write goes through a folder that was opened and checked to be inside
the home folder, and never through a link. These tests plant links and
oversized or forged files in every place glowup looks.
"""
from __future__ import annotations

import json
import os
import plistlib
import time
from pathlib import Path

import pytest

from conftest import CUSTOM_ZSHRC, make_custom_zshrc, make_everything, make_terminal_prefs, snapshot
from glowup import fsutil
from glowup.engine import KEPT_DIR, MARKER_NAME, SIGNATURE, Engine
from glowup.env import Env
from glowup.errors import GlowupError
from glowup.planner import build_plan
from glowup.themes import THEMES
from test_cli import run
from test_trust import apply, record, rewrite_record


@pytest.fixture
def outside(tmp_path):
    folder = tmp_path / "outside"
    folder.mkdir()
    (folder / "victim.txt").write_text("do not touch me\n")
    return folder


def victim_intact(outside):
    return (outside / "victim.txt").read_text() == "do not touch me\n" and len(list(outside.iterdir())) == 1


# ---- no write ever follows a link ------------------------------------------------


@pytest.mark.parametrize("name", ["manifest.json.tmp", "manifest.json.0123456789abcdef.tmp", "glowup-owner.tmp"])
def test_a_link_planted_at_a_temporary_name_is_not_written_through(home, env, capsys, outside, name):
    """Undo must not overwrite the outside file with the record."""
    make_custom_zshrc(home)
    apply(env)
    os.symlink(str(outside / "victim.txt"), home / ".glowup" / name)
    code, out, _ = run(["undo"], capsys)
    assert code == 0, out
    assert victim_intact(outside)
    assert (home / ".zshrc").read_bytes() == CUSTOM_ZSHRC
    assert "All undone" not in out or name not in os.listdir(home)   # the planted link is reported, not hidden
    assert not (home / ".glowup").exists()


def _paths_apply_creates(home, env):
    before = set(snapshot(home))
    apply(env)
    created = sorted(set(snapshot(home)) - before)
    assert Engine(env).undo().ok
    return [rel for rel in created if not (home / rel).is_dir()]


def test_a_link_planted_where_any_file_will_be_created_is_never_followed(home, env, capsys, outside, tmp_path):
    """For every file apply creates: put a link to an outside file there first."""
    make_everything(home)
    created = _paths_apply_creates(home, env)
    created += [".glowup/backups/001-.zshrc", ".glowup/backups/002-com.apple.Terminal.plist", f"{KEPT_DIR}/zshrc.before-glowup"]
    assert len(created) > 20
    for rel in created:
        link = home / rel
        made = []
        for parent in reversed(link.parents):
            if not parent.exists():
                parent.mkdir()
                made.append(parent)
        os.symlink(str(outside / "victim.txt"), link)
        run(["--theme", "tokyo", "--yes"], capsys)
        run(["undo"], capsys)
        assert victim_intact(outside), rel
        # Clean the scene for the next round, whatever state it was left in.
        run(["repair"], capsys)
        if link.is_symlink():
            link.unlink()
        for parent in reversed(made):
            if parent.exists() and not any(parent.iterdir()):
                parent.rmdir()
        import shutil

        for leftover in (home / ".glowup", home / KEPT_DIR):
            if leftover.is_symlink():
                leftover.unlink()
            elif leftover.exists():
                shutil.rmtree(leftover)


def test_file_helpers_refuse_links_and_never_replace(home, env, outside):
    Engine(env)  # names the home folder as the only place writes may go
    target = home / "plain.txt"
    fsutil.write_new(target, b"one")
    with pytest.raises(FileExistsError):
        fsutil.write_new(target, b"two")                         # never replaces
    link = home / "link.txt"
    os.symlink(str(outside / "victim.txt"), link)
    for attempt in (
        lambda: fsutil.write_new(link, b"x"),
        lambda: fsutil.append_in_place(link, b"x"),
        lambda: fsutil.overwrite_in_place(link, b"x"),
        lambda: fsutil.truncate_to(link, 0),
        lambda: fsutil.set_mode(link, 0o600),
        lambda: fsutil.write_complete(link, b"x"),
        lambda: fsutil.write_new(outside / "new.txt", b"x"),      # not under the home at all
    ):
        with pytest.raises(OSError):
            attempt()
    assert victim_intact(outside)
    # A replacing write swaps the link itself for a file. The link's target is untouched.
    fsutil.write_complete(link, b"record", replace=True)
    assert not link.is_symlink() and link.read_bytes() == b"record" and victim_intact(outside)
    # Removing a link removes the link.
    os.symlink(str(outside / "victim.txt"), home / "again")
    fsutil.remove_file(home / "again")
    assert victim_intact(outside)
    # A folder that is a link out of the home is not written into, created in, or moved into.
    os.symlink(str(outside), home / "elsewhere")
    for attempt in (
        lambda: fsutil.write_new(home / "elsewhere" / "new.txt", b"x"),
        lambda: fsutil.make_dir(home / "elsewhere" / "sub"),
        lambda: fsutil.move_aside(target, home / "elsewhere"),
        lambda: fsutil.remove_file(home / "elsewhere" / "victim.txt"),
    ):
        with pytest.raises(OSError):
            attempt()
    assert victim_intact(outside) and target.read_bytes() == b"one"
    assert fsutil.read_regular(home / "elsewhere" / "victim.txt") is None
    assert fsutil.read_regular(link) == b"record"


def test_no_temporary_file_is_left_in_glowups_folder(home, env):
    make_everything(home)
    apply(env)
    names = [p.name for p in (home / ".glowup").rglob("*")]
    assert not any(fsutil.temp_base(name) for name in names), names


# ---- the record is sealed ---------------------------------------------------------


@pytest.mark.parametrize("field", ["theme", "applied_at", "complete", "glowup_version", "summary", "group", "done", "extra"])
def test_any_edit_to_the_record_breaks_the_seal(home, env, capsys, field):
    make_custom_zshrc(home)
    apply(env)

    def change(data):
        if field in data:
            data[field] = "dawn" if field == "theme" else not data[field] if isinstance(data[field], bool) else "x"
        elif field == "extra":
            data["changes"][0]["surprise"] = 1
        else:
            entry = data["changes"][0]
            entry[field] = not entry[field] if isinstance(entry[field], bool) else "x"

    rewrite_record(home, change)
    kind, _ = Engine(env).inspect()
    assert kind == "invalid"
    code, out, _ = run(["undo"], capsys)
    assert code == 0 and "All undone" not in out and "Cleaned up" in out
    assert (home / ".zshrc").read_bytes() == CUSTOM_ZSHRC


# ---- the kept-files folder --------------------------------------------


def test_kept_files_are_never_moved_out_through_a_link(home, env, capsys, tmp_path):
    away = tmp_path / "away"
    away.mkdir()
    make_custom_zshrc(home)
    apply(env)
    (home / ".glowup" / "mine.txt").write_text("my notes")
    os.symlink(str(away), home / KEPT_DIR)
    code, out, _ = run(["undo"], capsys)
    assert code == 1 and "All undone" not in out
    assert list(away.iterdir()) == []
    assert (home / ".glowup" / "mine.txt").read_text() == "my notes"
    # Take the link away and the same undo finishes.
    (home / KEPT_DIR).unlink()
    code, out, _ = run(["undo"], capsys)
    assert code == 0, out
    assert (home / KEPT_DIR / "mine.txt").read_text() == "my notes"
    assert (home / ".zshrc").read_bytes() == CUSTOM_ZSHRC and not (home / ".glowup").exists()


def test_a_kept_files_link_that_stays_inside_the_home_is_fine(home, env, capsys):
    (home / "my-archive").mkdir()
    os.symlink("my-archive", home / KEPT_DIR)
    make_custom_zshrc(home)
    apply(env)
    (home / ".glowup" / "mine.txt").write_text("my notes")
    assert run(["undo"], capsys)[0] == 0
    assert (home / "my-archive" / "mine.txt").read_text() == "my notes"


# ---- the Apple Terminal step ----------------------------------------------


@pytest.mark.parametrize("term_program", [None, "", "kitty", "iTerm.app", "ghostty", "vscode", "apple_terminal"])
def test_terminal_settings_are_only_touched_from_apples_terminal(home, capsys, monkeypatch, term_program):
    make_terminal_prefs(home)
    before = snapshot(home)
    if term_program is None:
        monkeypatch.delenv("TERM_PROGRAM")
    else:
        monkeypatch.setenv("TERM_PROGRAM", term_program)
    code, out, _ = run(["--theme", "tokyo", "--yes"], capsys)
    assert code == 0 and "Apple's Terminal app is left alone" in out
    assert snapshot(home)["Library/Preferences/com.apple.Terminal.plist"] == before["Library/Preferences/com.apple.Terminal.plist"]
    assert not list((home / ".glowup").glob("*.terminal"))
    assert run(["undo"], capsys)[0] == 0 and snapshot(home) == before


def test_from_apples_terminal_the_user_is_told_what_to_expect(home, capsys):
    make_terminal_prefs(home)
    code, out, _ = run(["--theme", "tokyo", "--yes"], capsys)
    assert code == 0
    assert "quit Terminal" in out and "Cmd-Q" in out and "Glowup Tokyo.terminal" in out and "if it is open" in out
    # The importable profile file is what Terminal itself reads.
    with open(home / ".glowup" / "Glowup Tokyo.terminal", "rb") as handle:
        profile = plistlib.load(handle)
    assert profile["name"] == "Glowup Tokyo" and profile["type"] == "Window Settings"


# ---- a .zshrc that is a link ----------------------------------------------


@pytest.mark.parametrize("sandbox", [True, False], ids=["test-folder", "real-mode"])
def test_zshrc_linked_outside_the_home_is_refused_in_every_mode(home, outside, sandbox):
    """Decided on purpose: glowup changes nothing outside the home folder.
    Real mode is checked at the planning stage only, which writes nothing."""
    real = outside / "victim.txt"
    os.symlink(str(real), home / ".zshrc")
    env = Env(home=home.resolve(), platform="darwin", sandbox=sandbox, term_program="ghostty")
    with pytest.raises(GlowupError) as caught:
        build_plan(env, THEMES["tokyo"])
    assert str(os.path.realpath(real)) in caught.value.message and "outside" in caught.value.message
    assert "Nothing was changed" in caught.value.hint
    assert victim_intact(outside)


def test_zshrc_linked_inside_the_home_is_supported_and_named(home, env, capsys):
    (home / "dotfiles").mkdir()
    (home / "dotfiles" / "zshrc").write_bytes(CUSTOM_ZSHRC)
    os.symlink("dotfiles/zshrc", home / ".zshrc")
    before = snapshot(home)
    code, out, _ = run(["--theme", "tokyo", "--yes"], capsys)
    assert code == 0 and "~/.zshrc is a link to ~/dotfiles/zshrc" in out
    assert (home / ".zshrc").is_symlink() and b"glowup" in (home / "dotfiles" / "zshrc").read_bytes()
    code, out, _ = run(["undo"], capsys)
    assert code == 0 and "All undone." in out
    assert snapshot(home) == before


# ---- oversized and deeply nested files -------------------------------------


def _timed(command, capsys):
    started = time.monotonic()
    result = run(command, capsys)
    return result, time.monotonic() - started


@pytest.mark.parametrize("which", ["manifest.json", MARKER_NAME])
@pytest.mark.parametrize("shape", ["deep", "huge", "many"])
def test_absurd_files_are_refused_quickly(home, env, capsys, which, shape):
    make_custom_zshrc(home)
    apply(env)
    path = home / ".glowup" / which
    if shape == "deep":
        junk = "[" * 200_000 + "]" * 200_000
    elif shape == "huge":
        junk = '{"changes": [], "pad": "' + "x" * 3_000_000 + '"}'
    else:
        entry = record(home)["changes"][0]
        junk = json.dumps({"version": 4, "changes": [entry] * 20_000})
    prefix = SIGNATURE if which == MARKER_NAME else ""
    path.write_text(prefix + junk)
    for command in (["status"], ["undo"], ["repair"], ["--theme", "dawn", "--yes"]):
        (code, out, err), seconds = _timed(command, capsys)
        assert seconds < 10, (command, seconds)
        assert "RecursionError" not in out + err and "unexpected" not in err, (command, err)
    assert b"alias gs='git status'" in (home / ".zshrc").read_bytes()


# ---- backups glowup did not record --------------------------------------------


def test_a_file_of_yours_in_the_backups_folder_is_kept(home, env, capsys):
    make_custom_zshrc(home)
    apply(env)
    (home / ".glowup" / "backups" / "005-notes.txt").write_text("my notes")
    (home / ".glowup" / "backups" / "notes.txt").write_text("more notes")
    code, out, _ = run(["undo"], capsys)
    assert code == 0 and "All undone" not in out
    assert (home / KEPT_DIR / "005-notes.txt").read_text() == "my notes"
    assert (home / KEPT_DIR / "notes.txt").read_text() == "more notes"
    assert (home / ".zshrc").read_bytes() == CUSTOM_ZSHRC


def test_an_altered_backup_is_kept_not_deleted(home, env, capsys):
    make_custom_zshrc(home)
    apply(env)
    backup = next((home / ".glowup" / "backups").iterdir())
    backup.write_text("something I wrote into the backup\n")
    with open(home / ".zshrc", "ab") as handle:
        handle.write(b"export LATER=1\n")
    code, out, _ = run(["undo"], capsys)
    assert code == 0
    assert (home / KEPT_DIR / backup.name).read_text() == "something I wrote into the backup\n"


# ---- the README ----------------------------------------------------------------------------


def test_readme_says_what_repair_really_does_with_fonts():
    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text()
    answer = readme.split("**I deleted `~/.glowup` by hand.**")[1].split("\n\n")[0]
    assert "font" in answer and "leaves" in answer and "removes the marked block, glowup's font files" not in answer


@pytest.mark.skipif(not os.path.exists("/usr/libexec/PlistBuddy"), reason="needs macOS PlistBuddy")
def test_what_plistbuddy_does_to_a_settings_file(tmp_path):
    """A scratch file only. Its key delete removes that one entry, and saves
    the file as XML where it had been binary. The README says so."""
    import subprocess

    scratch = tmp_path / "scratch.plist"
    with open(scratch, "wb") as handle:
        plistlib.dump({"Window Settings": {"Glowup Tokyo": {"a": 1}, "Basic": {"b": 2}}}, handle, fmt=plistlib.FMT_BINARY)
    subprocess.run(["/usr/libexec/PlistBuddy", "-c", 'Delete ":Window Settings:Glowup Tokyo"', str(scratch)], check=True)
    raw = scratch.read_bytes()
    assert plistlib.loads(raw) == {"Window Settings": {"Basic": {"b": 2}}}
    assert not raw.startswith(b"bplist")


def test_undo_from_apples_terminal_says_to_restart_it(home, env, capsys):
    make_terminal_prefs(home)
    apply(env)
    code, out, _ = run(["undo"], capsys)
    assert code == 0 and "Quit Terminal (Cmd-Q)" in out
