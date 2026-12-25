"""Small, careful file helpers. Every change glowup makes to the disk goes through here.

The rules, in the order they matter:

* **Only inside the home folder.** ``set_roots`` names the folders glowup
  may write under. For every change, the folder that holds the file is
  resolved, checked to be inside one of those roots, and then opened one
  step at a time from the root with "do not follow links". The change is
  made through that opened folder, so nothing can be swapped for a link
  between the check and the write.
* **Never through a link.** The file itself is always opened with
  ``O_NOFOLLOW``. A link where glowup expects a file is an error.
* **New files are created exclusively** (``O_CREAT | O_EXCL``): glowup
  never writes into, truncates or replaces something that is already there.
  Inside its own folder, glowup writes to a randomly named temporary file
  first and renames it into place, so a file with its final name is
  always complete.
* **Existing files are edited in place.** That keeps hard links, extended
  attributes, ownership and flags exactly as they were.

``_tick`` is called at every point where the disk is about to change. It does
nothing. The test suite replaces it to stop the program at each point in
turn and prove that undo still restores everything.
"""
from __future__ import annotations

import errno
import hashlib
import os
import re
import secrets
import stat
from pathlib import Path
from typing import Iterable, List, Optional, Tuple

_DIR_FLAGS = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_TEMP = re.compile(r"(?P<base>.+)\.[0-9a-f]{16}\.tmp")

_roots: List[str] = []


class UnsafePath(OSError):
    """A path glowup will not write to: outside the home folder, or through a link."""


def set_roots(folders: Iterable[Path]) -> None:
    """Name the folders glowup may write under (the home folder, as a rule)."""
    global _roots
    _roots = [os.path.realpath(str(folder)) for folder in folders]


def temp_name(name: str) -> str:
    return f"{name}.{secrets.token_hex(8)}.tmp"


def temp_base(name: str) -> Optional[str]:
    """``init.zsh`` for ``init.zsh.0123456789abcdef.tmp``; None for any other name."""
    match = _TEMP.fullmatch(name)
    return match.group("base") if match else None


def _tick(label: str) -> None:
    """A named point just before the disk changes. Does nothing (see above)."""


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _refuse(path: object, why: str) -> UnsafePath:
    return UnsafePath(errno.EPERM, why, str(path))


def _folder(path: Path) -> Tuple[int, str]:
    """Open the folder that holds ``path``, safely. Returns (folder handle, file name).

    The folder's real location must be inside one of the roots. It is then
    opened step by step from that root, refusing any link on the way.
    """
    absolute = os.path.abspath(str(path))
    parent, name = os.path.split(absolute)
    if not name or name in (".", ".."):
        raise _refuse(path, "is not a file name glowup can use")
    real = os.path.realpath(parent)
    for root in _roots:
        if real == root or real.startswith(root.rstrip(os.sep) + os.sep):
            break
    else:
        raise _refuse(path, "is outside your home folder, or is reached through a link that leads out of it")
    fd = os.open(root, _DIR_FLAGS)
    try:
        for part in Path(real).relative_to(root).parts:
            step = os.open(part, _DIR_FLAGS | _NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = step
    except BaseException:
        os.close(fd)
        raise
    return fd, name


def _write_all(fd: int, data: bytes, label: str) -> None:
    half = len(data) // 2
    view = memoryview(data)
    for start, end in ((0, half), (half, len(data))):
        if start:
            _tick(label + ":half-written")
        offset = start
        while offset < end:
            offset += os.write(fd, view[offset:end])


def _open_existing(folder: int, name: str, flags: int, path: object) -> int:
    """Open a file that must already be an ordinary file, never a link."""
    try:
        fd = os.open(name, flags | _NOFOLLOW, dir_fd=folder)
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.EMLINK):
            raise _refuse(path, "is a link, and glowup does not write through links") from exc
        raise
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise _refuse(path, "is not an ordinary file")
    return fd


# ---- reading -------------------------------------------------------------------


def read_bytes(path: Path) -> Optional[bytes]:
    """File contents, or None when there is no file. Reading follows links."""
    try:
        return Path(path).read_bytes()
    except (FileNotFoundError, NotADirectoryError):
        return None


def read_regular(path: Path) -> Optional[bytes]:
    """Contents of an ordinary file inside the home folder, reached without
    following any link. A link, a folder, or nothing at all gives None."""
    try:
        folder, name = _folder(path)
    except OSError:
        return None
    try:
        fd = os.open(name, os.O_RDONLY | _NOFOLLOW, dir_fd=folder)
    except OSError:
        return None
    finally:
        os.close(folder)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        chunks = []
        while True:
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                return b"".join(chunks)
            chunks.append(chunk)
    finally:
        os.close(fd)


def is_real_dir(path: Path) -> bool:
    """A folder, and not a link to one."""
    try:
        return stat.S_ISDIR(os.lstat(str(path)).st_mode)
    except OSError:
        return False


# ---- creating ------------------------------------------------------------------


def _create(folder: int, name: str, data: bytes, mode: int, label: str) -> None:
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, mode, dir_fd=folder)
    try:
        _write_all(fd, data, label)
        os.fsync(fd)
        os.fchmod(fd, mode)
    finally:
        os.close(fd)


def write_new(path: Path, data: bytes, mode: int = 0o644) -> None:
    """Create a file that must not exist yet. Never replaces or follows anything."""
    _tick("create")
    folder, name = _folder(path)
    try:
        _create(folder, name, data, mode, "create")
    finally:
        os.close(folder)


