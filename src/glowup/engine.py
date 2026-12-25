"""The safety core: every change goes through an undo record, and undo replays it backwards.

Rules this file enforces:

* **Proof of ownership.** The first thing written into ``~/.glowup`` is a
  small signed file listing what glowup is about to put there. A folder
  without that file is never treated as glowup's, whatever it contains.
* **Write-ahead.** What is about to change, and what the result should be,
  is saved to ``~/.glowup/manifest.json`` *before* the change is made. A run
  that is killed at any moment can therefore still be undone.
* **The record is not trusted.** It is a file on disk, so it is checked
  before use: only the known targets in ``targets.py`` are ever touched,
  and only inside the home folder.
* **Backup first.** A file is copied into ``~/.glowup/backups/`` before it is
  touched.
* **Never replace, never delete what is yours.** New files are created only
  where nothing exists. Anything of yours that undo cannot put back in
  place is moved to ``~/glowup-kept-files``, which glowup never deletes.
* **Undo is exact, and checked.** Undo puts back the original bytes,
  permissions and timestamps, then verifies the result before it reports
  success.
* **Interruptions roll back.** Ctrl-C, a closed window (SIGHUP) and a
  polite kill (SIGTERM) all undo whatever had been done so far.
"""
from __future__ import annotations

import contextlib
import datetime as _dt
import hashlib
import hmac
import json
import os
import plistlib
import re
import secrets
import signal
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple, Union

from . import __version__
from .env import Env
from .errors import GlowupError
from . import fsutil
from .fsutil import (
    append_in_place,
    is_real_dir,
    make_dir,
    missing_parents,
    move_aside,
    overwrite_in_place,
    read_bytes,
    read_regular,
    remove_file,
    remove_if_empty,
    set_mode,
    set_times,
    sha256,
    temp_base,
    truncate_to,
    write_complete,
    write_new,
)
from .prefs import (
    MAX_ARGUMENT_BYTES,
    DefaultsPrefs,
    FilePrefs,
    decode_value,
    delete_key,
    encode_value,
    get_key,
    parse_plist,
    set_key,
    value_size,
)
from .targets import (
    BLOCK_END,
    BLOCK_START,
    PREFS_PROFILES_KEY,
    PREFS_TOP_KEYS,
    PROFILE_NAMES,
    TERMINAL_DOMAIN,
    confine,
    ghostty_configs,
    kind_for,
    known_blocks,
    make_block,
    roots,
    stored_to_path,
    terminal_plist,
)

MANIFEST_VERSION = 4

# The proof that ~/.glowup is glowup's own folder: a file that starts with
# this exact line, followed by the list of what glowup planned to write.
MARKER_NAME = "glowup-owner"
SIGNATURE = "glowup state folder / format 1 / 6f1c2a4e-5b7d-4c8e-9a10-676c6f777570\n"
MANIFEST_NAME = "manifest.json"
# Limits on the two files glowup reads back from disk. Its own are far
# smaller. Anything bigger is not glowup's work and is not parsed.
MAX_RECORD_BYTES = 2_000_000
MAX_ENTRIES = 64
# Files zsh itself creates in the folder while you use the terminal.
RUNTIME_FILES = frozenset({"cache/zcompdump", "cache/zcompdump.zwc"})
# Where anything of yours goes that undo cannot put back in place. glowup
# adds to this folder and never deletes from it.
KEPT_DIR = "glowup-kept-files"

_HEX64 = re.compile(r"[0-9a-f]{64}")
_BACKUP_NAME = re.compile(r"[0-9]{3}-[^/]+")


# ---- interruptions -------------------------------------------------------------


class Interrupted(KeyboardInterrupt):
    """The run was told to stop (window closed, or `kill`). Treated like Ctrl-C."""


_STOP_SIGNALS = [signal.SIGINT] + [
    getattr(signal, name) for name in ("SIGHUP", "SIGTERM") if hasattr(signal, name)
]


def install_signal_handlers() -> None:
    """Make SIGHUP and SIGTERM behave like Ctrl-C, so the run can roll back."""

    def stop(signum: int, _frame: Any) -> None:
        raise Interrupted(signum)

    for sig in _STOP_SIGNALS[1:]:
        try:
            signal.signal(sig, stop)
        except (ValueError, OSError):  # not the main thread, or not allowed
            pass


@contextlib.contextmanager
def shielded() -> Iterator[None]:
    """Ignore stop signals for a moment, so putting things back cannot be cut short."""
    saved = {}
    for sig in _STOP_SIGNALS:
        try:
            saved[sig] = signal.signal(sig, signal.SIG_IGN)
        except (ValueError, OSError):
            pass
    try:
        yield
    finally:
        for sig, handler in saved.items():
            try:
                signal.signal(sig, handler)
            except (ValueError, OSError):
                pass


# ---- planned changes (pure data, nothing happens until Engine.apply) ---------


@dataclass
class WriteFile:
    """Create a new file. glowup never replaces a file that is already there."""

    path: Path
    data: bytes
    group: str
    summary: str


@dataclass
class AppendBlock:
    """Append a marked block of lines to a text config file."""

    path: Path
    body: str
    group: str
    summary: str

    @property
    def block(self) -> str:
        return make_block(self.body)


@dataclass
class SetPrefs:
    """Set keys in a macOS preferences domain."""

    domain: str
    path: Path
    edits: List[Tuple[Tuple[str, ...], Any]]
    group: str
    summary: str


Change = Union[WriteFile, AppendBlock, SetPrefs]


@dataclass
class Plan:
    theme_key: str
    state_files: Dict[str, bytes] = field(default_factory=dict)
    state_modes: Dict[str, int] = field(default_factory=dict)
    changes: List[Change] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    next_steps: List[str] = field(default_factory=list)


# ---- text helpers ------------------------------------------------------------


def _decode(data: bytes) -> str:
    # surrogateescape keeps any odd bytes in a user's file intact.
    return data.decode("utf-8", "surrogateescape")


def _encode(text: str) -> bytes:
    return text.encode("utf-8", "surrogateescape")


def locate_block(text: str) -> Optional[Tuple[int, int]]:
    """Where a marked block sits: a start marker at the beginning of a line
    with an end marker after it. Markers in the wrong order are not a block."""
    start = -1
    while True:
        start = text.find(BLOCK_START, start + 1)
        if start < 0:
            return None
        if start == 0 or text[start - 1] == "\n":
            break
    end = text.find(BLOCK_END, start + len(BLOCK_START))
    if end < 0:
        return None
    end += len(BLOCK_END)
    if text[end:end + 1] == "\n":
        end += 1
    return start, end


