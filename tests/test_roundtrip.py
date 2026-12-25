"""The promise: apply followed by undo leaves the home folder byte-identical."""
from __future__ import annotations

import os
import plistlib
from pathlib import Path

import pytest

from conftest import CUSTOM_ZSHRC, SCENARIOS, make_custom_zshrc, make_everything, make_terminal_prefs, snapshot
from glowup.engine import BLOCK_END, BLOCK_START, Engine
from glowup.env import Env
from glowup.errors import GlowupError
from glowup.planner import build_plan
from glowup.themes import THEMES


def apply(env, theme="tokyo"):
    engine = Engine(env)
    engine.apply(build_plan(env, THEMES[theme]))
    return engine


@pytest.mark.parametrize("theme", list(THEMES))
@pytest.mark.parametrize("scenario", list(SCENARIOS))
def test_apply_then_undo_is_byte_identical(home, env, no_subprocess, scenario, theme):
    SCENARIOS[scenario](home)
    before = snapshot(home)

    apply(env, theme)
    during = snapshot(home)
    assert during != before
    assert ".glowup/manifest.json" in during

    report = Engine(env).undo()
    assert report.ok
    assert snapshot(home) == before


@pytest.mark.parametrize("scenario", ["empty-home", "everything"])
def test_roundtrip_on_linux(home, monkeypatch, no_subprocess, scenario):
    monkeypatch.setenv("GLOWUP_PLATFORM", "linux")
    env = Env.from_environment()
    SCENARIOS[scenario](home)
    before = snapshot(home)
    apply(env)
    during = snapshot(home)
    assert ".local/share/fonts/JetBrainsMonoNerdFont-Bold.ttf" in during
    # Terminal.app settings are a macOS thing and must not be touched on Linux.
    assert during.get("Library/Preferences/com.apple.Terminal.plist") == before.get(
        "Library/Preferences/com.apple.Terminal.plist"
    )
    Engine(env).undo()
    assert snapshot(home) == before


def test_what_apply_actually_changes(home, env):
    make_everything(home)
    before = snapshot(home)
    apply(env, "dracula")
    after = snapshot(home)

    changed = {k for k in set(before) | set(after) if before.get(k) != after.get(k)}
    outside_glowup = {k for k in changed if not k.startswith(".glowup")}
    assert outside_glowup == {
        ".zshrc",
        "Library/Fonts/JetBrainsMonoNerdFont-Bold.ttf",
        "Library/Preferences/com.apple.Terminal.plist",
        "Library/Application Support/iTerm2/DynamicProfiles/glowup.json",
        ".config/ghostty/themes",
        ".config/ghostty/themes/glowup-dracula",
        ".config/ghostty/config",
    }
    # The user's own copy of the font was not replaced.
    assert after["Library/Fonts/JetBrainsMonoNerdFont-Regular.ttf"][2] == b"the user's own copy"


def test_zshrc_is_only_appended_to_inside_markers(home, env):
    make_custom_zshrc(home)
    apply(env)
    text = (home / ".zshrc").read_bytes()
    assert text.startswith(CUSTOM_ZSHRC)
    added = text[len(CUSTOM_ZSHRC):].decode()
    assert added.startswith("\n" + BLOCK_START + "\n")
    assert added.endswith(BLOCK_END + "\n")
    assert "sudo" not in added and "curl" not in added
    assert os.stat(home / ".zshrc").st_mode & 0o777 == 0o600


def test_every_modified_file_has_a_backup(home, env):
    make_everything(home)
    before = snapshot(home)
    engine = apply(env)
    backed_up = 0
    for entry in engine.manifest["changes"]:
        assert not Path(entry["path"]).is_absolute()   # stored relative to the home folder
        if entry["existed"]:
            backed_up += 1
            assert (home / ".glowup" / entry["backup"]).read_bytes() == before[entry["path"]][2]
    assert backed_up == 3   # .zshrc, Terminal settings, Ghostty config


def test_switching_theme_then_undo_restores_the_original(home, env):
    make_everything(home)
    before = snapshot(home)
    apply(env, "tokyo")
    Engine(env).undo()
    apply(env, "gruvbox")
    Engine(env).undo()
    assert snapshot(home) == before


def test_undo_twice_and_undo_with_nothing_applied(home, env):
    make_custom_zshrc(home)
    before = snapshot(home)
    assert Engine(env).undo().nothing_to_undo
    apply(env)
    Engine(env).undo()
    assert Engine(env).undo().nothing_to_undo
    assert snapshot(home) == before