def write_complete(path: Path, data: bytes, mode: int = 0o600, replace: bool = False) -> None:
    """Write a file inside glowup's own folder so that it is never seen half-written.

    The bytes go into a new, randomly named temporary file next to the
    target, which is then renamed into place. With ``replace`` the rename
    takes the place of an older version (used for the undo record).
    Otherwise the target must not exist.
    """
    _tick("record" if replace else "create")
    folder, name = _folder(path)
    try:
        for stale in os.listdir(folder):
            if temp_base(stale) == name:  # left by a run that was killed mid-write
                os.unlink(stale, dir_fd=folder)
        if not replace:
            try:
                os.lstat(name, dir_fd=folder)
            except FileNotFoundError:
                pass
            else:
                raise FileExistsError(errno.EEXIST, "already exists", str(path))
        temp = temp_name(name)
        _create(folder, temp, data, mode, "record" if replace else "create")
        _tick("rename")
        os.rename(temp, name, src_dir_fd=folder, dst_dir_fd=folder)
    finally:
        os.close(folder)


# ---- editing in place ----------------------------------------------------------


def append_in_place(path: Path, data: bytes) -> None:
    """Add bytes to the end of an existing file without touching the rest."""
    _tick("append")
    folder, name = _folder(path)
    try:
        fd = _open_existing(folder, name, os.O_WRONLY | os.O_APPEND, path)
    finally:
        os.close(folder)
    try:
        _write_all(fd, data, "append")
        os.fsync(fd)
    finally:
        os.close(fd)


def overwrite_in_place(path: Path, data: bytes) -> None:
    """Replace the contents of an existing file, keeping the file itself."""
    _tick("overwrite")
    folder, name = _folder(path)
    try:
        fd = _open_existing(folder, name, os.O_WRONLY, path)
    finally:
        os.close(folder)
    try:
        _write_all(fd, data, "overwrite")
        os.ftruncate(fd, len(data))
        os.fsync(fd)
    finally:
        os.close(fd)


def truncate_to(path: Path, size: int) -> None:
    """Cut a file back to its first ``size`` bytes."""
    _tick("truncate")
    folder, name = _folder(path)
    try:
        fd = _open_existing(folder, name, os.O_WRONLY, path)
    finally:
        os.close(folder)
    try:
        os.ftruncate(fd, size)
    finally:
        os.close(fd)


def set_mode(path: Path, mode: int) -> None:
    folder, name = _folder(path)
    try:
        fd = _open_existing(folder, name, os.O_RDONLY, path)
    finally:
        os.close(folder)
    try:
        os.fchmod(fd, mode)
    finally:
        os.close(fd)


def set_times(path: Path, atime_ns: int, mtime_ns: int) -> None:
    _tick("utime")
    folder, name = _folder(path)
    try:
        os.utime(name, ns=(atime_ns, mtime_ns), dir_fd=folder, follow_symlinks=False)
    finally:
        os.close(folder)


# ---- removing and moving -------------------------------------------------------


def remove_file(path: Path) -> None:
    """Remove one name. A link is removed itself; what it points at is not touched."""
    _tick("remove")
    try:
        folder, name = _folder(path)
    except FileNotFoundError:
        return
    try:
        os.unlink(name, dir_fd=folder)
    except FileNotFoundError:
        pass
    finally:
        os.close(folder)


def make_dir(path: Path) -> None:
    _tick("mkdir")
    folder, name = _folder(path)
    try:
        os.mkdir(name, dir_fd=folder)
    except FileExistsError:
        pass
    finally:
        os.close(folder)


def missing_parents(directory: Path) -> List[Path]:
    """Folders that would have to be created for ``directory`` to exist.

    Returned outermost first, so they can be created in order and removed in
    reverse.
    """
    missing: List[Path] = []
    node = Path(directory)
    while not node.exists():
        missing.append(node)
        if node.parent == node:
            break
        node = node.parent
    return list(reversed(missing))


def remove_if_empty(directories: List[Path]) -> None:
    """Remove folders we created, innermost first, but only if they are empty."""
    for directory in reversed(directories):
        _tick("rmdir")
        try:
            folder, name = _folder(directory)
        except OSError:
            continue
        try:
            os.rmdir(name, dir_fd=folder)
        except OSError:
            # Not empty (someone else put a file there), a link, or already gone.
            pass
        finally:
            os.close(folder)


def move_aside(source: Path, folder: Path) -> Path:
    """Move a file into ``folder`` under a free name. Nothing there is ever replaced.

    ``folder`` is created if needed, and must be a real folder inside the
    home folder: if it is a link that leads elsewhere, the move is refused.
    """
    make_dir(folder)
    source_dir, source_name = _folder(source)
    try:
        target_dir, _ = _folder(Path(folder) / "x")
    except BaseException:
        os.close(source_dir)
        raise
    try:
        name = source_name
        number = 2
        while True:
            try:
                os.lstat(name, dir_fd=target_dir)
            except FileNotFoundError:
                break
            name = f"{source_name}.{number}"
            number += 1
        _tick("move")
        os.rename(source_name, name, src_dir_fd=source_dir, dst_dir_fd=target_dir)
    finally:
        os.close(source_dir)
        os.close(target_dir)
    return Path(folder) / name
