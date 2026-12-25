"""Clean up when the undo record is missing, unreadable or not to be trusted.

Normally `glowup undo` replays the undo record and restores everything
exactly. If that record is gone (deleted by hand, or the computer lost
power at the worst moment), this module is the way out.

It never guesses from names. It removes only what it can prove is glowup's:

* a marked block whose lines are exactly the ones glowup writes;
* a file that glowup's own signed list (written into ``~/.glowup`` before
  anything else) says glowup planned to create, and whose contents are
  still exactly glowup's;
* the Terminal profile that list names.

Everything else is left where it is, and the report says so. A font that
merely looks like glowup's, with no proof glowup installed it, stays.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from .engine import (
    BLOCK_START,
    KEPT_DIR,
    MARKER_NAME,
    AppendBlock,
    Engine,
    UndoLine,
    UndoReport,
    _decode,
    _encode,
    dismantle,
    locate_block,
    shielded,
)
from .env import Env
from .errors import GlowupError
from .fsutil import (
    is_real_dir,
    overwrite_in_place,
    read_bytes,
    read_regular,
    remove_file,
    remove_if_empty,
    sha256,
    truncate_to,
)
from .expected import expected_files
from .prefs import DefaultsPrefs, FilePrefs, parse_plist
from .targets import (
    FONT_FILES,
    PREFS_PROFILES_KEY,
    PREFS_TOP_KEYS,
    PROFILE_NAMES,
    TERMINAL_DOMAIN,
    confine,
    ghostty_configs,
    known_blocks,
    ghostty_dir,
    iterm_profiles_dir,
    stored_to_path,
    terminal_plist,
)
from .terminals import ghostty as ghostty_mod
from .terminals import iterm2 as iterm2_mod
from .terminals import terminal_app
from .themes import THEMES


def _backups_for(env: Env, name: str) -> List[bytes]:
    """Saved originals of a file called ``name``, newest first."""
    folder = env.state_dir / "backups"
    found = []
    if is_real_dir(folder):
        for child in sorted(folder.iterdir(), reverse=True):
            if child.name[3:] == "-" + name and child.name[:3].isdigit():
                data = read_regular(child)
                if data is not None:
                    found.append(data)
    return found


def _inside(env: Env, path: Path, lines: List[UndoLine]) -> bool:
    try:
        confine(env, path)
    except GlowupError as exc:
        lines.append(UndoLine(env.pretty(path), exc.message, ok=False))
        return False
    return True


def _clean_text_file(
    env: Env, path: Path, known_blocks: List[str], created: bool, lines: List[UndoLine]
) -> None:
    """Take glowup's exact block out of a config file. Any other block is left alone."""
    current = read_bytes(path)
    if current is None or not _inside(env, path, lines):
        return
    shown = env.pretty(path)
    text = _decode(current)
    originals = _backups_for(env, path.name)

    for block in known_blocks:
        if text.count(block) != 1:
            continue
        at = text.find(block)
        start = at - 1 if text[max(at - 2, 0):at] == "\n\n" else at  # the blank line glowup put in front
        cleaned = _encode(text[:start] + text[at + len(block):])
        for original in originals:
            # A saved original that matches what is left, give or take the
            # final newline, is the exact file from before.
            if original.rstrip(b"\n") == cleaned.rstrip(b"\n"):
                cleaned = original
                break
        if cleaned == b"" and created:
            remove_file(path)
            lines.append(UndoLine(shown, "removed (glowup had created it, and it held only glowup's lines)"))
        elif cleaned == b"":
            overwrite_in_place(path, b"")
            lines.append(UndoLine(shown, "glowup's lines removed; the file is now empty and was left in place"))
        else:
            overwrite_in_place(path, cleaned)
            lines.append(UndoLine(shown, "glowup's lines removed"))
        return

    # A block that was cut off half-way by a killed run.
    for original in originals:
        tail = current[len(original):]
        if current.startswith(original) and tail and any(
            _encode(sep + block).startswith(tail) for block in known_blocks for sep in ("", "\n", "\n\n")
        ):
            truncate_to(path, len(original))
            lines.append(UndoLine(shown, "restored from its backup"))
            return
    start = text.rfind(BLOCK_START)
    if start >= 0 and any(block.startswith(text[start:]) for block in known_blocks):
        if created and start == 0:
            remove_file(path)
            lines.append(UndoLine(shown, "removed (glowup had only begun to write it)"))
        else:
            truncate_to(path, len(_encode(text[:start])))
            lines.append(UndoLine(shown, "glowup's unfinished lines removed"))
        return
    if locate_block(text) is not None:
        lines.append(
            UndoLine(
                shown,
                "has a marked block that is not exactly what glowup writes, so it was left as it is "
                "(delete the lines between the markers yourself if you do not want them)",
            )
        )


