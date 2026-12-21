"""Run records: the undo ring, the write order, and the proof that an edit is done.

There is one record for each run (one `aaah` batch). For each file it has the old
text and a list of steps. Step 0 has the hash before the run changed the file, and
the edits of the batch that were already done then. Each task that changes the file
adds a step: the edits, and the hash after them. The record is saved before the
files are written, so each stop leaves a state that the next run can complete.
AST tools write the files themselves: their record is saved after the tool stops.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import os
import shutil
import stat
import tempfile
import time
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

MAX_UNDO_RUNS = 20
RUN_ID_ENV = "AAAH_RUN_ID"

DONE: Literal["done"] = "done"  # the hash of the file proves that the edit is done
TODO: Literal["todo"] = "todo"  # the hash of the file proves that it is not done
STALE: Literal["stale"] = "stale"  # it was done, but the file has another text now
State = Literal["done", "todo", "stale"] | None

# What the AST tools (rope, gopls, rf, node) can change, and where they never look.
SOURCE_SUFFIXES = frozenset(
    {".py", ".pyi", ".go", ".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs"}
)
SKIPPED_DIRS = frozenset(
    {".git", ".hg", ".svn", "__pycache__", ".venv", "venv", "node_modules"}
    | {".mypy_cache", ".pytest_cache", ".ruff_cache", ".tox"}
)


class FastEditError(RuntimeError):
    """Raised when an edit cannot be loaded, matched, validated, or applied."""


def state_dir(cwd: Path | None = None) -> Path:
    """Return external per-repo state dir (AAAH_STATE_DIR or XDG_STATE_HOME)."""
    override = os.environ.get("AAAH_STATE_DIR", "").strip()
    if override:
        return Path(override)
    target = (cwd or Path.cwd()).resolve()
    key = hashlib.sha256(str(target).encode("utf-8")).hexdigest()[:16]
    xdg = os.environ.get("XDG_STATE_HOME", "").strip()
    root = Path(xdg) if xdg else (Path.home() / ".local" / "state")
    return root / "aaah" / key


def new_run_id() -> str:
    """Return a run ID that sorts by time."""
    return f"{time.time_ns() // 1000:016d}-{os.getpid()}"


def edit_key(old: str | bytes, new: str | bytes, place: object = None) -> str:
    """Return the ID of an edit, as it is written in the batch."""
    parts = [
        (p.encode("utf-8", "surrogateescape") if isinstance(p, str) else p).replace(b"\r\n", b"\n")
        for p in (old, new, repr(place))
    ]
    digest = hashlib.sha256()
    for part in parts:
        digest.update(b"%d:%b" % (len(part), part))
    return digest.hexdigest()


def _hash(data: bytes | None) -> str:
    return "" if data is None else hashlib.sha256(data).hexdigest()


def _undo_dir(cwd: Path | None = None) -> Path:
    return state_dir(cwd) / "undo"


def _entries(cwd: Path | None = None) -> list[Path]:
    """Return the saved records, newest last."""
    udir = _undo_dir(cwd)
    found: list[tuple[int, str, Path]] = []
    for path in udir.glob("*.json") if udir.is_dir() else []:
        with contextlib.suppress(OSError):
            found.append((path.stat().st_mtime_ns, path.name, path))
    return [path for _, _, path in sorted(found)]


def _read(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    """Write a state file in one step, and flush it to disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle)
        handle.flush()
        os.fsync(handle.fileno())
    tmp.replace(path)


@dataclass
class FileWrite:
    """One file that a task changes."""

    path: Path
    old: bytes | None
    new: bytes | None
    keys: list[str] = field(default_factory=list)
    mode: int | None = None


class FileRecord:
    """What the newest run that changed a file says about this file now."""

    def __init__(self, steps: list[dict[str, Any]], data: bytes | None, *, same_run: bool) -> None:
        self.steps = steps
        self.same_run = same_run
        now = _hash(data)
        self._at = max((i for i, step in enumerate(steps) if step.get("hash") == now), default=-1)

    def state(self, key: str) -> State:
        first = next((i for i, step in enumerate(self.steps) if key in step.get("edits", [])), None)
        if first is None:
            return None
        if self._at < 0:
            return STALE
        return DONE if first <= self._at else TODO


