"""Stuck states and honest reporting."""
from __future__ import annotations

import plistlib

import pytest

from conftest import CUSTOM_ZSHRC, make_custom_zshrc, make_everything, make_terminal_prefs, snapshot
from glowup import cli
from glowup.engine import KEPT_DIR, MARKER_NAME, SIGNATURE, Engine
from glowup.planner import build_plan
from glowup.themes import THEMES
from test_cli import run


def apply(env, theme="tokyo"):
    Engine(env).apply(build_plan(env, THEMES[theme]))


def write_marker(home, text='{"key": "' + "0" * 64 + '", "state_files": {}, "creates": {}}'):
    """What a run leaves when it is killed right after proving the folder is its own."""
    (home / ".glowup").mkdir(exist_ok=True)
    (home / ".glowup" / MARKER_NAME).write_text(SIGNATURE + text)


def test_empty_glowup_home_is_an_error_not_the_real_home(monkeypatch, capsys):
    monkeypatch.setenv("GLOWUP_HOME", "")
    for command in (["status"], ["--dry-run"], ["undo"]):
        code, out, err = run(command, capsys)
        assert code == 1 and "set but empty" in err, (out, err)


@pytest.mark.parametrize("cut", [0, 10, len(SIGNATURE), len(SIGNATURE) + 5])
def test_a_run_killed_as_it_started_leaves_nothing_stuck(home, capsys, cut):
    """Only an empty folder, or the first bytes of glowup's own marker."""
    make_custom_zshrc(home)
    before = snapshot(home)
    (home / ".glowup").mkdir()
    if cut:
        (home / ".glowup" / MARKER_NAME).write_text((SIGNATURE + '{"state_files": {}}')[:cut])
    code, out, _ = run(["status"], capsys)
    assert code == 0 and "not set up" in out
    code, out, _ = run(["undo"], capsys)
    assert code == 0 and "Nothing to undo" in out
    assert snapshot(home) == before


@pytest.mark.parametrize("leftover", [[], ["backups", "plugins"]])
def test_glowup_folder_without_a_record_is_not_a_dead_end(home, capsys, leftover):
    """A kill in the first steps of apply, or the last steps of undo, leaves this."""
    make_custom_zshrc(home)
    before = snapshot(home)
    write_marker(home)
    for name in leftover:
        (home / ".glowup" / name).mkdir()

    code, out, _ = run(["status"], capsys)
    assert code == 1 and "glowup repair" in out and "as you left it" not in out

    code, out, _ = run(["undo"], capsys)
    assert code == 0 and "Cleaned up" in out and "All undone" not in out
    assert snapshot(home) == before


def test_apply_cleans_up_a_cut_off_run_first(home, capsys):
    make_custom_zshrc(home)
    write_marker(home)
    code, out, _ = run(["--theme", "tokyo", "--yes"], capsys)
    assert code == 0 and "cut off" in out and "Done." in out
    assert (home / ".glowup" / "manifest.json").exists()


def test_a_folder_glowup_did_not_make_is_left_alone(home, capsys):
    (home / ".glowup").mkdir()
    (home / ".glowup" / "my-notes.txt").write_text("mine")
    before = snapshot(home)
    for command in (["undo"], ["repair"], ["--theme", "tokyo", "--yes"]):
        code, _, err = run(command, capsys)
        assert code == 1 and "no proof that glowup made it" in err
    code, out, _ = run(["status"], capsys)
    assert code == 0 and "will not touch it" in out
    assert snapshot(home) == before


@pytest.mark.parametrize("damage", ["deleted", "corrupt", "truncated"])
def test_lost_or_damaged_record_is_repaired_from_signatures(home, env, capsys, damage):
    make_everything(home)
    before = snapshot(home)
    apply(env, "dracula")
    record = home / ".glowup" / "manifest.json"
    if damage == "deleted":
        record.unlink()
    elif damage == "corrupt":
        record.write_text("{ this is not json")
    else:
        record.write_bytes(record.read_bytes()[:200])

    code, out, _ = run(["status"], capsys)
    assert code == 1 and "glowup repair" in out

    code, out, _ = run(["undo"], capsys)
    assert code == 0, out
    assert "careful clean-up" in out and "All undone" not in out
    after = snapshot(home)
    # Everything glowup added is gone, and every file it changed is back to its bytes.
    assert not (home / ".glowup").exists()
    for name in (".zshrc", ".config/ghostty/config", "Library/Preferences/com.apple.Terminal.plist",
                 "Library/Fonts/JetBrainsMonoNerdFont-Regular.ttf"):
        assert after[name][:3] == before[name][:3], name
    added = {k for k in after if k not in before}
    assert added == set()
    assert "Library/Fonts/JetBrainsMonoNerdFont-Bold.ttf" not in after


