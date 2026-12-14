"""Linux-only inotify watcher so aaah.daemon exits when package files change."""

from __future__ import annotations

import ctypes
import os
from collections.abc import Iterable
from pathlib import Path

# Linux inotify event flags (architecture-independent).
IN_MODIFY = 0x00000002
IN_ATTRIB = 0x00000004
IN_CLOSE_WRITE = 0x00000008
IN_MOVED_FROM = 0x00000040
IN_MOVED_TO = 0x00000080
IN_CREATE = 0x00000100
IN_DELETE = 0x00000200
IN_DELETE_SELF = 0x00000400
IN_MOVE_SELF = 0x00000800

WATCH_MASK = (
    IN_MODIFY
    | IN_ATTRIB
    | IN_CLOSE_WRITE
    | IN_MOVED_FROM
    | IN_MOVED_TO
    | IN_CREATE
    | IN_DELETE
    | IN_DELETE_SELF
    | IN_MOVE_SELF
)


def open_watcher(paths: Iterable[Path]) -> int | None:
    """Return a non-blocking, close-on-exec inotify fd watching paths, or None."""
    try:
        libc = ctypes.CDLL("libc.so.6", use_errno=True)
    except OSError:
        return None
    fd = int(libc.inotify_init())
    if fd < 0:
        return None
    os.set_inheritable(fd, False)
    os.set_blocking(fd, False)
    watched = 0
    for path in paths:
        if not path.exists():
            continue
        wd = int(libc.inotify_add_watch(fd, os.fsencode(path), WATCH_MASK))
        if wd >= 0:
            watched += 1
    if watched == 0:
        os.close(fd)
        return None
    return fd
