"""The short, fixed list of places glowup may ever change.

The undo record is a file on disk, and a file on disk can be damaged or
edited. So glowup never acts on a path just because the record names it.
Every path is checked here first:

* it must be one of the known targets below, with the kind of change that
  belongs there (a new file, a marked block, or settings keys);
* the folder it sits in must really be inside the home folder, after
  following any links;
* a linked file (a ``.zshrc`` kept in a dotfiles folder, say) must point
  at a file that is itself inside the home folder.

The exact lines glowup writes into config files are defined here too, so
that undo and repair can recognise them byte for byte, whatever a record
on disk claims.

Anything else is refused before a single byte changes.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import List, Optional

from .env import Env
from .errors import GlowupError
from .themes import THEMES

FONT_FILES = ["JetBrainsMonoNerdFont-Regular.ttf", "JetBrainsMonoNerdFont-Bold.ttf"]
TERMINAL_DOMAIN = "com.apple.Terminal"
PROFILE_NAMES = frozenset(theme.profile_name for theme in THEMES.values())
PREFS_TOP_KEYS = ("Default Window Settings", "Startup Window Settings")
PREFS_PROFILES_KEY = "Window Settings"

BLOCK_START = "# >>> glowup >>>"
BLOCK_END = "# <<< glowup <<<"
FONT_FAMILY = "JetBrainsMono Nerd Font"
FONT_SIZE = 14

# The lines for ~/.zshrc. The shell setup is one single command group, so a
# copy that was cut short anywhere does not parse. It is loaded only if it is
# there and zsh can parse it. A damaged copy costs one line of advice and can
# never break opening a terminal.
ZSHRC_BODY = (
    "# Added by glowup. Remove with: glowup undo\n"
    'if [ -r "$HOME/.glowup/init.zsh" ]; then\n'
    '  if zsh -n "$HOME/.glowup/init.zsh" 2>/dev/null; then source "$HOME/.glowup/init.zsh"\n'
    '  else [[ -o interactive ]] && print -u2 "glowup: its shell setup is damaged and was skipped. Fix: glowup repair"\n'
    "  fi\n"
    "fi"
)


def make_block(body: str) -> str:
    return f"{BLOCK_START}\n{body.rstrip()}\n{BLOCK_END}\n"


def ghostty_block_body(theme_file_name: str) -> str:
    return "\n".join(
        [
            "# Added by glowup. Remove with: glowup undo",
            f"theme = {theme_file_name}",
            # An empty value clears any font chosen earlier in the file.
            'font-family = ""',
            f'font-family = "{FONT_FAMILY}"',
            f"font-size = {FONT_SIZE}",
        ]
    )


_ITERM_NAME = re.compile(r"glowup(-[1-9][0-9]{0,2})?\.json")
_GHOSTTY_THEME = re.compile(
    "(" + "|".join(re.escape(theme.slug) for theme in THEMES.values()) + r")(-[1-9][0-9]{0,2})?"
)


def terminal_plist(env: Env) -> Path:
    return env.preferences_dir / f"{TERMINAL_DOMAIN}.plist"


def iterm_profiles_dir(env: Env) -> Path:
    return env.home / "Library" / "Application Support" / "iTerm2" / "DynamicProfiles"


def ghostty_dir(env: Env) -> Path:
    return env.config_dir / "ghostty"


def ghostty_configs(env: Env) -> List[Path]:
    return [ghostty_dir(env) / "config.ghostty", ghostty_dir(env) / "config"]


def kind_for(env: Env, path: Path) -> Optional[str]:
    """Which kind of change glowup may make at ``path``, or None for "none at all"."""
    path = Path(path)
    if path.parent == env.fonts_dir and path.name in FONT_FILES:
        return "file"
    if path == env.zshrc or path in ghostty_configs(env):
        return "block"
    if path == terminal_plist(env):
        return "prefs"
    if path.parent == iterm_profiles_dir(env) and _ITERM_NAME.fullmatch(path.name):
        return "file"
    if path.parent == ghostty_dir(env) / "themes" and _GHOSTTY_THEME.fullmatch(path.name):
        return "file"
    return None


def known_blocks(env: Env, path: Path) -> List[str]:
    """Every marked block glowup can write into the config file at ``path``."""
    if Path(path) == env.zshrc:
        return [make_block(ZSHRC_BODY)]
    if Path(path) in ghostty_configs(env):
        return [
            make_block(ghostty_block_body(f"{theme.slug}{suffix}"))
            for theme in THEMES.values()
            for suffix in [""] + [f"-{n}" for n in range(2, 10)]
        ]
    return []


def roots(env: Env) -> List[Path]:
    """The folders glowup may write under."""
    found = [env.home]
    if not env.sandbox:
        found += [root for root in (env.zdotdir, env.xdg_config) if root is not None]
    return found


def _roots(env: Env) -> List[str]:
    roots = [env.home]
    if not env.sandbox:
        roots += [root for root in (env.zdotdir, env.xdg_config) if root is not None]
    return [os.path.realpath(str(root)) for root in roots]


def _inside(real: str, roots: List[str]) -> bool:
    return any(real == root or real.startswith(root.rstrip(os.sep) + os.sep) for root in roots)


def stays_inside(env: Env, path: Path) -> bool:
    """Is the real location of ``path`` inside the home folder?"""
    return _inside(os.path.realpath(str(path)), _roots(env))


def confine(env: Env, path: Path) -> None:
    """Refuse a path whose real location is outside the home folder."""
    path = Path(path)
    shown = env.pretty(path)
    if not _inside(os.path.realpath(str(path.parent)), _roots(env)):
        raise GlowupError(
            f"{shown} is reached through a link that leads outside "
            f"{'the test folder' if env.sandbox else 'your home folder'}, so glowup will not touch it.",
            "Nothing was changed.",
        )
    if path.is_symlink() and not stays_inside(env, path):
        where = "the GLOWUP_HOME test folder" if env.sandbox else "your home folder"
        raise GlowupError(
            f"{shown} is a link to {os.path.realpath(str(path))}, which is outside {where}. "
            "glowup only changes files inside it, so it left this one alone.",
            "Nothing was changed. If you keep your settings somewhere else on purpose, add glowup's lines "
            "to that file yourself (`glowup --dry-run` prints them).",
        )


def stored_to_path(env: Env, stored: object) -> Path:
    """Turn a path from the undo record into a real path, or refuse it."""
    if not isinstance(stored, str) or not stored or "\x00" in stored:
        raise ValueError("a path that is not text")
    parts = Path(stored).parts
    if ".." in parts:
        raise ValueError(f"a path that climbs out with '..' ({stored})")
    path = Path(stored)
    if not path.is_absolute():
        return env.home / path
    return path