def test_undo_keeps_edits_made_after_apply(home, env):
    make_custom_zshrc(home)
    apply(env)
    text = (home / ".zshrc").read_bytes()
    edited = b"# added on top later\n" + text + b"export LATER=1\n"
    (home / ".zshrc").write_bytes(edited)

    report = Engine(env).undo()
    assert report.ok
    assert (home / ".zshrc").read_bytes() == b"# added on top later\n" + CUSTOM_ZSHRC + b"export LATER=1\n"
    assert not (home / ".glowup").exists()


def test_undo_when_user_added_to_a_zshrc_glowup_created(home, env):
    apply(env)
    with open(home / ".zshrc", "ab") as handle:
        handle.write(b"export MINE=1\n")
    Engine(env).undo()
    assert (home / ".zshrc").read_bytes() == b"export MINE=1\n"


def test_undo_keeps_a_terminal_default_the_user_changed_later(home, env):
    make_terminal_prefs(home)
    apply(env)
    path = home / "Library" / "Preferences" / "com.apple.Terminal.plist"
    with open(path, "rb") as handle:
        data = plistlib.load(handle)
    assert data["Default Window Settings"] == "Glowup Tokyo"
    assert "Glowup Tokyo" in data["Window Settings"]
    data["Default Window Settings"] = "My Custom"
    data["NewKeyFromTerminal"] = 42
    with open(path, "wb") as handle:
        plistlib.dump(data, handle, fmt=plistlib.FMT_BINARY)

    Engine(env).undo()
    with open(path, "rb") as handle:
        after = plistlib.load(handle)
    assert after["Default Window Settings"] == "My Custom"   # theirs, kept
    assert after["Startup Window Settings"] == "Basic"        # ours, restored
    assert "Glowup Tokyo" not in after["Window Settings"]
    assert after["NewKeyFromTerminal"] == 42
    assert set(after["Window Settings"]) == {"Basic", "My Custom"}


def test_failure_half_way_rolls_everything_back(home, env, monkeypatch):
    make_everything(home)
    before = snapshot(home)

    def boom(self, change):
        raise OSError("disk full")

    monkeypatch.setattr(Engine, "_apply_prefs", boom)
    with pytest.raises(GlowupError):
        apply(env)
    assert snapshot(home) == before


def test_interrupt_half_way_rolls_everything_back(home, env, monkeypatch):
    make_custom_zshrc(home)
    before = snapshot(home)

    def interrupted(self, change):
        raise KeyboardInterrupt

    monkeypatch.setattr(Engine, "_apply_block", interrupted)
    with pytest.raises(KeyboardInterrupt):
        apply(env)
    assert snapshot(home) == before


def test_crash_without_rollback_can_still_be_undone(home, env, monkeypatch):
    """Simulate the process dying mid-change: the write-ahead manifest is enough."""
    make_everything(home)
    before = snapshot(home)

    def die(self, change):
        raise RuntimeError("power cut")

    with monkeypatch.context() as patch:
        patch.setattr(Engine, "_rollback", lambda self: (False, []))  # the rollback never ran
        patch.setattr(Engine, "_apply_prefs", die)
        with pytest.raises(RuntimeError):
            apply(env)
    assert snapshot(home) != before

    Engine(env).undo()
    assert snapshot(home) == before


def test_refuses_a_glowup_folder_it_did_not_create(home, env):
    (home / ".glowup").mkdir()
    (home / ".glowup" / "mine.txt").write_text("hello")
    before = snapshot(home)
    with pytest.raises(GlowupError):
        apply(env)
    assert snapshot(home) == before


def test_damaged_or_deleted_backups_do_not_stop_undo(home, env):
    """Undo must not depend on the backups folder surviving."""
    make_everything(home)
    before = snapshot(home)
    apply(env)
    for child in (home / ".glowup" / "backups").iterdir():
        child.unlink()
    report = Engine(env).undo()
    assert report.ok
    after = snapshot(home)
    # Text files are rebuilt exactly by removing what was appended.
    assert after[".zshrc"] == before[".zshrc"]
    assert after[".config/ghostty/config"] == before[".config/ghostty/config"]
    assert not (home / ".glowup").exists()