class TaskRecords:
    """Read and write the records for one task."""

    def __init__(self, *, check: bool, cwd: Path | None = None) -> None:
        self.check = check
        self.cwd = cwd
        env_id = os.environ.get(RUN_ID_ENV, "").strip()
        self.in_run = bool(env_id)
        self.run_id = env_id or new_run_id()
        self._ring: list[dict[str, Any]] | None = None
        self._done: dict[str, list[str]] = {}

    def file(self, path: Path, data: bytes | None) -> FileRecord:
        """Return the record of the newest run that changed this file."""
        if self._ring is None:
            self._ring = [_read(entry) for entry in reversed(_entries(self.cwd))]
        for payload in self._ring:
            for item in payload.get("files", []):
                if item.get("path") == str(path):
                    same = self.check and self.in_run and payload.get("run") == self.run_id
                    return FileRecord(item.get("steps", []), data, same_run=same)
        return FileRecord([], data, same_run=False)

    # ---------- edits that were done before this run changed the file ----------

    def _carry_path(self) -> Path:
        return state_dir(self.cwd) / "done" / f"{self.run_id}.json"

    def mark_done(self, path: Path, key: str) -> None:
        self._done.setdefault(str(path), []).append(key)

    def save_done(self) -> None:
        """Keep the finished edits for later tasks of this run."""
        if self.check or not self.in_run or not self._done:
            return
        saved = _read(self._carry_path())
        for path, keys in self._done.items():
            saved[path] = sorted({*saved.get(path, []), *keys})
        _write_json(self._carry_path(), saved)

    # ---------- AST tasks: they have no edits, so keep the request and its files ----------

    def _request(self, req: dict[str, Any]) -> tuple[str, list[str]]:
        """Return the ID of a request, and the hashes of its files now."""
        args = {k: v for k, v in req.items() if k not in ("check", "want_diff")}
        key = edit_key(json.dumps(args, sort_keys=True, default=str), "request")
        names = [str(req[k]) for k in ("path", "to") if req.get(k)]
        cwd = self.cwd or Path.cwd()
        paths = [base / name for name in names for base in (Path(req.get("root") or cwd), cwd)]
        return key, [_hash(p.read_bytes() if p.is_file() else None) for p in paths]

    def save_request(self, req: dict[str, Any]) -> None:
        if self.in_run and not self.check:
            key, hashes = self._request(req)
            _write_json(self._carry_path(), {**_read(self._carry_path()), key: hashes})

    def changed_later(self, req: dict[str, Any]) -> bool:
        """Tell if this run did the request, and a later task then changed its files."""
        if not (self.in_run and self.check):
            return False
        key, hashes = self._request(req)
        return _read(self._carry_path()).get(key, hashes) != hashes

    # ---------- AST tools write the files themselves: compare before and after ----------

    def snapshot(self, req: dict[str, Any]) -> Snapshot:
        """Read the source files that the request can change."""
        if self.check:
            return {}
        return {path: (info, path.read_bytes()) for path, info in _sources(req, self.cwd)}

    def save_changes(self, req: dict[str, Any], before: Snapshot) -> None:
        """Save the files that are different from the snapshot."""
        if not self.check and (writes := _changes(before, dict(_sources(req, self.cwd)))):
            self._add_step(writes)

    # ---------- write ----------

    def commit(self, writes: list[FileWrite]) -> None:
        """Save the record first, then write the files in the given order."""
        if self.check or not writes:
            return
        staged: list[tuple[Path, Path]] = []
        try:
            staged.extend((_stage(item.path, item.new or b""), item.path) for item in writes)
            self._add_step(writes)
            for tmp, target in staged:
                _replace(tmp, target)
        finally:
            for tmp, _ in staged:
                tmp.unlink(missing_ok=True)

    def _add_step(self, writes: list[FileWrite]) -> None:
        keep_text = os.environ.get("AAAH_NO_UNDO") != "1"
        entry = _undo_dir(self.cwd) / f"{self.run_id}.json"
        payload: dict[str, Any] = _read(entry) or {
            "run": self.run_id,
            "undo": keep_text,
            "files": [],
        }
        items: dict[str, dict[str, Any]] = {item["path"]: item for item in payload["files"]}
        carried = _read(self._carry_path()) if self.in_run else {}
        for write in writes:
            name = str(write.path)
            done = [*carried.get(name, []), *self._done.get(name, [])]
            if name not in items:
                old = write.old if keep_text else None
                items[name] = {
                    "path": name,
                    "existed": write.old is not None,
                    "mode": write.mode,
                    "data": base64.b64encode(old or b"").decode("ascii"),
                    "steps": [{"hash": _hash(write.old), "edits": sorted(set(done))}],
                }
                payload["files"].append(items[name])
            step = {"hash": _hash(write.new), "edits": sorted({*write.keys, *done})}
            items[name]["steps"].append(step)
        _write_json(entry, payload)
        others = [path for path in _entries(self.cwd) if path != entry]
        for stale in others[: max(0, len(others) - MAX_UNDO_RUNS + 1)]:
            stale.unlink(missing_ok=True)


