"""Turn "this theme, on this machine" into a list of planned changes.

Nothing in this file writes anything. It only describes what would happen,
which is what makes `--dry-run` trustworthy: the dry run and the real run
are built from the same Plan.
"""
from __future__ import annotations

import json
import os
import shlex
import stat
import sys
from importlib import resources
from pathlib import Path
from typing import AbstractSet, Callable, Dict, List

from . import terminals
from .engine import KEPT_DIR, AppendBlock, Plan, WriteFile, locate_block
from .env import Env
from .errors import GlowupError
from .fsutil import sha256
from .prefs import terminal_running
from .targets import FONT_FILES, ZSHRC_BODY, confine  # noqa: F401
from .themes import Theme

def _assets():
    return resources.files("glowup") / "assets"


def load_assets() -> Dict[str, bytes]:
    """Read every bundled file and check it against the recorded checksum.

    glowup never downloads anything. The font and the two zsh plugins ship
    inside the package, and this check makes sure they are the exact files
    that were vendored.
    """
    root = _assets()
    try:
        sums = json.loads((root / "checksums.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise GlowupError(
            "glowup's own files look incomplete.", "Install glowup again."
        ) from exc
    files: Dict[str, bytes] = {}
    for rel, want in sums.items():
        node = root
        for part in rel.split("/"):
            node = node / part
        try:
            data = node.read_bytes()
        except OSError as exc:
            raise GlowupError(
                f"A bundled file is missing ({rel}).", "Install glowup again."
            ) from exc
        if sha256(data) != want:
            raise GlowupError(
                f"A bundled file does not match its checksum ({rel}), so glowup stopped.",
                "Nothing was changed. Install glowup again.",
            )
        files[rel] = data
    return files


def launcher_script() -> bytes:
    """A two-line script that runs this copy of glowup.

    It lets `glowup undo` work from the new prompt even when glowup was
    installed somewhere that is not on the PATH.
    """
    return f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -m glowup "$@"\n'.encode("utf-8")


def check_editable(env: Env, path: Path) -> None:
    """Refuse, clearly and before anything changes, to edit a protected file."""
    shown = env.pretty(path)
    confine(env, path)
    if path.is_symlink() and not path.exists():
        raise GlowupError(
            f"{shown} is a link to a file that does not exist, so glowup left it alone.",
            "Fix or remove the link, then run glowup again. Nothing was changed.",
        )
    if not path.exists():
        return
    if not path.is_file():
        raise GlowupError(f"{shown} is not an ordinary file, so glowup left it alone.",
                          "Nothing was changed.")
    flags = getattr(path.stat(), "st_flags", 0)
    locked = flags & (getattr(stat, "UF_IMMUTABLE", 0) | getattr(stat, "SF_IMMUTABLE", 0))
    if locked or not os.access(str(path), os.W_OK):
        raise GlowupError(
            f"{shown} is read-only, so glowup will not change it.",
            "If you want glowup to add its lines, unlock the file first "
            f"(chmod u+w {shown}; in Finder: Get Info, untick Locked). Nothing was changed.",
        )


def build_plan(env: Env, theme: Theme, ours: AbstractSet[str] = frozenset(), switching: bool = False) -> Plan:
    """Describe the changes for this theme.

    ``ours`` lists paths that a current glowup setup created. When switching
    themes that setup is undone first, so those paths count as absent.
    """

    def exists(path: Path) -> bool:
        return (path.exists() or path.is_symlink()) and str(path) not in ours

    if env.platform not in ("darwin", "linux"):
        raise GlowupError(
            "glowup works on macOS (and partly on Linux) for now.",
            "On Windows, try it inside WSL.",
        )

    assets = load_assets()
    plan = Plan(theme_key=theme.key)

    # 1. glowup's own folder: prompt, plugins, licences.
    plan.state_files["init.zsh"] = assets["zsh/init.zsh"]
    plan.state_files["theme"] = (theme.key + "\n").encode("utf-8")
    plan.state_files["launcher"] = launcher_script()
    plan.state_modes["launcher"] = 0o755
    plan.state_files["licenses/JetBrainsMono-Nerd-Font-OFL.txt"] = assets["fonts/OFL.txt"]
    for rel, data in assets.items():
        if rel.startswith("plugins/"):
            plan.state_files[rel] = data

    # 2. the font. A font file that is already there is never replaced.
    for name in FONT_FILES:
        dest = env.fonts_dir / name
        confine(env, dest)
        if exists(dest):
            plan.notes.append(f"{env.pretty(dest)} is already installed, so it is left alone.")
            continue
        plan.changes.append(
            WriteFile(
                path=dest,
                data=assets[f"fonts/{name}"],
                group="Font",
                summary=f"add {name} (JetBrainsMono Nerd Font, open licence)",
            )
        )

    # 3. the shell.
    if not env.zshrc.parent.is_dir():
        raise GlowupError(
            f"The folder for your zsh settings ({env.zshrc.parent}) does not exist.",
            "Check the ZDOTDIR setting, then run glowup again. Nothing was changed.",
        )
    check_editable(env, env.zshrc)
    if env.zshrc.is_symlink():
        plan.notes.append(
            f"{env.pretty(env.zshrc)} is a link to {env.pretty(Path(os.path.realpath(str(env.zshrc))))}. glowup adds "
            "its lines to that file, and undo restores that file exactly. The link itself is not changed."
        )
    plan.changes.append(
        AppendBlock(
            path=env.zshrc,
            body=ZSHRC_BODY,
            group="Shell",
            summary=(
                "add 4 marked lines to the end (a backup is kept)"
                if exists(env.zshrc)
                else "create it with 4 marked lines"
            ),
        )
    )
    if env.shell and not env.shell.endswith("zsh"):
        plan.notes.append(
            f"Your shell is {env.shell.rsplit('/', 1)[-1]}, and glowup's prompt is for zsh. "
            "The colours and font still apply. glowup never changes your shell for you."
        )
    try:
        existing = env.zshrc.read_text(encoding="utf-8", errors="replace")
    except OSError:
        existing = ""
    if str(env.zshrc) in ours:
        existing = ""  # the current setup created it, and it goes away first
    found_block = locate_block(existing)
    if switching and found_block is not None:
        # The block of the setup that is about to be undone does not count.
        existing = existing[: found_block[0]] + existing[found_block[1]:]
    if existing.strip() == "":
        # A brand-new shell setup: turn on a few friendlier options. Someone
        # who already has a .zshrc keeps exactly the options they chose.
        plan.state_files["fresh"] = b"glowup created your .zshrc, so it also turns on auto_cd and no_beep.\n"
    else:
        plan.notes.append(
            "You already have a .zshrc, so glowup leaves your shell options as you set them."
        )
    for marker, label in (
        ("oh-my-zsh", "oh-my-zsh"),
        ("starship init", "starship"),
        ("powerlevel10k", "powerlevel10k"),
        ("p10k", "powerlevel10k"),
    ):
        if marker in existing:
            plan.notes.append(
                f"You already use {label}, so your prompt is kept and glowup's welcome message stays off. "
                "glowup adds the font, colours, suggestions and aliases."
            )
            break
    else:
        if "PROMPT=" in existing or "PS1=" in existing:
            plan.notes.append("Your .zshrc sets its own prompt, so glowup keeps yours.")
    if locate_block(existing) is not None:
        plan.notes.append(
            "A marked glowup block is already in your .zshrc. It will be replaced. If it holds lines of "
            f"your own, the file as it is now is also saved in ~/{KEPT_DIR}, and undo puts those lines back."
        )

    # 4. every terminal app we find.
    found: List[str] = []
    for terminal in terminals.ALL:
        skipped = terminal.skip_reason(env)
        if skipped:
            plan.notes.append(skipped)
            continue
        if terminal.detect(env):
            found.append(terminal.label)
            for change in terminal.plan(env, theme, exists):
                confine(env, change.path)
                if isinstance(change, AppendBlock):
                    check_editable(env, change.path)
                plan.changes.append(change)
            if isinstance(terminal, terminals.TerminalApp):
                # Kept in glowup's folder so the profile can be imported by hand.
                plan.state_files[f"{theme.profile_name}.terminal"] = terminal.profile_file(theme)
            if isinstance(terminal, terminals.TerminalApp):
                step = terminal.next_step(theme, None if env.sandbox else terminal_running())
            else:
                step = terminal.next_step(theme)
            if step:
                plan.next_steps.append(step)
    if not found:
        plan.notes.append(
            "No supported terminal app was found (Terminal, iTerm2, Ghostty), so only the "
            "font and shell are set up. Pick the font 'JetBrainsMono Nerd Font' in your terminal's settings."
        )
    return plan


Exists = Callable[[Path], bool]
