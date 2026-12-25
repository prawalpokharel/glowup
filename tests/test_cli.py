from __future__ import annotations

import io
import sys

import pytest

from conftest import make_everything, snapshot
from glowup import cli
from glowup.env import Env
from glowup.errors import GlowupError


def run(args, capsys, stdin=""):
    old = sys.stdin
    sys.stdin = io.StringIO(stdin)
    try:
        code = cli.main(args)
    finally:
        sys.stdin = old
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_dry_run_lists_every_change_and_changes_nothing(home, capsys, no_subprocess):
    make_everything(home)
    before = snapshot(home)
    code, out, _ = run(["--dry-run", "--theme", "catppuccin"], capsys)
    assert code == 0
    assert snapshot(home) == before
    for expected in (
        "~/.zshrc",
        "# >>> glowup >>>",
        "~/Library/Fonts/JetBrainsMonoNerdFont-Bold.ttf",
        "~/Library/Preferences/com.apple.Terminal.plist",
        "Default Window Settings",
        "DynamicProfiles/glowup.json",
        "~/.config/ghostty/config",
        "theme = glowup-catppuccin",
        "~/.glowup",
        "init.zsh",
        "Dry run: nothing was changed.",
    ):
        assert expected in out, expected
    # The user's own copy of the Regular font is left alone, and the plan says so.
    assert "already installed" in out


def test_apply_status_undo(home, capsys, no_subprocess):
    make_everything(home)
    before = snapshot(home)

    code, out, _ = run(["status"], capsys)
    assert code == 0 and "not set up" in out

    code, out, _ = run(["--theme", "tokyo", "--yes"], capsys)
    assert code == 0 and "Done." in out and "glowup undo" in out

    code, out, _ = run(["status"], capsys)
    assert code == 0 and "Tokyo Night" in out and "~/.zshrc" in out

    code, out, _ = run(["undo", "--dry-run"], capsys)
    assert code == 0 and "nothing was changed" in out
    assert (home / ".glowup").exists()

    code, out, _ = run(["undo"], capsys)
    assert code == 0 and "All undone" in out
    assert snapshot(home) == before

    code, out, _ = run(["undo"], capsys)
    assert code == 0 and "Nothing to undo" in out


def test_switching_themes_from_the_cli(home, capsys):
    make_everything(home)
    before = snapshot(home)
    assert run(["--theme", "tokyo", "--yes"], capsys)[0] == 0
    code, out, _ = run(["--theme", "dawn", "--yes"], capsys)
    assert code == 0 and "first undoes" in out
    assert (home / ".config/ghostty/themes/glowup-dawn").exists()
    assert not (home / ".config/ghostty/themes/glowup-tokyo").exists()
    assert (home / ".zshrc").read_text().count("# >>> glowup >>>") == 1
    assert run(["undo"], capsys)[0] == 0
    assert snapshot(home) == before


def test_same_theme_twice_is_a_no_op(home, capsys):
    run(["--theme", "tokyo", "--yes"], capsys)
    mid = snapshot(home)
    code, out, _ = run(["--theme", "tokyo", "--yes"], capsys)
    assert code == 0 and "Nothing to do" in out
    assert snapshot(home) == mid


def test_saying_no_changes_nothing(home, capsys, monkeypatch):
    make_everything(home)
    before = snapshot(home)
    monkeypatch.setattr(sys.stdin.__class__, "isatty", lambda self: True, raising=False)
    answers = iter(["n"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    monkeypatch.setattr(cli.sys, "stdin", type("Tty", (), {"isatty": lambda self: True})())
    code = cli.main(["--theme", "tokyo"])
    out = capsys.readouterr().out
    assert code == 0 and "Nothing was changed" in out
    assert snapshot(home) == before


def test_interactive_pick_and_confirm(home, capsys, monkeypatch):
    answers = iter(["3", "y"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    monkeypatch.setattr(cli.sys, "stdin", type("Tty", (), {"isatty": lambda self: True})())
    code = cli.main([])
    out = capsys.readouterr().out
    assert code == 0 and "Pick a look" in out and "Dracula" in out
    assert (home / ".glowup" / "theme").read_text() == "dracula\n"


def test_without_a_keyboard_it_refuses_instead_of_guessing(home, capsys):
    before = snapshot(home)
    code, _, err = run(["--theme", "tokyo"], capsys)
    assert code == 1 and "--yes" in err
    assert snapshot(home) == before


def test_unknown_theme_is_a_friendly_error(home, capsys):
    code, _, err = run(["--theme", "hotdog", "--yes"], capsys)
    assert code == 1
    assert "no theme called 'hotdog'" in err and "tokyo" in err
    assert "Traceback" not in err
    assert not (home / ".glowup").exists()


def test_unsupported_platform(home, capsys, monkeypatch):
    monkeypatch.setenv("GLOWUP_PLATFORM", "win32")
    code, _, err = run(["--yes"], capsys)
    assert code == 1 and "macOS" in err
    assert not any(home.iterdir())


def test_themes_command(capsys):
    code, out, _ = run(["themes"], capsys)
    assert code == 0
    for key in ("tokyo", "catppuccin", "dracula", "gruvbox", "dawn"):
        assert key in out


def test_glowup_home_must_be_a_folder(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GLOWUP_HOME", str(tmp_path / "nope"))
    code, _, err = run(["status"], capsys)
    assert code == 1 and "not a folder" in err


def test_glowup_home_may_not_be_the_real_home(tmp_path, monkeypatch):
    monkeypatch.setenv("GLOWUP_HOME", str(tmp_path / "decoy-real-home"))
    with pytest.raises(GlowupError):
        Env.from_environment()


def test_sandbox_ignores_zdotdir_and_xdg(home, tmp_path, monkeypatch):
    monkeypatch.setenv("ZDOTDIR", str(tmp_path / "elsewhere"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "elsewhere2"))
    env = Env.from_environment()
    assert env.zshrc == home.resolve() / ".zshrc"
    assert env.config_dir == home.resolve() / ".config"