def _clean_created_files(env: Env, marker: Dict[str, Any], expected: Dict[str, bytes], lines: List[UndoLine]) -> None:
    for stored, digest in marker.get("creates", {}).items():
        path = stored_to_path(env, stored)
        if not (path.exists() or path.is_symlink()) or not _inside(env, path, lines):
            continue
        shown = env.pretty(path)
        data = read_regular(path)
        wanted = expected.get(digest)
        if data is not None and wanted is not None and wanted.startswith(data):
            remove_file(path)
            lines.append(UndoLine(shown, "removed (glowup's record shows it added this file, and it is unchanged)"))
        else:
            lines.append(UndoLine(shown, "was changed after glowup added it, so it was left alone"))
    for stored in reversed(marker.get("new_dirs", [])):
        remove_if_empty([stored_to_path(env, stored)])


def _report_unproven(env: Env, marker: Optional[Dict[str, Any]], expected: Dict[str, bytes], lines: List[UndoLine]) -> None:
    """Files that are identical to glowup's, but that nothing proves glowup installed."""
    proven = {str(stored_to_path(env, stored)) for stored in (marker or {}).get("creates", {})}
    places = [env.fonts_dir / name for name in FONT_FILES]
    for folder, pattern in ((ghostty_dir(env) / "themes", "glowup-*"), (iterm_profiles_dir(env), "glowup*.json")):
        if is_real_dir(folder):
            places += sorted(folder.glob(pattern))
    for path in places:
        data = read_regular(path)
        if data is None or str(path) in proven or sha256(data) not in expected:
            continue
        lines.append(
            UndoLine(
                env.pretty(path),
                "is the same as the file glowup ships, but nothing shows that glowup put it there, "
                "so it was left alone (delete it yourself if you do not want it)",
            )
        )