def cut_out(text: str, piece: str) -> str:
    """Remove ``piece`` (which occurs exactly once), keeping what was before
    and after it on separate lines."""
    before, after = text.split(piece)
    if before and after and not before.endswith("\n"):
        return before + "\n" + after
    return before + after


class _Invalid(Exception):
    """The undo record holds something glowup never writes."""


# ---- results -------------------------------------------------------------------


@dataclass
class UndoLine:
    path: str
    outcome: str
    ok: bool = True


@dataclass
class UndoReport:
    lines: List[UndoLine] = field(default_factory=list)
    nothing_to_undo: bool = False
    exact: bool = True  # every file is byte-for-byte as it was before glowup

    @property
    def ok(self) -> bool:
        return all(line.ok for line in self.lines)


def read_marker(env: Env) -> Tuple[str, Optional[Dict[str, Any]]]:
    """Look for glowup's proof of ownership in ~/.glowup.

    ``valid``    the signed file is there and complete.
    ``partial``  the start of it is there (a run was killed while writing it).
    ``absent``   no such file.
    ``bad``      a file of that name that glowup did not write.
    """
    path = env.state_dir / MARKER_NAME
    raw = read_regular(path)
    if raw is None:
        return ("bad" if path.exists() or path.is_symlink() else "absent"), None
    signature = SIGNATURE.encode("ascii")
    if not raw.startswith(signature):
        return ("partial" if signature.startswith(raw) else "bad"), None
    try:
        data = _load_json(raw[len(signature):])
    except _Invalid:
        return "bad", None
    except (ValueError, UnicodeDecodeError):
        return "partial", None
    try:
        if not isinstance(data, dict):
            raise _Invalid("not a list of files")
        if not isinstance(data.get("key"), str) or not _HEX64.fullmatch(data["key"]):
            raise _Invalid("no key")
        for rel, digest in _table(data, "state_files").items():
            parts = Path(rel).parts
            if not rel or Path(rel).is_absolute() or ".." in parts or not _HEX64.fullmatch(str(digest)):
                raise _Invalid("a file name glowup never uses")
        for stored, digest in _table(data, "creates").items():
            if kind_for(env, stored_to_path(env, stored)) != "file" or not _HEX64.fullmatch(str(digest)):
                raise _Invalid("a target glowup never writes")
        profiles = data.get("profiles", [])
        if not isinstance(profiles, list) or not set(profiles) <= PROFILE_NAMES:
            raise _Invalid("a profile name glowup never uses")
        targets = [stored_to_path(env, stored) for stored in data["creates"]] if "creates" in data else []
        for stored, digest in _table(data, "new_files").items():
            path = stored_to_path(env, stored)
            if kind_for(env, path) not in ("block", "prefs") or not _HEX64.fullmatch(str(digest)):
                raise _Invalid("a target glowup never writes")
            targets.append(path)
        targets.append(env.preferences_dir / f"{TERMINAL_DOMAIN}.plist")
        for stored in _listed(data, "new_dirs"):
            path = stored_to_path(env, stored)
            if env.home not in path.parents or not any(path in target.parents for target in targets):
                raise _Invalid("a folder glowup could not have made")
    except (_Invalid, ValueError, TypeError):
        return "bad", None
    return "valid", data


def _safe_mode(mode: Any) -> int:
    """File permissions from the record, never without owner read and write."""
    return ((mode if isinstance(mode, int) and not isinstance(mode, bool) else 0o644) & 0o7777) | 0o600


def _load_json(raw: bytes) -> Any:
    """Parse JSON that glowup wrote earlier, refusing anything far too big or too deep."""
    if len(raw) > MAX_RECORD_BYTES:
        raise _Invalid("it is far larger than anything glowup writes")
    try:
        return json.loads(raw.decode("utf-8"))
    except RecursionError as exc:
        raise _Invalid("it is nested far deeper than anything glowup writes") from exc


def _listed(data: Dict[str, Any], key: str) -> List[str]:
    value = data.get(key, [])
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise _Invalid(f"{key} is not a list")
    return value


def _table(data: Dict[str, Any], key: str) -> Dict[str, Any]:
    value = data.get(key, {})
    if not isinstance(value, dict) or not all(isinstance(k, str) for k in value):
        raise _Invalid(f"{key} is not a table")
    return value


def dismantle(
    env: Env,
    marker: Optional[Dict[str, Any]],
    recorded: Dict[str, str],
    keep_backups: Set[str],
    lines: List[UndoLine],
) -> bool:
    """Take ~/.glowup apart, deleting only what glowup can prove it wrote.

    A file is deleted when its checksum matches the one glowup recorded for
    it (in the signed list, or for a backup in the undo record), or when it
    is a saved original identical to the file that is back in place.
    Anything else (a file you added, or one of glowup's that you changed) is
    moved to ``~/glowup-kept-files`` and reported. Returns True when nothing
    had to be kept.
    """
    state = env.state_dir
    if not state.exists():
        return True
    known = (marker or {}).get("state_files", {})
    kept_dir = env.home / KEPT_DIR
    live = [env.zshrc, terminal_plist(env)] + ghostty_configs(env)
    clean = True

    def ours(prefix: str, name: str, child: Path) -> bool:
        rel = prefix + name
        data = read_regular(child)
        if data is None:
            return False  # a link or something odd: not written by glowup
        if rel in known:
            return sha256(data) == known[rel]
        base = temp_base(name)
        if base is not None:
            # A randomly named temporary file from a run that was killed mid-write.
            return (
                prefix + base in known
                or prefix + base == MANIFEST_NAME
                or (prefix == "backups/" and _BACKUP_NAME.fullmatch(base) is not None)
            )
        if rel in RUNTIME_FILES:
            return True
        if rel == "quiet":
            return data == b""
        if prefix == "backups/" and _BACKUP_NAME.fullmatch(name):
            if name.endswith(".edited"):
                # Only exists so that an interrupted undo can resume.
                return rel[: -len(".edited")] in recorded
            if rel in keep_backups:
                return False
            if rel in recorded:
                return sha256(data) == recorded[rel]
            # Not in the record (the run was killed before it could be noted):
            # safe to drop only if the very same bytes are in place right now.
            return any(path.name == name[4:] and read_bytes(path) == data for path in live)
        return False

    def visit(folder: Path, prefix: str) -> None:
        nonlocal clean
        for child in sorted(folder.iterdir()):
            if prefix == "" and child.name in (MARKER_NAME, MANIFEST_NAME):
                continue
            if is_real_dir(child):
                visit(child, prefix + child.name + "/")
                remove_if_empty([child])
            elif ours(prefix, child.name, child):
                remove_file(child)
            else:
                clean = False
                target = move_aside(child, kept_dir)
                what = "a saved original" if prefix == "backups/" else "a file glowup did not write, or one you changed"
                lines.append(
                    UndoLine(env.pretty(target), f"kept for you ({what}, from {env.pretty(state / prefix / child.name)})")
                )

    visit(state, "")
    # The record and the proof of ownership go last, so that an interruption
    # anywhere above still leaves a folder glowup recognises.
    remove_file(state / MANIFEST_NAME)
    remove_file(state / MARKER_NAME)
    remove_if_empty([state])
    return clean


