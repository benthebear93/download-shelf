"""Filesystem operations shared by the UI and its tests. No GUI dependency."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import os
from pathlib import Path
import stat
import time
from typing import Callable


PARTIAL_SUFFIXES = (".crdownload", ".part", ".partial", ".download", ".tmp")


@dataclass(frozen=True)
class Entry:
    path: Path
    name: str
    size: int
    modified_ns: int
    device: int
    inode: int
    mode: int

    @property
    def is_directory(self) -> bool:
        return stat.S_ISDIR(self.mode)

    @property
    def uri(self) -> str:
        # Do not resolve symlinks: the selected directory entry is the source.
        return self.path.as_uri()

    def still_matches(self) -> bool:
        try:
            current = self.path.lstat()
        except OSError:
            return False
        return (current.st_dev, current.st_ino, current.st_mode,
                current.st_size, current.st_mtime_ns) == (
                    self.device, self.inode, self.mode,
                    self.size, self.modified_ns)


def scan_directory(directory: Path) -> list[Entry]:
    """Scan immediate children only; a missing/unreadable directory raises OSError."""
    entries = []
    directory = directory.absolute()
    with os.scandir(directory) as children:
        for child in children:
            if child.name.startswith(".") or child.name.lower().endswith(PARTIAL_SUFFIXES):
                continue
            try:
                info = child.stat(follow_symlinks=False)
            except (FileNotFoundError, PermissionError):
                continue  # File disappeared or changed during enumeration.
            if not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)
                    or stat.S_ISLNK(info.st_mode)):
                continue
            entries.append(Entry(
                Path(child.path), child.name, info.st_size, info.st_mtime_ns,
                info.st_dev, info.st_ino, info.st_mode,
            ))
    return sorted(entries, key=lambda e: (-e.modified_ns, e.name.casefold(), e.name))


def filter_entries(entries: list[Entry], query: str) -> list[Entry]:
    words = query.casefold().split()
    return [e for e in entries if all(word in e.name.casefold() for word in words)]


def format_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1000 or unit == "TB":
            return f"{int(value)} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1000
    return ""


def format_age(modified_ns: int, now: float | None = None) -> str:
    seconds = max(0, (time.time() if now is None else now) - modified_ns / 1e9)
    if seconds < 60:
        return "Just now"
    if seconds < 3600:
        return f"{int(seconds // 60)}m ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)}h ago"
    if seconds < 7 * 86400:
        return f"{int(seconds // 86400)}d ago"
    return datetime.fromtimestamp(modified_ns / 1e9).strftime("%b %d")


def finish_move(entries: tuple[Entry, ...], trash: Callable[[Path], None]) -> list[str]:
    """Handle a receiver's successful MOVE/DELETE request, never a mere drag end.

    File managers generally move URI sources themselves. Missing originals are
    therefore expected. A receiver that copied and requests source deletion gets
    a recoverable trash operation, guarded against stale/replaced files. Directory
    drags advertise COPY/LINK only; recursively deleting a changing tree is unsafe.
    """
    problems = []
    for entry in entries:
        if not os.path.lexists(entry.path):
            continue
        if entry.is_directory or not entry.still_matches():
            problems.append(f"Kept changed source: {entry.name}")
            continue
        try:
            trash(entry.path)
        except Exception as error:
            problems.append(f"Could not move source to Trash: {entry.name}: {error}")
    return problems


@dataclass(frozen=True)
class TrashResult:
    trashed: tuple[Entry, ...]
    problems: tuple[str, ...]


def trash_entries(entries: tuple[Entry, ...], trash: Callable[[Path], None]) -> TrashResult:
    """Trash an explicit selection, including folders, without following symlinks.

    Stale/replaced entries are preserved and reported. A failed trash operation
    is never retried as permanent deletion. Missing entries have nothing to do.
    """
    trashed, problems = [], []
    for entry in entries:
        if not os.path.lexists(entry.path):
            continue
        if not entry.still_matches():
            problems.append(f"Kept changed item: {entry.name}. Select it again after refreshing.")
            continue
        try:
            trash(entry.path)
            trashed.append(entry)
        except Exception as error:
            problems.append(f"Could not move to Trash: {entry.name}: {error}")
    return TrashResult(tuple(trashed), tuple(problems))


def popup_geometry(anchor: list[int] | None, workarea: list[int],
                   width: int = 460, height: int = 560) -> tuple[int, int, int, int]:
    mx, my, mw, mh = workarea
    width, height = min(width, max(1, mw - 16)), min(height, max(1, mh - 16))
    x = (anchor[0] + anchor[2] - width) if anchor else mx + mw - width - 12
    y = (anchor[1] + anchor[3] + 8) if anchor else my + 8
    x = max(mx + 8, min(x, mx + mw - width - 8))
    y = max(my + 8, min(y, my + mh - height - 8))
    return x, y, width, height