def _clean_terminal_settings(env: Env, engine: Engine, marker: Optional[Dict[str, Any]], lines: List[UndoLine]) -> None:
    if env.platform != "darwin":
        return
    path = terminal_plist(env)
    shown = env.pretty(path)
    saved: Optional[Dict[str, Any]] = None
    originals = _backups_for(env, path.name)
    for original in originals:
        saved = parse_plist(original)
        if saved is not None:
            break

    if env.sandbox:
        current = read_bytes(path)
        if current is None or not _inside(env, path, lines):
            return
        data = parse_plist(current)
        if data is None:
            if originals:
                overwrite_in_place(path, originals[0])
                lines.append(UndoLine(shown, "was half-written, restored from its backup"))
            else:
                lines.append(UndoLine(shown, "is damaged and there is no backup, so it was left alone", ok=False))
            return
    else:
        data = DefaultsPrefs(TERMINAL_DOMAIN, path).read()

    profiles = dict(data.get(PREFS_PROFILES_KEY) or {})
    exact = {theme.profile_name: terminal_app.build_profile(theme) for theme in THEMES.values()}
    named = set((marker or {}).get("profiles", []))
    before = (saved or {}).get(PREFS_PROFILES_KEY) or {}
    ours: List[str] = []
    for name in sorted(PROFILE_NAMES & set(profiles)):
        if name in before and profiles[name] == before[name]:
            continue  # it was there before glowup ran
        if profiles[name] == exact[name]:
            ours.append(name)  # exactly what glowup writes
        elif name in named:
            ours.append(name)  # glowup's record names it; it was edited since
            lines.append(UndoLine(shown, engine._keep_profile(name, profiles[name])))
        else:
            lines.append(
                UndoLine(
                    shown,
                    f'has a profile called "{name}" that is not exactly what glowup writes, and nothing shows '
                    "glowup added it, so it was left alone (remove it in Terminal > Settings > Profiles)",
                )
            )
    if not ours:
        return
    for name in ours:
        if name in before:
            profiles[name] = before[name]
        else:
            del profiles[name]

    changes: Dict[str, Any] = {PREFS_PROFILES_KEY: profiles if profiles else None}  # None means delete
    guessed = False
    for key in PREFS_TOP_KEYS:
        if data.get(key) not in ours:
            continue  # points somewhere else: the user's own choice
        if saved is not None:
            changes[key] = saved.get(key)
        elif profiles:
            changes[key] = "Basic"
            guessed = True
        else:
            changes[key] = None

    if env.sandbox:
        for key, value in changes.items():
            if value is None:
                data.pop(key, None)
            else:
                data[key] = value
        if data == {}:
            remove_file(path)
        elif saved is not None and data == saved:
            overwrite_in_place(path, originals[0])  # the saved original, byte for byte
        else:
            overwrite_in_place(path, FilePrefs(path).render(data))
    else:
        backend = DefaultsPrefs(TERMINAL_DOMAIN, path)
        for name in ours:  # one entry at a time: no other profile is written
            if name in before:
                backend.dict_add(PREFS_PROFILES_KEY, name, before[name])
            else:
                backend.delete_entry(PREFS_PROFILES_KEY, name)
        for key, value in changes.items():
            if key == PREFS_PROFILES_KEY:
                if value is None and not backend.read().get(key):
                    backend.delete_top(key)
            elif value is None:
                backend.delete_top(key)
            else:
                backend.set_top(key, value)
    lines.append(UndoLine(shown, "glowup's profile removed"))
    if guessed:
        lines.append(
            UndoLine(
                shown,
                'your earlier default profile is not known, so it was set to "Basic" '
                "(change it in Terminal > Settings > Profiles)",
            )
        )


def repair(env: Env) -> UndoReport:
    """Remove what is provably glowup's. Used when there is no usable undo record."""
    with shielded():
        return _repair(env)


def _repair(env: Env) -> UndoReport:
    engine = Engine(env)
    kind, _ = engine.inspect()
    if kind == "ok":
        raise GlowupError("The undo record is fine, so there is nothing to repair.", "Use `glowup undo`.")
    if kind == "foreign":
        raise engine.refusal(kind)
    marker = engine.marker if kind in ("orphan", "invalid") else None
    lines: List[UndoLine] = []
    expected = expected_files()
    new_files = {str(stored_to_path(env, stored)) for stored in (marker or {}).get("new_files", {})}

    # 1. marked blocks that are exactly glowup's
    for config in [env.zshrc] + ghostty_configs(env):
        _clean_text_file(env, config, known_blocks(env, config), str(config) in new_files, lines)

    # 2. files glowup's own record says it created
    if marker is not None:
        _clean_created_files(env, marker, expected, lines)
    _report_unproven(env, marker, expected, lines)

    # 3. the Terminal profile
    try:
        _clean_terminal_settings(env, engine, marker, lines)
    except GlowupError as exc:
        lines.append(UndoLine("Terminal settings", exc.message, ok=False))

    report = UndoReport(lines=lines, exact=False)
    if not report.ok:
        return report

    # 4. glowup's own folder, keeping any original that is not back in place
    state = env.state_dir
    if kind == "empty":
        remove_file(state / MARKER_NAME)
        remove_if_empty([state])
    elif marker is not None:
        try:
            dismantle(env, marker, {}, set(), lines)
        except OSError as exc:
            kept = env.pretty(env.home / KEPT_DIR)
            lines.append(
                UndoLine(
                    env.pretty(state),
                    f"could not be cleared, because a file of yours in it could not be moved to {kept} "
                    f"({exc.strerror or exc}). If {kept} is a link to somewhere outside your home folder, "
                    "remove the link and run this again",
                    ok=False,
                )
            )
            return report
        if state.exists():
            lines.append(UndoLine(env.pretty(state), "could not be removed", ok=False))
            return report
        lines.append(UndoLine(env.pretty(state), "removed"))
    return report
