"""Reading and writing macOS preference files (plists).

Two back ends:

* ``FilePrefs`` treats a plist as an ordinary file. It is used inside a
  sandbox (``GLOWUP_HOME``), where there is no preferences daemon.
* ``DefaultsPrefs`` goes through the system ``defaults`` tool, the supported
  way to change a real app's settings while the app may be running. It only
  ever writes the individual keys glowup owns. It never exports a whole
  settings domain and imports it back, because that could overwrite a
  setting the app changed in between.
"""
from __future__ import annotations

import base64
import os
import plistlib
import subprocess
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

from .errors import GlowupError
from .fsutil import _tick, read_bytes

KeyPath = Sequence[str]

# `defaults write` takes the value as a command-line argument. macOS allows
# about 1 MB of arguments in total, so stay well below that.
MAX_ARGUMENT_BYTES = 600_000

PLISTBUDDY = "/usr/libexec/PlistBuddy"
PGREP = "/usr/bin/pgrep"


def run_tool(argv: Sequence[str]) -> "subprocess.CompletedProcess[bytes]":
    """Run one of the macOS tools glowup uses. Every such call goes through
    here, so the test suite can replace it."""
    return subprocess.run(list(argv), stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30, check=False)


def value_size(value: Any) -> int:
    """How many bytes a settings value takes as a command-line argument."""
    return len(plistlib.dumps(value, fmt=plistlib.FMT_XML))


def terminal_running() -> Optional[bool]:
    """Is Apple's Terminal open right now? None when that cannot be found out."""
    try:
        done = run_tool([PGREP, "-x", "Terminal"])
    except (OSError, subprocess.TimeoutExpired):
        return None
    return {0: True, 1: False}.get(done.returncode)


def get_key(data: Dict[str, Any], keypath: KeyPath) -> Any:
    """Return the value at keypath, or None when it is absent."""
    node: Any = data
    for key in keypath:
        if not isinstance(node, dict) or key not in node:
            return None
        node = node[key]
    return node


def set_key(data: Dict[str, Any], keypath: KeyPath, value: Any) -> None:
    node = data
    for key in keypath[:-1]:
        child = node.get(key)
        if not isinstance(child, dict):
            child = {}
            node[key] = child
        node = child
    node[keypath[-1]] = value


def delete_key(data: Dict[str, Any], keypath: KeyPath) -> None:
    node: Any = data
    for key in keypath[:-1]:
        if not isinstance(node, dict) or key not in node:
            return
        node = node[key]
    if isinstance(node, dict):
        node.pop(keypath[-1], None)


def encode_value(value: Any) -> Optional[str]:
    """Store any plist value as text inside the JSON undo record."""
    if value is None:
        return None
    return base64.b64encode(plistlib.dumps(value, fmt=plistlib.FMT_BINARY)).decode("ascii")


def decode_value(text: Optional[str]) -> Any:
    if text is None:
        return None
    return plistlib.loads(base64.b64decode(text))


def parse_plist(raw: bytes) -> Optional[Dict[str, Any]]:
    """The dictionary in a plist, or None when the bytes are not a readable plist."""
    try:
        data = plistlib.loads(raw)
    except Exception:  # plistlib raises several unrelated types
        return None
    return data if isinstance(data, dict) else None


class FilePrefs:
    """A plist that we read and write as an ordinary file."""

    name = "file"

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def read(self) -> Dict[str, Any]:
        raw = read_bytes(self.path)
        if raw is None:
            return {}
        data = parse_plist(raw)
        if data is None:
            raise GlowupError(
                f"The settings file {self.path} could not be read.",
                "Nothing was changed. The file may be damaged.",
            )
        return data

    def render(self, data: Dict[str, Any]) -> bytes:
        """The bytes to store, in the same plist flavour the file already uses."""
        raw = read_bytes(self.path)
        binary = raw is None or raw[:6] == b"bplist"
        return plistlib.dumps(data, fmt=plistlib.FMT_BINARY if binary else plistlib.FMT_XML)


class DefaultsPrefs:
    """A real preference domain, changed one key at a time through `defaults`.

    ``target`` is normally a domain such as ``com.apple.Terminal``. It may
    also be the absolute path of a plist file, which is how this class is
    exercised in tests without touching any real app's settings.
    """

    name = "defaults"
    DEFAULTS = "/usr/bin/defaults"

    def __init__(self, target: str, plist_file: Optional[Path] = None) -> None:
        self.target = target
        self.plist_file = Path(plist_file) if plist_file is not None else None

    def _run(self, args: Sequence[str]) -> bytes:
        try:
            done = run_tool([self.DEFAULTS, *args])
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise GlowupError(
                f"macOS would not let glowup read or change the settings for {self.target}.",
                f"Details: {exc}",
            ) from exc
        if done.returncode != 0:
            raise GlowupError(
                f"macOS refused a settings change for {self.target}.",
                "Details: " + done.stderr.decode("utf-8", "replace").strip(),
            )
        return done.stdout

    def read(self) -> Dict[str, Any]:
        """A read-only snapshot of the domain."""
        raw = self._run(["export", self.target, "-"])
        if not raw.strip():
            return {}
        data = parse_plist(raw)
        if data is None:
            raise GlowupError(
                f"The settings for {self.target} came back in a form glowup cannot read.",
                "Nothing was changed.",
            )
        return data

    def _argument(self, value: Any) -> str:
        text = plistlib.dumps(value, fmt=plistlib.FMT_XML).decode("utf-8")
        if len(text) > MAX_ARGUMENT_BYTES:
            raise GlowupError(
                f"the settings for {self.target} are too large for glowup to change safely, so remove the "
                'profile called "Glowup ..." by hand: Terminal > Settings > Profiles, select it, press the minus button',
            )
        return text

    def set_top(self, key: str, value: Any) -> None:
        """Set one top-level key. Other keys are not touched."""
        _tick("settings:set")
        if isinstance(value, str):
            self._run(["write", self.target, key, "-string", value])
        else:
            self._run(["write", self.target, key, self._argument(value)])

    def dict_add(self, key: str, subkey: str, value: Any) -> None:
        """Add one entry to a dictionary key. Its other entries are not touched."""
        _tick("settings:add")
        self._run(["write", self.target, key, "-dict-add", subkey, self._argument(value)])

    def delete_entry(self, key: str, subkey: str) -> str:
        """Take one entry out of a dictionary key. Its other entries are not touched.

        `defaults` cannot delete inside a value, so this asks PlistBuddy to
        delete that one entry in the settings file, then asks `defaults`
        whether the entry is gone. If it is not (no PlistBuddy, no file, or
        the settings system still holds the old list in memory), the list
        is read afresh and written back without the entry.
        Returns "entry" or "list" to say which of the two happened.
        """
        _tick("settings:delete-entry")
        plain = not any(ch in key + subkey for ch in ('"', ':', chr(92), chr(10)))
        file = self.plist_file
        if plain and file is not None and file.is_file() and not file.is_symlink() and os.path.exists(PLISTBUDDY):
            try:
                run_tool([PLISTBUDDY, "-c", f'Delete :"{key}":"{subkey}"', str(file)])
            except (OSError, subprocess.TimeoutExpired):
                pass
            if subkey not in (self.read().get(key) or {}):
                return "entry"
        parent = dict(self.read().get(key) or {})
        if parent.pop(subkey, None) is not None:
            self.set_top(key, parent)
        return "list"

    def delete_top(self, key: str) -> None:
        _tick("settings:delete")
        self._run(["delete", self.target, key])