class Engine:
    def __init__(
        self,
        env: Env,
        prefs_backend: Optional[str] = None,
        scratch_plist: Optional[str] = None,
    ) -> None:
        """``scratch_plist`` exists for the test suite only: it points the
        `defaults`-tool code path at a throwaway settings file."""
        self.env = env
        self.manifest: Dict[str, Any] = {}
        self.marker: Optional[Dict[str, Any]] = None
        self.reason = ""
        self.notices: List[str] = []
        # Inside a sandbox, settings files are edited as plain files. For
        # real, changes go through the system `defaults` tool.
        self.prefs_backend = prefs_backend or ("file" if env.sandbox else "defaults")
        self.scratch_plist = Path(scratch_plist) if scratch_plist else None
        self.domain = scratch_plist or TERMINAL_DOMAIN
        fsutil.set_roots(roots(env))
        if self.prefs_backend == "defaults" and env.sandbox and self.scratch_plist is None:
            # With GLOWUP_HOME set, nothing may ever reach a real app's settings.
            raise GlowupError("A test run (GLOWUP_HOME) never changes real app settings.")

    # -- paths ---------------------------------------------------------------
    # Paths inside the home folder are stored relative to it, so the record
    # stays valid if the home folder is moved or restored from a backup.

    def _rel(self, path: Path) -> str:
        try:
            return str(Path(path).relative_to(self.env.home))
        except ValueError:
            return str(path)

    def _abs(self, stored: str) -> Path:
        return stored_to_path(self.env, stored)

    def _kind_for(self, path: Path) -> Optional[str]:
        if self.scratch_plist is not None and path == self.scratch_plist:
            return "prefs"
        return kind_for(self.env, path)

    def _confine(self, path: Path) -> None:
        if self.scratch_plist is not None and path == self.scratch_plist:
            return
        confine(self.env, path)

    # -- the undo record -----------------------------------------------------

    def inspect(self) -> Tuple[str, Optional[Dict[str, Any]]]:
        """What state is ~/.glowup in?

        ``none``     no folder: glowup is not set up.
        ``empty``    an empty folder, or only the first bytes of glowup's
                     proof of ownership (a run was killed as it started).
        ``ok``       glowup's folder with a usable undo record.
        ``orphan``   glowup's folder, but the record is missing or unreadable.
        ``invalid``  glowup's folder, but the record names something glowup
                     never does. Nothing is done with such a record.
        ``foreign``  a folder that glowup cannot prove it made.

        ``self.reason`` says why, for ``invalid`` and ``foreign``.
        """
        state = self.env.state_dir
        self.reason = ""
        if state.is_symlink():
            self.reason = "it is a link to somewhere else"
            return "foreign", None
        if not state.exists():
            return "none", None
        if not is_real_dir(state):
            self.reason = "it is a file, not a folder"
            return "foreign", None
        try:
            names = sorted(child.name for child in state.iterdir())
        except OSError:
            self.reason = "it cannot be opened"
            return "foreign", None
        if not names:
            return "empty", None
        status, marker = read_marker(self.env)
        if status == "partial" and names == [MARKER_NAME]:
            return "empty", None
        if status != "valid":
            self.reason = "it has no proof that glowup made it"
            return "foreign", None
        self.marker = marker
        backups = state / "backups"
        if (backups.exists() or backups.is_symlink()) and not is_real_dir(backups):
            self.reason = "its backups folder is a link"
            return "invalid", None
        raw = read_regular(self.env.manifest_path)
        if raw is None:
            if self.env.manifest_path.is_symlink():
                self.reason = "its record is a link"
                return "invalid", None
            return "orphan", None
        try:
            data = _load_json(raw)
        except _Invalid as exc:
            self.reason = str(exc)
            return "invalid", None
        except (ValueError, UnicodeDecodeError):
            return "orphan", None
        if not isinstance(data, dict) or not isinstance(data.get("changes"), list):
            return "orphan", None
        if len(data["changes"]) > MAX_ENTRIES:
            self.reason = "it lists far more changes than glowup ever makes"
            return "invalid", None
        if not hmac.compare_digest(str(data.get("seal")), self._seal(data)):
            # Every field is covered by the seal, so any edit at all lands here.
            self.reason = "it was changed after glowup wrote it"
            return "invalid", None
        version = data.get("version", 0)
        if isinstance(version, int) and version > MANIFEST_VERSION:
            raise GlowupError(
                "This setup was made by a newer version of glowup.",
                "Update glowup, then run the command again.",
            )
        try:
            self._validate(data)
        except _Invalid as exc:
            self.reason = str(exc)
            return "invalid", None
        return "ok", data

    def refusal(self, kind: str) -> GlowupError:
        """The plain-English error for a ~/.glowup that glowup will not act on."""
        shown = self.env.pretty(self.env.state_dir)
        if kind == "foreign":
            return GlowupError(
                f"A folder called {shown} already exists, and {self.reason or 'glowup did not make it'}. "
                "glowup only works with a folder it can prove is its own, so it was left alone.",
                "Nothing was changed. Move or rename that folder if you want to use glowup.",
            )
        return GlowupError(
            f"The undo record in {shown} is not as glowup wrote it ({self.reason}), "
            "so glowup did not act on it.",
            "Nothing was changed. `glowup repair` cleans up without relying on the record.",
        )

    def load(self) -> Optional[Dict[str, Any]]:
        return self.inspect()[1]

    def _validate(self, manifest: Dict[str, Any]) -> None:
        """Refuse a record that names anything outside glowup's fixed targets."""
        env = self.env
        for entry in manifest["changes"]:
            if not isinstance(entry, dict):
                raise _Invalid("an entry that is not a change")
            kind = entry.get("kind")
            try:
                path = self._abs(entry.get("path"))
            except ValueError as exc:
                raise _Invalid(str(exc)) from exc
            shown = str(entry.get("path"))
            if Path(os.path.normpath(str(path))) != path or self._kind_for(path) != kind:
                raise _Invalid(f"{shown} is not a place glowup changes")
            try:
                self._confine(path)
            except GlowupError as exc:
                raise _Invalid(exc.message) from exc
            for key in ("existed", "done"):
                if not isinstance(entry.get(key), bool):
                    raise _Invalid(f"{shown} has no clear '{key}' value")
            if kind == "file" and entry["existed"]:
                raise _Invalid(f"{shown} is marked as replaced, and glowup never replaces a file")
            marker = self.marker or {}
            if not entry["existed"]:
                # "glowup created this" must be backed by the signed list written before anything else.
                promised = marker.get("creates", {}).get(entry["path"]) or marker.get("new_files", {}).get(entry["path"])
                if promised is None or promised != entry.get("sha_after"):
                    raise _Invalid(f"{shown} is marked as created by glowup, and glowup's signed list does not say so")
            if kind == "block":
                block, inserted = entry.get("block"), entry.get("inserted")
                if block not in known_blocks(env, path):
                    raise _Invalid(f"{shown} names lines that are not the ones glowup writes")
                if inserted is not None and inserted not in (block, "\n" + block, "\n\n" + block):
                    raise _Invalid(f"{shown} names lines that are not the ones glowup writes")
                if not entry["existed"] and inserted != block:
                    raise _Invalid(f"{shown} names lines that are not the ones glowup writes")
            dirs = entry.get("created_dirs", [])
            if not isinstance(dirs, list):
                raise _Invalid(f"{shown} lists folders in a form glowup never writes")
            for stored in dirs:
                try:
                    directory = self._abs(stored)
                except ValueError as exc:
                    raise _Invalid(str(exc)) from exc
                roots = [env.home] + ([] if env.sandbox else [r for r in (env.zdotdir, env.xdg_config) if r])
                below = any(root in directory.parents or (root != env.home and root == directory) for root in roots)
                if directory not in path.parents or not below:
                    raise _Invalid(f"{stored} is not a folder glowup could have made for {shown}")
            backup = entry.get("backup")
            if backup is not None:
                wanted = f"backups/{str(backup)[8:11]}-{path.name}"
                if backup != wanted or not _BACKUP_NAME.fullmatch(str(backup)[8:]):
                    raise _Invalid(f"{shown} points at a backup name glowup never uses")
            if entry["existed"] and backup is None and entry.get("backend") != "defaults":
                raise _Invalid(f"{shown} has no backup recorded")
            for key in ("sha_before", "sha_after"):
                value = entry.get(key)
                if value is not None and not (isinstance(value, str) and _HEX64.fullmatch(value)):
                    raise _Invalid(f"{shown} has a checksum that is not a checksum")
            for key in ("size_before", "mode", "atime_ns", "mtime_ns"):
                if key in entry and (not isinstance(entry[key], int) or isinstance(entry[key], bool) or entry[key] < 0):
                    raise _Invalid(f"{shown} has a number that is not a number")
            if entry["existed"] and backup is not None and not isinstance(entry.get("size_before"), int):
                raise _Invalid(f"{shown} has no size recorded")
            for key in ("inserted", "block", "replaced"):
                if entry.get(key) is not None and not isinstance(entry[key], str):
                    raise _Invalid(f"{shown} has text that is not text")
            if kind != "prefs":
                continue
            if entry.get("backend") != self.prefs_backend:
                raise _Invalid(
                    "it asks for real app settings to be changed during a test run"
                    if env.sandbox
                    else "it names a settings method glowup does not use here"
                )
            if entry.get("domain") != self.domain:
                raise _Invalid("it names an app whose settings glowup never changes")
            edits = entry.get("edits")
            if not isinstance(edits, list):
                raise _Invalid("its settings changes are not a list")
            for edit in edits:
                keypath = edit.get("keypath") if isinstance(edit, dict) else None
                profile = isinstance(keypath, list) and len(keypath) == 2 and keypath[0] == PREFS_PROFILES_KEY and keypath[1] in PROFILE_NAMES
                top = isinstance(keypath, list) and len(keypath) == 1 and keypath[0] in PREFS_TOP_KEYS
                if not (profile or top):
                    raise _Invalid("it names a setting glowup never changes")
                try:
                    new = decode_value(edit.get("new"))
                    decode_value(edit.get("old"))
                except Exception as exc:  # base64 and plistlib raise several types
                    raise _Invalid("a recorded setting cannot be read") from exc
                if top and new not in PROFILE_NAMES:
                    raise _Invalid("it names a default profile glowup never sets")

    def _seal(self, manifest: Dict[str, Any]) -> str:
        """A keyed checksum over every field of the record. The key is in the signed list."""
        body = {key: value for key, value in manifest.items() if key != "seal"}
        try:
            text = json.dumps(body, sort_keys=True, separators=(",", ":"))
            key = bytes.fromhex((self.marker or {}).get("key", ""))
        except (TypeError, ValueError):
            return ""
        return hmac.new(key, text.encode("utf-8"), hashlib.sha256).hexdigest()

    def _save(self) -> None:
        self.manifest["seal"] = self._seal(self.manifest)
        write_complete(
            self.env.manifest_path,
            (json.dumps(self.manifest, indent=2) + "\n").encode("utf-8"),
            replace=True,
        )

    def _save_progress(self) -> None:
        """Note progress while undoing. Every undo step can safely be repeated,
        so a note that cannot be written (a full disk) does not stop the undo."""
        try:
            self._save()
        except OSError:
            pass

    def _prefs(self, entry: Dict[str, Any]) -> Any:
        # The back end is decided by where glowup is running, never by the record.
        if self.prefs_backend == "file":
            return FilePrefs(self._abs(entry["path"]))
        return DefaultsPrefs(self.domain, self._plist_file())

    def _plist_file(self) -> Path:
        """The settings file behind the `defaults` back end."""
        return self.scratch_plist if self.scratch_plist is not None else terminal_plist(self.env)

    @staticmethod
    def _new_file_bytes(change: Change) -> bytes:
        """What a config or settings file holds when glowup has to create it."""
        if isinstance(change, AppendBlock):
            return _encode(change.block)
        data: Dict[str, Any] = {}
        for keypath, value in change.edits:  # type: ignore[union-attr]
            set_key(data, keypath, value)
        return plistlib.dumps(data, fmt=plistlib.FMT_BINARY)

    def _real(self, path: Path) -> Path:
        """The file to edit. A linked config file (kept in a dotfiles folder,
        say) is edited where it really is. That place was checked to be inside
        the home folder, and it is checked again when it is opened."""
        return Path(os.path.realpath(str(path))) if Path(path).is_symlink() else Path(path)

    def _provably_ours(self, entry: Dict[str, Any], current: bytes) -> bool:
        """May this file be deleted?

        Only if the signed list written before anything else says glowup
        created it, and its bytes are exactly what glowup writes there (or,
        for a write that was cut off, the beginning of them). Nothing in
        the undo record alone can make this true.
        """
        marker = self.marker or {}
        stored = entry["path"]
        digest = marker.get("creates", {}).get(stored) or marker.get("new_files", {}).get(stored)
        if digest is None:
            return False
        if sha256(current) == digest:
            return True
        if entry.get("done"):
            return False
        expected: Optional[bytes] = None
        if entry["kind"] == "file":
            from .expected import expected_files  # imported late: it needs the planner

            expected = expected_files().get(digest)
        elif entry["kind"] == "block":
            expected = _encode(entry.get("block") or "")
        else:
            data: Dict[str, Any] = {}
            for edit in entry.get("edits", []):
                set_key(data, edit["keypath"], decode_value(edit["new"]))
            expected = plistlib.dumps(data, fmt=plistlib.FMT_BINARY)
        return expected is not None and sha256(expected) == digest and expected.startswith(current)

    def _not_ours(self, entry: Dict[str, Any]) -> str:
        entry["kept"] = True
        entry["left"] = True
        return "is not the file glowup wrote, so it was left where it is"

    def _keep(self, name: str, data: bytes) -> Path:
        """Save a copy of something of the user's in ~/glowup-kept-files. Never deleted by glowup."""
        folder = self.env.home / KEPT_DIR
        make_dir(folder)
        target = folder / name
        number = 2
        while target.exists() or target.is_symlink():
            target = folder / f"{name}.{number}"
            number += 1
        write_new(target, data, mode=0o600)
        return target

    # -- apply ---------------------------------------------------------------

    def apply(self, plan: Plan) -> Dict[str, Any]:
        env = self.env
        state = env.state_dir
        kind, _ = self.inspect()
        if kind == "ok":
            raise GlowupError("glowup is already set up here.", "Run `glowup undo` first.")
        if kind == "orphan":
            raise GlowupError(
                "An earlier glowup run did not finish cleanly.", "Run `glowup repair` first."
            )
        if kind in ("foreign", "invalid"):
            raise self.refusal(kind)
        for change in plan.changes:
            wanted = "file" if isinstance(change, WriteFile) else "block" if isinstance(change, AppendBlock) else "prefs"
            if self._kind_for(change.path) != wanted:
                raise GlowupError(f"{env.pretty(change.path)} is not a place glowup changes.", "Nothing was changed.")
            self._confine(change.path)

        self.marker = {
            "key": secrets.token_hex(32),
            "theme": plan.theme_key,
            "state_files": {rel: sha256(data) for rel, data in sorted(plan.state_files.items())},
            "creates": {
                self._rel(c.path): sha256(c.data) for c in plan.changes if isinstance(c, WriteFile)
            },
            "profiles": sorted(
                keypath[1]
                for c in plan.changes
                if isinstance(c, SetPrefs)
                for keypath, _value in c.edits
                if len(keypath) == 2
            ),
            # Config files and folders that do not exist yet, so that a
            # clean-up without the record knows glowup made them.
            "new_files": {
                self._rel(c.path): sha256(self._new_file_bytes(c))
                for c in plan.changes
                if (isinstance(c, AppendBlock) or (isinstance(c, SetPrefs) and self.prefs_backend == "file"))
                and not (c.path.exists() or c.path.is_symlink())
            },
            "new_dirs": sorted(
                {
                    self._rel(d)
                    for c in plan.changes
                    if self.scratch_plist is None
                    for d in missing_parents(c.path.parent)
                    if env.home in d.parents
                }
            ),
        }
        self.manifest = {
            "version": MANIFEST_VERSION,
            "glowup_version": __version__,
            "applied_at": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "theme": plan.theme_key,
            "complete": False,
            "changes": [],
        }
        try:
            if kind == "empty":
                remove_file(state / MARKER_NAME)
            make_dir(state)
            # The proof of ownership is the first file to exist, the record the second.
            write_new(
                state / MARKER_NAME,
                SIGNATURE.encode("ascii") + (json.dumps(self.marker, indent=1) + "\n").encode("utf-8"),
                mode=0o600,
            )
            self._save()
            make_dir(state / "backups")
            for rel, data in plan.state_files.items():
                dest = state / rel
                for directory in missing_parents(dest.parent):
                    make_dir(directory)
                write_complete(dest, data, mode=plan.state_modes.get(rel, 0o644))
            for change in plan.changes:
                if isinstance(change, WriteFile):
                    self._apply_write(change)
                elif isinstance(change, AppendBlock):
                    self._apply_block(change)
                else:
                    self._apply_prefs(change)
            self.manifest["complete"] = True
            self._save()
        except BaseException as exc:
            # Anything at all went wrong (including Ctrl-C): put everything
            # back, then look at the disk before saying that it worked.
            clean, remaining = self._rollback()
            if not isinstance(exc, Exception):
                raise
            if isinstance(exc, GlowupError):
                message = exc.message
            elif isinstance(exc, OSError):
                where = env.pretty(Path(exc.filename)) if exc.filename else "a file"
                message = f"glowup could not write to {where} ({exc.strerror or exc})."
            else:
                raise
            if clean:
                hint = "Everything it had started was put back, and that was checked. Nothing is changed."
            else:
                hint = (
                    "Not everything it had started could be put back. Still in place: "
                    + "; ".join(remaining)
                    + ". Run `glowup undo` to finish putting things back (free some disk space first if the disk is full)."
                )
            raise GlowupError(message, hint) from exc
        return self.manifest

    def _rollback(self) -> Tuple[bool, List[str]]:
        """Undo a run that failed half-way. Returns (everything is back, what is not)."""
        try:
            report = self.undo()
        except Exception as exc:
            return False, [f"the undo itself stopped ({exc})"]
        remaining = [f"{line.path} ({line.outcome})" for line in report.lines if not line.ok]
        state = self.env.state_dir
        if state.exists() or state.is_symlink():
            remaining.append(self.env.pretty(state))
        return not remaining, remaining

    def _begin(
        self,
        kind: str,
        path: Path,
        summary: str,
        group: str,
        expected: bytes,
        extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Back up the current file and record the change before making it."""
        path = Path(path)
        current = read_bytes(path)
        entry: Dict[str, Any] = {
            "kind": kind,
            "group": group,
            "summary": summary,
            "path": self._rel(path),
            "existed": current is not None,
            "created_dirs": [self._rel(d) for d in missing_parents(path.parent)],
            "backup": None,
            "sha_before": None,
            "sha_after": sha256(expected),
            "done": False,
        }
        entry.update(extra or {})
        if current is not None:
            stat = path.stat()
            index = len(self.manifest["changes"]) + 1
            backup_rel = f"backups/{index:03d}-{path.name}"
            remove_file(self.env.state_dir / backup_rel)
            write_complete(self.env.state_dir / backup_rel, current, mode=0o600)
            entry.update(
                backup=backup_rel,
                sha_before=sha256(current),
                size_before=len(current),
                mode=stat.st_mode & 0o7777,
                atime_ns=stat.st_atime_ns,
                mtime_ns=stat.st_mtime_ns,
            )
        self.manifest["changes"].append(entry)
        self._save()
        for directory in entry["created_dirs"]:
            make_dir(self._abs(directory))
        return entry

    def _finish(self, entry: Dict[str, Any]) -> None:
        entry["done"] = True
        self._save()

    def _apply_write(self, change: WriteFile) -> None:
        if change.path.exists() or change.path.is_symlink():
            raise GlowupError(
                f"{self.env.pretty(change.path)} appeared while glowup was running, "
                "and glowup never replaces a file."
            )
        entry = self._begin("file", change.path, change.summary, change.group, change.data)
        write_new(change.path, change.data)
        self._finish(entry)

    def _apply_block(self, change: AppendBlock) -> None:
        path = change.path
        current = read_bytes(path)
        text = _decode(current or b"")
        found = locate_block(text)
        extra: Dict[str, Any] = {"block": change.block}
        if found is not None:
            # A marked block is already there, from a setup glowup has no
            # record of. It may hold lines of the user's own.
            old = text[found[0]:found[1]]
            new_text = text[: found[0]] + change.block + text[found[1]:]
            extra.update(inserted=None, replaced=old)
            if old != change.block:
                # Not exactly what glowup writes: keep a copy that is never deleted.
                kept = self._keep(path.name.lstrip(".") + ".before-glowup", current or b"")
                self.notices.append(
                    f"{self.env.pretty(path)} already had a marked glowup block with different lines in it. "
                    f"glowup replaced that block and saved the file as it was in {self.env.pretty(kept)}. "
                    "`glowup undo` puts your lines back."
                )
        else:
            if text == "":
                separator = ""
            elif text.endswith("\n"):
                separator = "\n"
            else:
                separator = "\n\n"
            new_text = text + separator + change.block
            extra.update(inserted=separator + change.block)
        entry = self._begin("block", path, change.summary, change.group, _encode(new_text), extra)
        if current is None:
            write_new(path, _encode(new_text))
        elif extra["inserted"] is not None:
            append_in_place(self._real(path), _encode(extra["inserted"]))
        elif new_text != text:
            overwrite_in_place(self._real(path), _encode(new_text))
        self._finish(entry)

    def _apply_prefs(self, change: SetPrefs) -> None:
        if self.prefs_backend == "file":
            backend: Any = FilePrefs(change.path)
        else:
            backend = DefaultsPrefs(self.domain, self._plist_file())
        data = backend.read()
        if self.prefs_backend != "file" and value_size(data.get(PREFS_PROFILES_KEY) or {}) > MAX_ARGUMENT_BYTES:
            # Never make a change that could not be taken back by every route.
            self.notices.append(
                "Terminal's settings were left alone: its list of profiles is unusually large, and glowup "
                "only changes settings it is sure it can put back. Ignore the Terminal step below. "
                f'To use the look anyway, import it yourself: open ~/.glowup/"{change.edits[0][0][-1]}.terminal"'
            )
            return
        edits = [
            {
                "keypath": list(keypath),
                "old": encode_value(get_key(data, keypath)),
                "new": encode_value(value),
                "parent_existed": len(keypath) == 1 or get_key(data, keypath[:-1]) is not None,
            }
            for keypath, value in change.edits
        ]
        extra = {"backend": self.prefs_backend, "domain": self.domain, "edits": edits}

        if self.prefs_backend == "file":
            existed = change.path.exists()
            for keypath, value in change.edits:
                set_key(data, keypath, value)
            rendered = backend.render(data)
            entry = self._begin("prefs", change.path, change.summary, change.group, rendered, extra)
            if existed:
                overwrite_in_place(self._real(change.path), rendered)
            else:
                write_new(change.path, rendered, mode=0o600)
            self._finish(entry)
            return

        # A real app's settings. The file belongs to the app and to the
        # preferences daemon, so it is never copied or replaced. Only the keys
        # glowup owns are written, one at a time.
        entry = {
            "kind": "prefs",
            "group": change.group,
            "summary": change.summary,
            "path": self._rel(change.path),
            "existed": True,
            "created_dirs": [],
            "backup": None,
            "sha_before": None,
            "sha_after": None,
            "done": False,
        }
        entry.update(extra)
        self.manifest["changes"].append(entry)
        self._save()
        for keypath, value in change.edits:
            if len(keypath) == 1:
                backend.set_top(keypath[0], value)
            else:
                backend.dict_add(keypath[0], keypath[1], value)
        self._finish(entry)

    # -- undo ----------------------------------------------------------------

    def undo(self) -> UndoReport:
        """Put everything back, then check it. Safe to run twice, and after a killed run."""
        with shielded():
            return self._undo()

    def _undo(self) -> UndoReport:
        env = self.env
        state = env.state_dir
        if not self.manifest:
            kind, manifest = self.inspect()
            if kind == "none":
                return UndoReport(nothing_to_undo=True)
            if kind == "empty":
                # Nothing was ever set up: only an empty folder, or the first
                # bytes of glowup's own marker, is left from a run killed at its start.
                remove_file(state / MARKER_NAME)
                remove_if_empty([state])
                return UndoReport(nothing_to_undo=True)
            if kind == "orphan":
                raise GlowupError("The undo record is missing or unreadable.", "Run `glowup repair`.")
            if kind != "ok":
                raise self.refusal(kind)
            self.manifest = manifest
        manifest = self.manifest
        report = UndoReport()
        failed = False
        for entry in reversed(manifest.get("changes", [])):
            shown = env.pretty(self._abs(entry["path"]))
            if entry.get("undone"):
                continue
            try:
                if entry["kind"] == "prefs":
                    outcome = self._undo_prefs(entry)
                elif entry["kind"] == "block":
                    outcome = self._undo_block(entry)
                else:
                    outcome = self._undo_file(entry)
                remove_if_empty([self._abs(d) for d in entry.get("created_dirs", [])])
                entry["undone"] = True
                self._save_progress()
                report.lines.append(UndoLine(shown, outcome))
            except GlowupError as exc:
                failed = True
                report.lines.append(UndoLine(shown, exc.message, ok=False))
            except OSError as exc:
                failed = True
                report.lines.append(
                    UndoLine(shown, f"could not be put back ({exc.strerror or exc})", ok=False)
                )
        if not failed:
            for entry, shown, problem in self.verify():
                failed = True
                entry["undone"] = False  # so the next `glowup undo` tries it again
                report.lines.append(UndoLine(shown, problem, ok=False))
        if failed:
            # Keep the record and the backups so the user can try again.
            self._save_progress()
            return report

        kept = [e for e in manifest.get("changes", []) if e.get("kept")]
        keep_backups = {e["backup"] for e in kept if e.get("backup") and e.get("keep_backup")}
        recorded = {e["backup"]: e["sha_before"] for e in manifest.get("changes", []) if e.get("backup")}
        try:
            clean = dismantle(env, self.marker, recorded, keep_backups, report.lines)
        except OSError as exc:
            report.lines.append(UndoLine(env.pretty(state), f"could not be removed ({exc.strerror or exc})", ok=False))
            return report
        report.exact = clean and not kept and not any(e.get("noted") for e in manifest.get("changes", []))
        if state.exists():
            report.lines.append(UndoLine(env.pretty(state), "could not be removed", ok=False))
            return report
        report.lines.append(UndoLine(env.pretty(state), "removed"))
        self.manifest = {}
        return report

    def verify(self) -> List[Tuple[Dict[str, Any], str, str]]:
        """After undoing, look at the disk again. Returns (entry, path, problem) for anything wrong."""
        problems: List[Tuple[Dict[str, Any], str, str]] = []
        for entry in self.manifest.get("changes", []):
            path = self._abs(entry["path"])
            shown = self.env.pretty(path)
            if entry["kind"] == "prefs":
                if entry.get("left"):
                    continue  # damaged or deleted with no saved original: reported, left as it is
                if self.prefs_backend == "file" and read_bytes(path) is None:
                    if entry["existed"]:
                        problems.append((entry, shown, "is missing after undo"))
                    continue
                try:
                    data = self._prefs(entry).read()
                except GlowupError as exc:
                    problems.append((entry, shown, exc.message))
                    continue
                for edit in entry.get("edits", []):
                    keypath = edit["keypath"]
                    value = get_key(data, keypath)
                    if len(keypath) == 2 and value is not None and value != decode_value(edit["old"]):
                        problems.append((entry, shown, f'the profile "{keypath[1]}" is still there'))
                    if len(keypath) == 1 and value == decode_value(edit["new"]):
                        problems.append((entry, shown, f'"{keypath[0]}" still points at glowup\'s profile'))
                if self.prefs_backend != "file" or entry.get("kept") or entry.get("left"):
                    continue
            elif entry.get("left") or (entry.get("kept") and entry["kind"] == "block"):
                continue  # the user's own file, or their edits: their version stays
            current = read_bytes(path)
            if entry["existed"]:
                if current is None or sha256(current) != entry["sha_before"]:
                    problems.append((entry, shown, "does not match the original after undo"))
            elif current is not None:
                problems.append((entry, shown, "is still there after undo"))
        return problems

    def _backup(self, entry: Dict[str, Any]) -> Optional[bytes]:
        """The saved original, or None if the backup is missing or was altered."""
        if not entry.get("backup"):
            return None
        data = read_regular(self.env.state_dir / entry["backup"])
        if data is None or sha256(data) != entry["sha_before"]:
            return None
        return data

    def _mark_restoring(self, entry: Dict[str, Any]) -> None:
        """Note that the original is being written back over a file.

        If the run is killed in the middle of that write, the file is a mix
        of old and new. The note tells the next undo to write the original
        again, and not to mistake the mix for an edit the user made.
        """
        if not entry.get("restoring"):
            entry["restoring"] = True
            self._save()

    def _restore_meta(self, entry: Dict[str, Any], path: Path) -> None:
        """Permissions and timestamps, exactly as they were."""
        path = self._real(path)
        if "mode" in entry:
            # glowup only edits files you can read and write, so a restored
            # file always keeps those two permissions, whatever the record says.
            set_mode(path, _safe_mode(entry["mode"]))
        if "mtime_ns" in entry:
            set_times(path, entry.get("atime_ns", entry["mtime_ns"]), entry["mtime_ns"])

    def _recreate(self, entry: Dict[str, Any], path: Path) -> str:
        """The user deleted a file glowup had changed: bring the original back."""
        original = self._backup(entry)
        if original is None:
            entry["kept"] = True
            entry["left"] = True
            return "was deleted since, and its saved original is gone too, so there was nothing to bring back"
        for directory in missing_parents(path.parent):
            make_dir(directory)
        write_new(path, original, mode=_safe_mode(entry.get("mode", 0o644)))
        self._restore_meta(entry, path)
        return "restored exactly as it was"

    def _undo_file(self, entry: Dict[str, Any]) -> str:
        """A file glowup created (it never replaces one)."""
        path = self._abs(entry["path"])
        if not path.exists() and not path.is_symlink():
            return "already gone"
        current = read_regular(path)
        if current is not None and self._provably_ours(entry, current):
            remove_file(path)
            return "removed"
        if current is not None and entry["done"]:
            # glowup added it and the user changed it since: it is theirs now.
            target = move_aside(path, self.env.home / KEPT_DIR)
            entry["kept"] = True
            return f"you changed this file after glowup added it, so it was moved to {self.env.pretty(target)} and kept"
        return self._not_ours(entry)

    def _left_alone(self, entry: Dict[str, Any], text: str) -> str:
        entry["kept"] = True
        entry["keep_backup"] = True  # the saved original goes to ~/glowup-kept-files, not in the bin
        if BLOCK_START not in text and BLOCK_END not in text:
            return "glowup's lines were already gone, so the file was left as it is"
        return (
            "the lines between glowup's markers were changed by hand, so the file was left as it is "
            "(delete the lines from '# >>> glowup >>>' to '# <<< glowup <<<' yourself if you do not want them)"
        )

    def _undo_block(self, entry: Dict[str, Any]) -> str:
        path = self._abs(entry["path"])
        current = read_bytes(path)
        inserted = entry.get("inserted")
        block = entry.get("block") or ""
        added = _encode(inserted) if inserted is not None else None

        if not entry["existed"]:  # glowup created the file
            if current is None:
                return "already gone"
            if path.is_symlink():
                return self._not_ours(entry)
            if self._provably_ours(entry, current):
                remove_file(path)  # exactly what glowup wrote, or the start of it
                return "removed"
            text = _decode(current)
            if not block or text.count(block) != 1:
                return self._left_alone(entry, text)
            # Lines were added around glowup's: take out only glowup's, keep the file.
            overwrite_in_place(path, _encode(cut_out(text, block)))
            entry["kept"] = True
            return "glowup's lines removed (the lines you added were kept)"

        if current is None:
            return self._recreate(entry, path)
        size = entry["size_before"]
        if sha256(current) == entry["sha_before"]:
            self._restore_meta(entry, path)
            return "restored exactly as it was"
        if added is not None and sha256(current[:size]) == entry["sha_before"] and added.startswith(current[size:]):
            # The original followed by glowup's block (or the start of it, if
            # a run was killed half-way): cut the file back to its old length.
            truncate_to(self._real(path), size)
            self._restore_meta(entry, path)
            return "restored exactly as it was"
        if added is None and (
            sha256(current) == entry["sha_after"] or not entry["done"] or entry.get("restoring")
        ):
            original = self._backup(entry)
            if original is not None:
                self._mark_restoring(entry)
                overwrite_in_place(self._real(path), original)
                self._restore_meta(entry, path)
                return "restored exactly as it was"
        # The file was edited after glowup changed it. Work from a saved copy
        # of that edited version, so that a rewrite which is killed half-way
        # can be started again from the copy.
        saved = self.env.state_dir / (entry["backup"] + ".edited")
        earlier = read_regular(saved)
        text = _decode(earlier if earlier is not None else current)
        if inserted is not None and text.count(inserted) == 1:
            cleaned = cut_out(text, inserted)
        elif inserted is not None and block and text.count(block) == 1:
            cleaned = cut_out(text, block)
        elif inserted is None and block and entry.get("replaced") is not None and text.count(block) == 1:
            # glowup had replaced an older marked block: put that one back.
            cleaned = text.replace(block, entry["replaced"])
        else:
            return self._left_alone(entry, text)
        if earlier is None:
            make_dir(saved.parent)  # the backups folder may have been deleted
            write_complete(saved, current, mode=0o600)
        overwrite_in_place(self._real(path), _encode(cleaned))
        if sha256(_encode(cleaned)) == entry["sha_before"]:
            self._restore_meta(entry, path)
            return "restored exactly as it was"
        entry["kept"] = True
        if self._backup(entry) is None:
            return "glowup's lines removed (the saved original was missing, so the rest of the file was kept as it is now)"
        return "glowup's lines removed (your later edits were kept)"

    # -- settings ------------------------------------------------------------

    def _keep_profile(self, name: str, value: Any) -> str:
        """Save a glowup profile the user changed, as a file Terminal can import."""
        target = self._keep(f"{name}.terminal", plistlib.dumps(value, fmt=plistlib.FMT_XML))
        return (
            f'you had changed the "{name}" profile, so your version was saved to '
            f"{self.env.pretty(target)} (double-click it to bring it back)"
        )

    def _take_back(self, data: Dict[str, Any], entry: Dict[str, Any]) -> List[str]:
        """Remove glowup's profile and defaults from a settings dictionary.

        The profile is removed by name even if it was edited (the edited
        version is saved first). A default that no longer points at glowup's
        profile was chosen by the user since, and is left alone.
        """
        notes: List[str] = []
        for edit in reversed(entry["edits"]):
            keypath = edit["keypath"]
            current = get_key(data, keypath)
            new, old = decode_value(edit["new"]), decode_value(edit["old"])
            if len(keypath) == 1:
                if current != new:
                    if current is not None and current != old:
                        notes.append(f'"{keypath[0]}" was changed since, so your choice was kept')
                    continue
                if old is not None:
                    set_key(data, keypath, old)
                else:
                    delete_key(data, keypath)
                continue
            if current is None:
                continue
            if current != new and current != old:
                if not entry.get("profile_saved"):
                    notes.append(self._keep_profile(keypath[1], current))
                    entry["profile_saved"] = True
                    self._save_progress()
            if old is not None:
                set_key(data, keypath, old)
                continue
            delete_key(data, keypath)
            if not edit.get("parent_existed", True) and get_key(data, keypath[:-1]) == {}:
                delete_key(data, keypath[:-1])
        if notes:
            entry["noted"] = True
        return notes

    @staticmethod
    def _with(outcome: str, notes: List[str]) -> str:
        return outcome + ("; " + "; ".join(notes) if notes else "")

    def _undo_prefs(self, entry: Dict[str, Any]) -> str:
        if self.prefs_backend != "file":
            return self._undo_prefs_defaults(entry)
        path = self._abs(entry["path"])
        current = read_bytes(path)
        if current is None:
            return self._recreate(entry, path) if entry["existed"] else "already gone"
        parsed = parse_plist(current)
        ours_untouched = sha256(current) == entry["sha_after"] or parsed is None

        if not entry["existed"]:
            if self._provably_ours(entry, current):
                remove_file(path)
                return "removed"
            if parsed is None or path.is_symlink():
                return self._not_ours(entry)
            notes = self._take_back(parsed, entry)
            if parsed == {}:
                remove_file(path)
                return self._with("removed", notes)
            overwrite_in_place(path, FilePrefs(path).render(parsed))
            entry["kept"] = True
            return self._with("glowup's profile removed (settings added since were kept)", notes)

        if sha256(current) == entry["sha_before"]:
            self._restore_meta(entry, path)
            return "restored exactly as it was"
        original = self._backup(entry)
        if ours_untouched or not entry["done"] or entry.get("restoring"):
            if original is not None:
                self._mark_restoring(entry)
                overwrite_in_place(path, original)
                self._restore_meta(entry, path)
                return "restored exactly as it was"
            if parsed is None:
                entry["kept"] = True
                entry["left"] = True
                return "is damaged and its saved original is missing, so it was left as it is"
        notes = self._take_back(parsed, entry)
        if original is not None and parsed == parse_plist(original):
            # Only glowup's own profile had been changed: the rest is the original.
            self._mark_restoring(entry)
            overwrite_in_place(path, original)
            self._restore_meta(entry, path)
            return self._with("restored exactly as it was", notes)
        overwrite_in_place(path, FilePrefs(path).render(parsed))
        entry["kept"] = True
        return self._with("glowup's profile removed (settings changed since were kept)", notes)

    def _undo_prefs_defaults(self, entry: Dict[str, Any]) -> str:
        backend = self._prefs(entry)
        data = backend.read()
        notes: List[str] = []
        for edit in reversed(entry["edits"]):
            keypath = edit["keypath"]
            current = get_key(data, keypath)
            new, old = decode_value(edit["new"]), decode_value(edit["old"])
            if len(keypath) == 1:
                if current != new:
                    if current is not None and current != old:
                        notes.append(f'"{keypath[0]}" was changed since, so your choice was kept')
                    continue
                if old is None:
                    backend.delete_top(keypath[0])
                else:
                    backend.set_top(keypath[0], old)
                continue
            if current is None:
                continue
            if current != new and current != old and not entry.get("profile_saved"):
                notes.append(self._keep_profile(keypath[1], current))
                entry["profile_saved"] = True
                self._save_progress()
            # Only glowup's own entry is touched. Every other profile stays as it is.
            if old is not None:
                backend.dict_add(keypath[0], keypath[1], old)  # a profile of that name was there before
            else:
                backend.delete_entry(keypath[0], keypath[1])
                if not edit.get("parent_existed", True) and not get_key(backend.read(), keypath[:1]):
                    backend.delete_top(keypath[0])
        if notes:
            entry["noted"] = True
        return self._with("glowup's profile removed", notes)