Snapshot = dict[Path, tuple[os.stat_result, bytes]]


def _project_dir(root: Path) -> Path:
    """Return the git project of root: gopls and tsserver also change files above root."""
    for path in (root, *root.parents):
        if path == Path.home():
            break
        if (path / ".git").exists():
            return path
    return root


def _sources(req: dict[str, Any], cwd: Path | None) -> Iterator[tuple[Path, os.stat_result]]:
    """Find the source files of the project, and the files that the request names."""
    root = Path(req.get("root") or cwd or Path.cwd()).resolve()
    found = {(root / str(req[key])).resolve() for key in ("path", "to") if req.get(key)}
    for folder, dirs, names in os.walk(_project_dir(root)):
        dirs[:] = [name for name in dirs if name not in SKIPPED_DIRS]
        paths = (Path(folder, name) for name in names if Path(name).suffix in SOURCE_SUFFIXES)
        found.update(path.resolve() if path.is_symlink() else path for path in paths)
    for path in found:
        with contextlib.suppress(OSError):
            info = path.stat()
            if stat.S_ISREG(info.st_mode):
                yield path, info


def _same_file(old: os.stat_result, new: os.stat_result) -> bool:
    return (old.st_mtime_ns, old.st_size, old.st_ino) == (new.st_mtime_ns, new.st_size, new.st_ino)


def _changes(before: Snapshot, now: dict[Path, os.stat_result]) -> list[FileWrite]:
    writes: list[FileWrite] = []
    for path in sorted({*before, *now}):
        info, old = before.get(path, (None, None))
        if info is not None and path in now and _same_file(info, now[path]):
            continue
        new = path.read_bytes() if path in now else None
        if new != old:
            mode = stat.S_IMODE(info.st_mode) if info is not None else None
            writes.append(FileWrite(path, old, new, mode=mode))
    return writes


def end_run(run_id: str, cwd: Path | None = None) -> None:
    """Remove the notes that only the tasks of one run need."""
    (state_dir(cwd) / "done" / f"{run_id}.json").unlink(missing_ok=True)


def new_file_mode() -> int:
    """Return the mode that the user's umask gives a new file."""
    mask = os.umask(0)
    os.umask(mask)
    return 0o666 & ~mask


def _stage(target: Path, data: bytes) -> Path:
    """Write data to a temporary file next to the target."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=target.parent, suffix=target.suffix)
    tmp = Path(name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        if target.exists():
            shutil.copymode(target, tmp)
        else:
            tmp.chmod(new_file_mode())
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return tmp


def _replace(tmp: Path, target: Path) -> None:
    tmp.replace(target)


def atomic_replace(target: Path, data: bytes) -> None:
    """Write one file in one step, with no record."""
    tmp = _stage(target, data)
    try:
        _replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def list_undo(*, cwd: Path | None = None) -> list[str]:
    """Return summary lines for the saved runs (newest last)."""
    out: list[str] = []
    for entry in _entries(cwd):
        paths: Iterable[str] = (item["path"] for item in _read(entry).get("files", []))
        out.append(f"{entry.stem}: {', '.join(paths)}")
    return out


def apply_undo(*, cwd: Path | None = None) -> list[str]:
    """Restore all files of the newest run, and remove its record."""
    entries = _entries(cwd)
    if not entries:
        raise FastEditError("aaah undo: nothing to undo")
    latest = entries[-1]
    payload = _read(latest)
    if payload.get("undo") is False:
        old = [item["path"] for item in payload.get("files", []) if item.get("existed")]
        new = [item["path"] for item in payload.get("files", []) if not item.get("existed")]
        steps = [f"restore with git: {', '.join(old)}"] if old else []
        steps += [f"delete: {', '.join(new)}"] if new else []
        raise FastEditError(f"aaah undo: no saved text (AAAH_NO_UNDO=1). Option: {'; '.join(steps)}")
    restored: list[str] = []
    for item in payload.get("files", []):
        target = Path(item["path"])
        if item.get("existed"):
            gone = not target.exists()
            atomic_replace(target, base64.b64decode(item["data"]))
            if gone and item.get("mode") is not None:
                target.chmod(item["mode"])
        elif target.exists():
            target.unlink()
        restored.append(str(target))
    latest.unlink(missing_ok=True)
    return restored