def test_same_named_user_files_are_never_overwritten(home, env):
    """A user's own glowup.json or glowup-tokyo is left alone."""
    profiles = home / "Library" / "Application Support" / "iTerm2" / "DynamicProfiles"
    profiles.mkdir(parents=True)
    (profiles / "glowup.json").write_text("my own file with the same name")
    themes = home / ".config" / "ghostty" / "themes"
    themes.mkdir(parents=True)
    (themes / "glowup-tokyo").write_text("background = #000000\n")
    before = snapshot(home)

    apply(env)
    assert (profiles / "glowup.json").read_text() == "my own file with the same name"
    assert (profiles / "glowup-2.json").exists()
    assert (themes / "glowup-tokyo").read_text() == "background = #000000\n"
    assert "theme = glowup-tokyo-2" in (home / ".config/ghostty/config").read_text()

    assert Engine(env).undo().ok
    assert snapshot(home) == before


# ---- text before and after the block stay separate lines ----


@pytest.mark.parametrize(
    "original",
    [b'alias gs="git status"', b'alias gs="git status"\n', b"", b"a\r\nb"],
    ids=["no-final-newline", "final-newline", "empty", "crlf-no-final-newline"],
)
def test_undo_after_appending_to_zshrc_keeps_lines_separate(home, env, original):
    (home / ".zshrc").write_bytes(original)
    apply(env)
    added = b'export NVM_DIR="$HOME/.nvm"\n'
    with open(home / ".zshrc", "ab") as handle:
        handle.write(added)

    report = Engine(env).undo()
    assert report.ok and not report.exact       # honest: the file is not the original
    text = (home / ".zshrc").read_bytes()
    assert b"glowup" not in text
    if original.endswith(b"\n") or not original:
        assert text == original + added
    else:
        assert text == original + b"\n" + added
    assert b'status"export' not in text


def test_undo_is_exact_when_nothing_was_added(home, env):
    (home / ".zshrc").write_bytes(b'alias gs="git status"')
    before = snapshot(home)
    apply(env)
    report = Engine(env).undo()
    assert report.ok and report.exact
    assert snapshot(home) == before


# ---- hard links and extended attributes ----


def test_hard_linked_zshrc_stays_linked(home, env, tmp_path):
    target = tmp_path / "dotfiles-repo-zshrc"
    target.write_bytes(CUSTOM_ZSHRC)
    os.link(target, home / ".zshrc")
    inode = os.stat(home / ".zshrc").st_ino

    apply(env)
    assert os.stat(home / ".zshrc").st_ino == inode
    assert os.stat(home / ".zshrc").st_nlink == 2
    assert b"glowup" in target.read_bytes()       # both names see the change

    assert Engine(env).undo().exact
    assert os.stat(home / ".zshrc").st_ino == inode
    assert os.stat(home / ".zshrc").st_nlink == 2
    assert target.read_bytes() == CUSTOM_ZSHRC


@pytest.mark.skipif(not hasattr(os, "listxattr") and not Path("/usr/bin/xattr").exists(), reason="no xattr tool")
def test_extended_attributes_survive(home, env):
    import subprocess

    make_custom_zshrc(home)
    path = str(home / ".zshrc")

    def set_attr():
        if hasattr(os, "setxattr"):
            os.setxattr(path, "user.glowup.test", b"keep me")
        else:
            subprocess.run(["/usr/bin/xattr", "-w", "com.example.test", "keep me", path], check=True)

    def get_attr():
        if hasattr(os, "getxattr"):
            return os.getxattr(path, "user.glowup.test")
        return subprocess.run(["/usr/bin/xattr", "-p", "com.example.test", path],
                              capture_output=True, check=True).stdout.strip()

    try:
        set_attr()
    except OSError:
        pytest.skip("this filesystem has no extended attributes")
    before = snapshot(home)
    apply(env)
    assert get_attr() == b"keep me"
    assert Engine(env).undo().exact
    assert get_attr() == b"keep me"
    assert snapshot(home) == before


# ---- read-only files ----


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write a read-only file, so there is nothing to refuse")
def test_read_only_zshrc_is_refused_before_anything_changes(home, env):
    make_custom_zshrc(home)
    os.chmod(home / ".zshrc", 0o444)
    before = snapshot(home)
    with pytest.raises(GlowupError) as caught:
        apply(env)
    assert "read-only" in caught.value.message
    assert snapshot(home) == before


def test_a_write_that_fails_half_way_is_a_plain_message_and_rolls_back(home, env, monkeypatch):
    from glowup import engine as engine_module

    make_everything(home)
    before = snapshot(home)

    def denied(path, data):
        raise PermissionError(1, "Operation not permitted", str(path))

    monkeypatch.setattr(engine_module, "append_in_place", denied)
    with pytest.raises(GlowupError) as caught:
        apply(env)
    assert "could not write" in caught.value.message and ".zshrc" in caught.value.message
    assert snapshot(home) == before
