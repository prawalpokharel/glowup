"""Shared fixtures.

Safety first: every test runs with GLOWUP_HOME pointing at a throwaway
folder, and with HOME pointing at a second, empty "decoy" folder. If any
code path ever ignored GLOWUP_HOME it would write into the decoy, and the
test would fail, instead of touching the real home of whoever runs the suite.
"""
from __future__ import annotations

import os
import plistlib
import stat
import subprocess
from pathlib import Path

import pytest

from glowup.env import Env


def snapshot(root: Path) -> dict:
    """Everything observable about a folder tree: names, kinds, bytes, modes, mtimes."""
    result = {}
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        for name in dirnames + filenames:
            path = Path(dirpath) / name
            rel = str(path.relative_to(root))
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode):
                result[rel] = ("link", os.readlink(path))
            elif stat.S_ISDIR(info.st_mode):
                result[rel] = ("dir", stat.S_IMODE(info.st_mode))
            else:
                result[rel] = ("file", stat.S_IMODE(info.st_mode), path.read_bytes(), info.st_mtime_ns)
    return result


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    decoy = tmp_path / "decoy-real-home"
    home.mkdir()
    decoy.mkdir()
    monkeypatch.setenv("GLOWUP_HOME", str(home))
    monkeypatch.setenv("HOME", str(decoy))
    monkeypatch.setenv("GLOWUP_PLATFORM", "darwin")
    monkeypatch.setenv("NO_COLOR", "1")
    # The Apple Terminal step only runs for someone who is in Apple's Terminal.
    monkeypatch.setenv("TERM_PROGRAM", "Apple_Terminal")
    monkeypatch.delenv("ZDOTDIR", raising=False)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    yield home
    assert list(decoy.iterdir()) == [], "something was written outside GLOWUP_HOME"


@pytest.fixture
def home(isolated_home) -> Path:
    return isolated_home


@pytest.fixture
def env(home) -> Env:
    made = Env.from_environment()
    assert made.sandbox and made.home == home.resolve()
    return made


@pytest.fixture
def no_subprocess(monkeypatch):
    """Fail the test if glowup starts any other program."""

    def refuse(*args, **kwargs):
        raise AssertionError(f"glowup tried to run a program in a sandbox: {args}")

    monkeypatch.setattr(subprocess, "run", refuse)
    monkeypatch.setattr(subprocess, "Popen", refuse)


# ---- ready-made "existing setups" ------------------------------------------------

CUSTOM_ZSHRC = (
    b"# my own setup\n"
    b'export PATH="$HOME/bin:$PATH"\n'
    b"alias gs='git status'\n"
    b"alias ll='ls -la --mine'\n"
    b"\n"
    b"function mkcd() { mkdir -p \"$1\" && cd \"$1\" }\n"
)


def make_empty(home: Path) -> None:
    pass


def make_custom_zshrc(home: Path) -> None:
    (home / ".zshrc").write_bytes(CUSTOM_ZSHRC)
    os.chmod(home / ".zshrc", 0o600)
    os.utime(home / ".zshrc", ns=(1_600_000_000_000_000_000, 1_600_000_000_123_456_789))


def make_awkward_zshrc(home: Path) -> None:
    # No trailing newline, Windows line endings, and bytes that are not valid UTF-8.
    (home / ".zshrc").write_bytes(b"export A=1\r\nexport B='\xff\xfe caf\xe9'\r\nalias x=y")


def make_symlinked_zshrc(home: Path) -> None:
    dotfiles = home / "dotfiles"
    dotfiles.mkdir()
    (dotfiles / "zshrc").write_bytes(CUSTOM_ZSHRC)
    os.symlink("dotfiles/zshrc", home / ".zshrc")


def make_terminal_prefs(home: Path, fmt=plistlib.FMT_BINARY) -> None:
    prefs = home / "Library" / "Preferences"
    prefs.mkdir(parents=True)
    data = {
        "Default Window Settings": "Basic",
        "Startup Window Settings": "Basic",
        "SecureKeyboardEntry": False,
        "Window Settings": {
            "Basic": {"name": "Basic", "type": "Window Settings", "Font": b"\x00\x01\x02"},
            "My Custom": {"name": "My Custom", "columnCount": 132},
        },
    }
    with open(prefs / "com.apple.Terminal.plist", "wb") as handle:
        plistlib.dump(data, handle, fmt=fmt)


def make_terminal_prefs_xml(home: Path) -> None:
    make_terminal_prefs(home, fmt=plistlib.FMT_XML)


def make_everything(home: Path) -> None:
    """A lived-in home: custom shell, Terminal prefs, iTerm2, Ghostty, fonts."""
    make_custom_zshrc(home)
    make_terminal_prefs(home)
    fonts = home / "Library" / "Fonts"
    fonts.mkdir(parents=True)
    (fonts / "SomeOtherFont.ttf").write_bytes(b"not really a font")
    # The user already has a file with the same name as one glowup ships.
    (fonts / "JetBrainsMonoNerdFont-Regular.ttf").write_bytes(b"the user's own copy")
    iterm = home / "Library" / "Application Support" / "iTerm2" / "DynamicProfiles"
    iterm.mkdir(parents=True)
    (iterm / "work.json").write_text('{"Profiles": []}\n')
    ghostty = home / ".config" / "ghostty"
    ghostty.mkdir(parents=True)
    (ghostty / "config").write_text("font-family = Menlo\ntheme = dark:nord,light:latte\n")
    (home / "Documents").mkdir()
    (home / "Documents" / "notes.txt").write_text("leave me alone\n")


def make_ghostty_no_config(home: Path) -> None:
    (home / ".config" / "ghostty").mkdir(parents=True)
    (home / "Applications" / "iTerm.app").mkdir(parents=True)


SCENARIOS = {
    "empty-home": make_empty,
    "custom-zshrc": make_custom_zshrc,
    "awkward-zshrc": make_awkward_zshrc,
    "symlinked-zshrc": make_symlinked_zshrc,
    "terminal-prefs-binary": make_terminal_prefs,
    "terminal-prefs-xml": make_terminal_prefs_xml,
    "everything": make_everything,
    "ghostty-and-iterm-fresh": make_ghostty_no_config,
}