def test_repair_without_backups_says_what_it_could_not_know(home, env, capsys):
    make_terminal_prefs(home)
    make_custom_zshrc(home)
    apply(env)
    import shutil

    shutil.rmtree(home / ".glowup" / "backups")
    (home / ".glowup" / "manifest.json").unlink()

    code, out, _ = run(["repair"], capsys)
    assert code == 0
    assert 'set to "Basic"' in out and "not known" in out
    assert (home / ".zshrc").read_bytes() == CUSTOM_ZSHRC
    with open(home / "Library/Preferences/com.apple.Terminal.plist", "rb") as handle:
        data = plistlib.load(handle)
    assert data["Default Window Settings"] == "Basic"
    assert set(data["Window Settings"]) == {"Basic", "My Custom"}
    assert not (home / ".glowup").exists()


def test_repair_keeps_an_original_it_could_not_put_back(home, env, capsys):
    make_custom_zshrc(home)
    apply(env)
    (home / ".glowup" / "manifest.json").unlink()
    # The user rewrote their .zshrc completely after glowup ran.
    (home / ".zshrc").write_text("# brand new file\n")
    code, out, _ = run(["repair"], capsys)
    assert code == 0 and KEPT_DIR in out
    saved = list((home / KEPT_DIR).iterdir())
    assert len(saved) == 1 and saved[0].read_bytes() == CUSTOM_ZSHRC
    assert (home / ".zshrc").read_text() == "# brand new file\n"


def test_repair_on_a_clean_home_finds_nothing(home, capsys):
    make_custom_zshrc(home)
    before = snapshot(home)
    code, out, _ = run(["repair"], capsys)
    assert code == 0 and "Nothing of glowup's was found" in out
    assert snapshot(home) == before


def test_undo_never_claims_success_it_did_not_check(home, env, capsys, monkeypatch):
    """If something is still there after undo, say so and keep the record."""
    make_everything(home)
    apply(env)
    with monkeypatch.context() as patch:
        patch.setattr(Engine, "_undo_file", lambda self, entry: "removed")   # a lie: nothing is removed
        code, out, _ = run(["undo"], capsys)
    assert code == 1
    assert "All undone" not in out and "is still there after undo" in out
    assert (home / ".glowup" / "manifest.json").exists()
    # With the real code back, the same record still undoes cleanly.
    assert run(["undo"], capsys)[0] == 0


def test_undo_message_matches_what_happened(home, env, capsys):
    make_custom_zshrc(home)
    apply(env)
    code, out, _ = run(["undo"], capsys)
    assert code == 0 and "All undone." in out and "checked" in out

    apply(env)
    with open(home / ".zshrc", "ab") as handle:
        handle.write(b"export LATER=1\n")
    code, out, _ = run(["undo"], capsys)
    assert code == 0 and "All undone" not in out and "your later edits were kept" in out
    assert not (home / KEPT_DIR).exists()      # nothing was lost, so nothing needed keeping


def test_unfinished_run_is_reported_and_undone(home, env, capsys, monkeypatch):
    make_everything(home)
    before = snapshot(home)
    with monkeypatch.context() as patch:
        patch.setattr(Engine, "_rollback", lambda self: (False, []))   # the rollback never ran

        def die(self, change):
            raise RuntimeError("power cut")

        patch.setattr(Engine, "_apply_prefs", die)
        with pytest.raises(RuntimeError):
            apply(env)
    code, out, _ = run(["status"], capsys)
    assert "did not finish" in out
    code, out, _ = run(["--theme", "dawn", "--yes"], capsys)       # the next start cleans up first
    assert code == 0 and "cut off" in out
    assert run(["undo"], capsys)[0] == 0
    assert snapshot(home) == before
