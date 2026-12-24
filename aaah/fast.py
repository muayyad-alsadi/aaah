"""In-process text_replace engine: auto-validation, autofix, and closest-window diff."""

from __future__ import annotations

import configparser
import contextlib
import difflib
import hashlib
import itertools
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from bisect import bisect_left, bisect_right
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from aaah.records import (
    DONE,
    STALE,
    FastEditError,
    FileRecord,
    FileWrite,
    TaskRecords,
    apply_undo,
    atomic_replace,
    edit_key,
    list_undo,
    new_file_mode,
    state_dir,
)

MAX_DIFF_LINES = 40


class _YamlCheckLoader(yaml.SafeLoader):
    """SafeLoader that accepts Ansible custom tags like !unsafe."""


def _construct_ansible_tag(loader: yaml.SafeLoader, _suffix: str, node: yaml.Node) -> Any:
    if isinstance(node, yaml.MappingNode):
        return loader.construct_mapping(node)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node)
    return loader.construct_scalar(node)


_YamlCheckLoader.add_multi_constructor("!", _construct_ansible_tag)


_GO_FIX = "Install Go, then send the task again"


def ensure_go_binary(src_go: Path, name: str) -> Path:
    """Compile and cache a bundled Go helper binary under XDG_CACHE_HOME."""
    try:
        src_bytes = src_go.read_bytes()
    except OSError as exc:
        raise FastEditError(f"cannot read {src_go}: {exc}. {_GO_FIX}") from exc
    digest = hashlib.sha256(
        src_bytes + b"\0" + sys.platform.encode("utf-8")
    ).hexdigest()[:12]
    xdg = os.environ.get("XDG_CACHE_HOME", "").strip()
    cache_root = (Path(xdg) if xdg else (Path.home() / ".cache")) / "aaah" / "bin"
    ext = ".exe" if sys.platform == "win32" else ""
    target = cache_root / f"{name}-{digest}{ext}"
    if target.is_file() and os.access(target, os.X_OK):
        return target
    cache_root.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=cache_root, prefix=f".{name}-", suffix=ext)
    os.close(fd)
    tmp_path = Path(tmp_name)
    built = False
    try:
        proc = subprocess.run(
            ["go", "build", "-o", str(tmp_path), str(src_go)],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout).strip()
            raise FastEditError(f"failed to build {name}: {detail}. {_GO_FIX}")
        tmp_path.chmod(0o755)
        tmp_path.replace(target)
        built = True
    finally:
        if not built:
            tmp_path.unlink(missing_ok=True)
    return target


def run_go_binary(
    src_go: Path,
    name: str,
    args: list[str],
    *,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a cached Go helper binary with the given arguments."""
    exe = ensure_go_binary(src_go, name)
    return subprocess.run(
        [str(exe), *args],
        cwd=str(cwd) if cwd is not None else None,
        capture_output=True,
        text=True,
        check=False,
    )


def _validate_in_process(data: bytes, raw_path: str, suffix: str) -> bool:
    """Run zero-cost in-process validators for Python, JSON, YAML, XML, SVG, and INI.

    Returns True when handled in-process.
    """
    if suffix == ".py":
        try:
            compile(data.decode("utf-8"), raw_path, "exec")
        except (SyntaxError, UnicodeDecodeError) as exc:
            raise FastEditError(f"{raw_path}: python syntax error: {exc}") from exc
        return True
    if suffix == ".json":
        try:
            json.loads(data.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise FastEditError(f"{raw_path}: invalid JSON: {exc}") from exc
        return True
    if suffix in (".yml", ".yaml"):
        try:
            yaml.compose(data.decode("utf-8"))
        except (yaml.YAMLError, UnicodeDecodeError) as exc:
            raise FastEditError(f"{raw_path}: invalid YAML: {exc}") from exc
        return True
    if suffix in (".xml", ".svg"):
        try:
            ET.fromstring(data)  # noqa: S314
        except ET.ParseError as exc:
            raise FastEditError(f"{raw_path}: invalid XML: {exc}") from exc
        return True
    if suffix in (".ini", ".cfg"):
        try:
            cp = configparser.ConfigParser(interpolation=None)
            cp.read_string(data.decode("utf-8"))
        except (configparser.Error, UnicodeDecodeError) as exc:
            raise FastEditError(f"{raw_path}: invalid INI: {exc}") from exc
        return True
    return False


_JS_SUFFIXES = frozenset({".js", ".mjs", ".cjs"})
_TS_SUFFIXES = frozenset({".ts", ".tsx", ".jsx", ".mts", ".cts"})
_JS_TS_SUFFIXES = _JS_SUFFIXES | _TS_SUFFIXES
_JUST_FORMAT_RE = re.compile(r"^format(?:\s+[^:]*)?:(?!=)")


def _ts_refactor_script() -> Path:
    """Return the bundled Node TypeScript refactor/validation helper script."""
    return Path(__file__).resolve().parent / "roles" / "ast_refactor" / "files" / "ts_refactor.mjs"


def find_js_format_cmd(cwd: Path) -> list[str] | None:
    """Discover a project JS/TS format command by convention (package.json or justfile)."""
    pkg_json = cwd / "package.json"
    if pkg_json.is_file():
        try:
            pkg = json.loads(pkg_json.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pkg = None
        if isinstance(pkg, dict):
            scripts = pkg.get("scripts")
            if isinstance(scripts, dict) and isinstance(scripts.get("format"), str) and scripts["format"].strip():
                if (cwd / "pnpm-lock.yaml").is_file():
                    cmd = ["pnpm", "run", "format", "--"]
                elif (cwd / "yarn.lock").is_file():
                    cmd = ["yarn", "format"]
                elif (cwd / "bun.lockb").is_file() or (cwd / "bun.lock").is_file():
                    cmd = ["bun", "run", "format", "--"]
                else:
                    cmd = ["npm", "run", "format", "--"]
                if shutil.which(cmd[0]):
                    return cmd
    for name in ("justfile", "Justfile"):
        jf = cwd / name
        if jf.is_file() and shutil.which("just"):
            try:
                text = jf.read_text(encoding="utf-8")
            except OSError:
                continue
            if any(_JUST_FORMAT_RE.match(line) for line in text.splitlines()):
                return ["just", "format"]
    return None


def _default_validator(suffix: str) -> str | None:
    """Return an external validator command for extensions not checked in-process."""
    if suffix == ".go" and shutil.which("gofmt"):
        return "gofmt -e %s"
    if suffix in _JS_SUFFIXES and shutil.which("node"):
        return "node --check %s"
    if suffix in _TS_SUFFIXES and shutil.which("node"):
        return f"node {shlex.quote(str(_ts_refactor_script()))} --validate %s"
    return None


def _run_external_validator(tmp_path: Path, validate: str, raw_path: str) -> None:
    if "%s" not in validate:
        raise FastEditError(f"{raw_path}: validate command must include %s. Add %s where the path goes")
    cmd = [
        str(tmp_path) if part == "%s" else part.replace("%s", str(tmp_path))
        for part in shlex.split(validate)
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise FastEditError(f"{raw_path}: validate failed ({validate}): {detail}")


def _run_autofix(tmp_path: Path, suffix: str) -> bytes:
    """Optionally clean up imports in-flight on the temp file before validation."""
    cmd: list[str] | None = None
    if suffix == ".go":
        if shutil.which("goimports"):
            cmd = ["goimports", "-w", str(tmp_path)]
        elif shutil.which("gopls"):
            cmd = ["gopls", "imports", "-w", str(tmp_path)]
        elif shutil.which("gofmt"):
            cmd = ["gofmt", "-w", str(tmp_path)]
    elif suffix == ".py" and shutil.which("ruff"):
        cmd = ["ruff", "check", "--select", "F401,I", "--fix", "--quiet", str(tmp_path)]
    elif suffix in _JS_TS_SUFFIXES:
        fmt = find_js_format_cmd(Path.cwd())
        if fmt is not None:
            cmd = [*fmt, str(tmp_path)]
    if cmd is not None:
        subprocess.run(cmd, capture_output=True, text=True, check=False)
    return tmp_path.read_bytes()


def validate_and_write(
    path: Path,
    data: bytes,
    *,
    validate: str | bool | None = None,
    autofix: bool = False,
    raw_path: str = "",
    apply: bool = True,
) -> bytes:
    """Validate (auto by default) and atomically write data to path.

    Returns the final bytes (which may differ from data when autofix=True).
    """
    target = path.resolve()
    if apply:
        target.parent.mkdir(parents=True, exist_ok=True)
    label = raw_path or str(path)
    suffix = target.suffix.lower()

    if not autofix and validate is None and _validate_in_process(data, label, suffix):
        if apply:
            atomic_replace(target, data)
        return data

    tmp_dir = target.parent if target.parent.is_dir() else None
    fd, tmp_name = tempfile.mkstemp(dir=tmp_dir, suffix=target.suffix)
    tmp_path = Path(tmp_name)
    replaced = False
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        final_data = _run_autofix(tmp_path, suffix) if autofix else data
        if validate is False or (isinstance(validate, str) and validate.lower() in ("false", "none")):
            pass
        elif isinstance(validate, str):
            _run_external_validator(tmp_path, validate, label)
        else:
            if not _validate_in_process(final_data, label, suffix):
                ext_cmd = _default_validator(suffix)
                if ext_cmd:
                    _run_external_validator(tmp_path, ext_cmd, label)
        if apply:
            if target.exists():
                shutil.copymode(target, tmp_path)
            else:
                tmp_path.chmod(new_file_mode())
            tmp_path.replace(target)
            replaced = True
        return final_data
    finally:
        if not replaced and tmp_path.exists():
            tmp_path.unlink()


def _stripped_hit(
    text_str: str, lines: list[str]
) -> tuple[int, list[str]] | None:
    """Return the unique window matching lines after stripping indentation."""
    file_lines = text_str.splitlines(keepends=True)
    count = len(lines)
    if not count or count > len(file_lines):
        return None
    core = [line.lstrip(" \t") for line in lines]
    hit = -1
    for idx in range(len(file_lines) - count + 1):
        if [line.lstrip(" \t") for line in file_lines[idx : idx + count]] == core:
            if hit >= 0:
                return None
            hit = idx
    if hit < 0:
        return None
    return hit, file_lines[hit : hit + count]


def _indent_transform(
    pairs: list[tuple[str, str]], *, check_base: bool = False
) -> Callable[[str], str | None] | None:
    """Build a uniform line-indent transform from (old_indent, new_indent) pairs.

    Supports uniform prefix add/drop and uniform spaces <-> tabs conversion.
    """
    if not pairs:
        return None
    # 1. Pure uniform prefix add/drop (spaces or tabs of the same style).
    add: str | None = None
    drop: str | None = None
    prefix_ok = True
    for old_ind, new_ind in pairs:
        if new_ind.startswith(old_ind):
            la, ld = new_ind[len(old_ind) :], ""
        elif old_ind.startswith(new_ind):
            la, ld = "", old_ind[len(new_ind) :]
        else:
            prefix_ok = False
            break
        if add is None:
            add, drop = la, ld
        elif (add, drop) != (la, ld):
            prefix_ok = False
            break
    if prefix_ok and (add or drop):
        old_base = min(oi for oi, _ in pairs)
        if drop:
            drop_str = drop

            def _drop(line: str) -> str | None:
                if check_base and not line.startswith(old_base):
                    return None
                return line[len(drop_str) :] if line.startswith(drop_str) else None

            return _drop
        add_str = add or ""
        return lambda line: add_str + line

    # 2. Uniform spaces <-> tabs conversion (e.g. 4 spaces <-> 1 tab in Go/Python).
    old_chars = {ch for oi, _ in pairs for ch in oi}
    new_chars = {ch for _, ni in pairs for ch in ni}
    if old_chars == {" "} and new_chars == {"\t"}:
        base_oi, base_ni = min(pairs, key=lambda p: len(p[0]))
        base_old, base_new = len(base_oi), len(base_ni)
        step: int | None = None
        for oi, ni in pairs:
            d_old, d_new = len(oi) - base_old, len(ni) - base_new
            if d_old == 0 and d_new == 0:
                continue
            if d_old <= 0 or d_new <= 0 or d_old % d_new != 0:
                return None
            ratio = d_old // d_new
            if step is None:
                step = ratio
            elif step != ratio:
                return None
        if step is None:
            if base_old <= 0 or base_new <= 0 or base_old % base_new != 0:
                return None
            step = base_old // base_new
        step_val = step

        def _spaces_to_tabs(line: str) -> str | None:
            rest = line.lstrip(" \t")
            ind = line[: len(line) - len(rest)]
            if "\t" in ind:
                return None
            n = len(ind)
            if n < base_old or (n - base_old) % step_val != 0:
                return None
            return "\t" * (base_new + (n - base_old) // step_val) + rest

        return _spaces_to_tabs

    if old_chars == {"\t"} and new_chars == {" "}:
        base_oi, base_ni = min(pairs, key=lambda p: len(p[0]))
        base_old, base_new = len(base_oi), len(base_ni)
        step = None
        for oi, ni in pairs:
            d_old, d_new = len(oi) - base_old, len(ni) - base_new
            if d_old == 0 and d_new == 0:
                continue
            if d_old <= 0 or d_new <= 0 or d_new % d_old != 0:
                return None
            ratio = d_new // d_old
            if step is None:
                step = ratio
            elif step != ratio:
                return None
        if step is None:
            if base_old <= 0 or base_new <= 0 or base_new % base_old != 0:
                return None
            step = base_new // base_old
        step_val = step

        def _tabs_to_spaces(line: str) -> str | None:
            rest = line.lstrip(" \t")
            ind = line[: len(line) - len(rest)]
            if " " in ind:
                return None
            t = len(ind)
            if t < base_old:
                return None
            return " " * (base_new + (t - base_old) * step_val) + rest

        return _tabs_to_spaces

    return None


def _repair_indent(
    text_str: str, old_str: str, new_str: str
) -> tuple[str, str] | None:
    """Return (actual_old, shifted_new) when only leading indent differs.

    The repair is strict: every non-blank old line must match a unique
    window after stripping leading whitespace, and the indent shift must be
    the same on every line. Then new_str gets the same shift.
    """
    old_lines = old_str.splitlines(keepends=True)
    if not old_lines:
        return None
    found = _stripped_hit(text_str, old_lines)
    if found is None:
        return None
    _, actual_lines = found
    pairs = [
        (
            old_line[: len(old_line) - len(old_line.lstrip(" \t"))],
            actual[: len(actual) - len(actual.lstrip(" \t"))],
        )
        for old_line, actual in zip(old_lines, actual_lines, strict=False)
        if old_line.strip()
    ]
    transform = _indent_transform(pairs, check_base=True)
    if transform is None:
        return None
    shifted_lines: list[str] = []
    for line in new_str.splitlines(keepends=True):
        if not line.strip():
            shifted_lines.append(line)
        else:
            mapped = transform(line)
            if mapped is None:
                return None
            shifted_lines.append(mapped)
    shifted = "".join(shifted_lines)
    actual_text = "".join(actual_lines)
    if text_str.count(actual_text) != 1:
        return None
    return actual_text, shifted


def _indent_hint(text_str: str, old_str: str) -> str:
    lines = old_str.splitlines(keepends=True)
    non_blank = [line for line in lines if line.strip()]
    if not non_blank:
        return ""
    min_indent = min(len(line) - len(line.lstrip(" ")) for line in non_blank)
    for delta in (-2, 2, -4, 4, -6, 6, -8, 8, -1, 1, -3, 3):
        if delta < 0 and -delta > min_indent:
            continue
        shifted = "".join(
            line
            if not line.strip()
            else (line[-delta:] if delta < 0 else (" " * delta) + line)
            for line in lines
        )
        if text_str.count(shifted) == 1:
            return (
                f" (hint: matches once if shifted by {delta:+d} spaces; "
                "check YAML '|2' indent or use old/new files)"
            )
    return ""


def _closest_window_hint(text_str: str, old_str: str) -> str:
    """Return a short unified diff against the closest matching window in text_str."""
    old_lines = old_str.splitlines(keepends=True)
    file_lines = text_str.splitlines(keepends=True)
    if not old_lines or not file_lines:
        return ""
    win = len(old_lines)
    best_ratio = 0.0
    best_idx = 0
    limit = max(1, len(file_lines) - win + 1)
    matcher = difflib.SequenceMatcher(None, "", old_str, autojunk=False)
    for idx in range(limit):
        matcher.set_seq1("".join(file_lines[idx : idx + win]))
        if matcher.real_quick_ratio() > best_ratio and matcher.quick_ratio() > best_ratio:
            ratio = matcher.ratio()
            if ratio > best_ratio:
                best_ratio = ratio
                best_idx = idx
    if best_ratio < 0.45:
        return ""
    actual = file_lines[best_idx : best_idx + win]
    diff_lines = list(
        difflib.unified_diff(
            old_lines,
            actual,
            fromfile="expected",
            tofile=f"actual:L{best_idx + 1}",
            n=1,
        )
    )
    if not diff_lines:
        return ""
    snippet = "".join(diff_lines[:10]).rstrip("\n")
    percent = min(int(best_ratio * 100), 99)  # it is not equal, so never 100%
    return f"\nclosest match near line {best_idx + 1} ({percent}%):\n{snippet}"


def format_diff(raw_path: str, old: bytes, new: bytes, *, max_lines: int = MAX_DIFF_LINES) -> str:
    """Build a compact capped unified diff for terminal/UI review."""
    try:
        old_lines = old.decode("utf-8").splitlines(keepends=True)
        new_lines = new.decode("utf-8").splitlines(keepends=True)
    except UnicodeDecodeError:
        return f"--- {raw_path} (binary changed: {len(old)} -> {len(new)} bytes)"
    diff = list(
        difflib.unified_diff(old_lines, new_lines, fromfile=f"a/{raw_path}", tofile=f"b/{raw_path}")
    )
    if not diff:
        return ""
    if len(diff) > max_lines:
        omitted = len(diff) - max_lines
        diff = [*diff[:max_lines], f"... ({omitted} more diff lines omitted)\n"]
    return "".join(diff).rstrip("\n")


class AppliedEdits:
    """What the run records say about the text_replace edits of one file."""

    def __init__(self, record: FileRecord) -> None:
        self.record = record
        self.new_keys: set[str] = set()

    def add(self, key: str) -> None:
        self.new_keys.add(key)

    def is_done(self, key: str) -> bool:
        return self.record.state(key) == DONE

    def has(self, key: str) -> bool:
        return key in self.new_keys or self.record.state(key) in (DONE, STALE)


def _edit_is_done(text: bytes, old: bytes, new: bytes, *, recorded: bool) -> bool:
    """Return True when a recorded edit still has its result in text.

    Text that is there with no record is not proof: the old text can have a typo,
    or the new text can be at another place.
    """
    return recorded and new in text and (old in new or old not in text)


def _indent_shifted_edit_is_done(text_str: str, new_str: str, *, recorded: bool) -> bool:
    """Do the _edit_is_done check with indentation stripped, like the repair."""
    new_lines = new_str.splitlines(keepends=True)
    return recorded and (not new_lines or _stripped_hit(text_str, new_lines) is not None)


class _NotFoundError(FastEditError):
    """The old text is not in the file."""


@dataclass
class Place:
    """One match in the file before the task, and its new text."""

    start: int
    end: int
    new: bytes
    match: tuple[int, int] = (-1, -1)

    def trim(self, text: bytes) -> None:
        """Keep the part that changes: the same first and last lines are only context."""
        self.match = (self.start, self.end)
        old_lines = text[self.start : self.end].splitlines(keepends=True)
        new_lines = self.new.splitlines(keepends=True)
        while old_lines and new_lines and old_lines[0] == new_lines[0]:
            self.start += len(old_lines.pop(0))
            new_lines.pop(0)
        while old_lines and new_lines and old_lines[-1] == new_lines[-1]:
            self.end -= len(old_lines.pop())
            new_lines.pop()
        self.new = b"".join(new_lines)


@dataclass
class Located:
    """One edit, and all the places where it matches."""

    idx: int
    raw_path: str
    label: str
    replace_all: bool
    places: list[Place]
    key: str


def _find_all(text: bytes, old: bytes) -> list[int]:
    starts: list[int] = []
    at = text.find(old)
    while at >= 0:
        starts.append(at)
        at = text.find(old, at + len(old))
    return starts


def _line(text: bytes, at: int) -> int:
    return text.count(b"\n", 0, at) + 1


def _many_matches(raw_path: str, text: bytes, starts: list[int], label: str) -> str:
    """Say where the old text is, and what to do next."""
    lines = list(dict.fromkeys(_line(text, at) for at in starts))
    places = ", ".join(f"{raw_path}:{line}" for line in lines[:5]) + (" ..." if len(lines) > 5 else "")
    return f"{len(starts)} matches: {places}. Add a line to {label}, or set replace_all: true"


def _load_edit_bytes(
    edit: dict[str, Any],
    default_path: str | None = None,
    default_replace_all: bool = False,
) -> tuple[str, bytes, bytes, str, str | bool | None, bool]:
    raw_path = edit.get("path") or default_path
    if not isinstance(raw_path, str) or not raw_path:
        raise FastEditError(
            "text_replace: each edit requires a non-empty 'path' "
            "(or set a task-level path)"
        )
    if edit.get("old") is not None and edit.get("new") is not None:
        old = Path(edit["old"]).read_bytes()
        new = Path(edit["new"]).read_bytes()
        label = str(edit["old"])
    elif "old_text" in edit and "new_text" in edit:
        old_val = "" if edit["old_text"] is None else str(edit["old_text"])
        new_val = "" if edit["new_text"] is None else str(edit["new_text"])
        old = old_val.encode("utf-8")
        new = new_val.encode("utf-8")
        label = "old_text"
    else:
        raise FastEditError(f"{raw_path}: provide either old/new or old_text/new_text")
    if not old:
        raise FastEditError(f"{raw_path}: the old text ({label}) is empty. Write the text to change")
    validate = edit.get("validate")
    if validate is not None and not isinstance(validate, str | bool):
        raise FastEditError(f"{raw_path}: validate must be a string or bool")
    if isinstance(validate, str) and not validate.strip():
        raise FastEditError(f"{raw_path}: validate must be a non-empty string")
    replace_all = edit.get("replace_all", default_replace_all)
    if not isinstance(replace_all, bool):
        raise FastEditError(f"{raw_path}: replace_all must be a bool")
    return raw_path, old, new, label, validate, replace_all


def _unescape_pair(old: bytes, new: bytes) -> tuple[bytes, bytes] | None:
    """Return (old, new) with double-escaped JSON newlines/tabs decoded."""

    def unescape(raw: bytes) -> bytes:
        return (
            raw.replace(b"\\r\\n", b"\r\n")
            .replace(b"\\n", b"\n")
            .replace(b"\\t", b"\t")
        )

    old2, new2 = unescape(old), unescape(new)
    if old2 == old and new2 == new:
        return None
    return old2, new2


def _locate(
    raw_path: str,
    text: bytes,
    old: bytes,
    new: bytes,
    label: str,
    *,
    recorded: bool,
    same_run: bool = False,
    replace_all: bool = False,
) -> list[Place]:
    """Return the places of one edit in the file before the task. No place: it is done."""
    if old == new:
        return []
    # Preserve CRLF files when edits carry LF line endings.
    if b"\r\n" in text and b"\r\n" not in old and b"\r\n" not in new:
        breaks = [at - i for i, at in enumerate(_find_all(text, b"\r\n"))]
        places = _locate(
            raw_path,
            text.replace(b"\r\n", b"\n"),
            old,
            new,
            label,
            recorded=recorded,
            same_run=same_run,
            replace_all=replace_all,
        )
        return [
            Place(
                p.start + bisect_left(breaks, p.start),
                p.end + bisect_left(breaks, p.end),
                p.new.replace(b"\n", b"\r\n"),
            )
            for p in places
        ]
    # Match full-line edits at EOF when the target file omits a trailing newline.
    if old.endswith(b"\n") and old not in text and not text.endswith(b"\n"):
        old_eof = old[:-1]
        new_eof = new[:-1] if new.endswith(b"\n") else new
        if (
            new_eof
            and text.endswith(new_eof)
            and _edit_is_done(text, old_eof, new_eof, recorded=recorded)
        ):
            return []
        if old_eof and text.endswith(old_eof) and text.count(old_eof) == 1:
            return [Place(len(text) - len(old_eof), len(text), new_eof)]
    cand_old, cand_new = old, new
    if old not in text:
        pair = _unescape_pair(old, new)
        if pair is not None and pair[0] in text:
            cand_old, cand_new = pair
    if recorded and same_run and cand_old not in text:
        return []  # this run made the edit, and a later task changed the file
    done = not (replace_all and cand_old in text.replace(cand_new, b"\0")) and _edit_is_done(
        text, cand_old, cand_new, recorded=recorded
    )
    if not done and old not in text:
        pair = _unescape_pair(old, new)
        if pair is not None:
            done = _edit_is_done(text, *pair, recorded=recorded)
    if not done and cand_old not in text:
        with contextlib.suppress(UnicodeDecodeError):
            done = _indent_shifted_edit_is_done(
                text.decode("utf-8"), cand_new.decode("utf-8"), recorded=recorded
            )
    if done:
        return []
    starts = _find_all(text, cand_old)
    if not starts:
        return _repaired_or_error(raw_path, text, cand_old, cand_new, label)
    if cand_old in cand_new and cand_new in text:
        # Do not expand the places that already have the new text.
        there = _find_all(text, cand_new)
        size, full = len(cand_old), len(cand_new)
        fresh = [s for s in starts if not any(at <= s and s + size <= at + full for at in there)]
        if not fresh:
            raise FastEditError(
                f"{raw_path}: the new text is already at L{_line(text, there[0])}. "
                "Remove this edit; to add the text again, add a line to old_text"
            )
        starts = fresh
    return [Place(at, at + len(cand_old), cand_new) for at in starts]


def _repaired_or_error(
    raw_path: str, text: bytes, old: bytes, new: bytes, label: str
) -> list[Place]:
    """The old text is not there: try another indentation, or say what is there."""
    hint = ""
    with contextlib.suppress(UnicodeDecodeError):
        text_str, old_str = text.decode("utf-8"), old.decode("utf-8")
        repair = _repair_indent(text_str, old_str, new.decode("utf-8"))
        if repair is not None:
            actual, shifted = (part.encode("utf-8") for part in repair)
            return [Place(at, at + len(actual), shifted) for at in _find_all(text, actual)]
        hint = _indent_hint(text_str, old_str) or _closest_window_hint(text_str, old_str)
        if new and new in text and new not in old:
            hint += (
                "\n(the new text is already in the file; "
                "if this edit is done, remove it from the batch)"
            )
    raise _NotFoundError(
        f"{raw_path}: the old text ({label}) is there 0 times; it must be there once. "
        f"Copy it from the file{hint}"
    )


def _outside(text: bytes, places: list[Place], news: list[bytes]) -> list[Place]:
    """Return the places that are not in one of these new texts."""
    there = [
        (at, at + len(form))
        for new in news
        for form in {new, new.replace(b"\n", b"\r\n")}
        if form
        for at in _find_all(text, form)
    ]
    return [p for p in places if not any(a <= p.start and p.end <= b for a, b in there)]


def _choose_places(text: bytes, edits: list[Located]) -> list[str]:
    """Drop the matches that another edit changes. Return the errors.

    The edits are disjoint, so a place that one edit changes is not a place for another.
    """
    errors: list[str] = []
    one = [e for e in edits if not e.replace_all]
    sure, unsure = [e for e in one if len(e.places) == 1], [e for e in one if len(e.places) > 1]
    while sure:
        for edit in sure:
            edit.places[0].trim(text)
        taken, sure = sure, []
        for edit in list(unsure):
            for other in taken:
                span = other.places[0]
                left = [p for p in edit.places if p.end <= span.start or span.end <= p.start]
                if edit.places and not left:
                    errors.append(f"edit #{edit.idx}: {_both_change(other, edit, text, span)}")
                edit.places = left
            if len(edit.places) < 2:
                unsure.remove(edit)
                sure += [edit] if edit.places else []
    for e in unsure:
        starts = [p.start for p in e.places]
        errors.append(f"edit #{e.idx}: " + _many_matches(e.raw_path, text, starts, e.label))
    return errors


def _both_change(first: Located, last: Located, text: bytes, span: Place) -> str:
    start, end = _line(text, span.start), _line(text, max(span.start, span.end - 1))
    lines = f"{start}-{end}" if end > start else f"{start}"
    return (
        f"edit #{first.idx} changes {last.raw_path}:{lines} too. "
        "Join them, or move this edit to a later task"
    )


def _replace_in_new_text(text: bytes, edits: list[Located]) -> None:
    """Let replace_all also change the new text of an edit that has its place."""
    for edit in (e for e in edits if e.replace_all):
        owners = sorted(
            (p.start, p.end, i, p)
            for e in edits
            if e is not edit and (not e.replace_all or e.idx < edit.idx)
            for i, p in enumerate(e.places, start=len(edits) * e.idx)
            if p.start < p.end
        )
        starts = [owner[0] for owner in owners]
        free: list[Place] = []
        changed: set[int] = set()
        for place in edit.places:
            at = bisect_right(starts, place.start) - 1
            same = at >= 0 and (place.start, place.end) == owners[at][:2]  # this is a collision
            if at < 0 or place.end > owners[at][1] or same:
                place.trim(text)
                free.append(place)
            elif at not in changed:
                changed.add(at)
                owner, old = owners[at][3], text[place.start : place.end]
                parts = owner.new.split(place.new) if place.new else [owner.new]
                owner.new = place.new.join(part.replace(old, place.new) for part in parts)
        edit.places = free


def _apply_places(text: bytes, edits: list[Located]) -> bytes:
    """Apply the edits from the tail to the head, so no edit moves the place of another."""
    changes = sorted(
        ((p, edit) for edit in edits for p in edit.places),
        key=lambda c: (c[0].start, c[0].end, c[0].match),
    )
    for (p, a), (q, b) in itertools.pairwise(changes):
        same_point = p.start == p.end == q.start == q.end and q.match[0] < p.match[1]
        if q.start < p.end or same_point:
            first, last = sorted((a, b), key=lambda e: e.idx)
            both = Place(q.start, min(p.end, q.end), b"")
            raise FastEditError(f"edit #{last.idx}: {_both_change(first, last, text, both)}")
    parts: list[bytes] = []
    at = len(text)
    for place, _ in reversed(changes):
        parts += [text[place.end : at], place.new]
        at = place.start
    return b"".join([text[:at], *reversed(parts)])


def run_text_replace_batch(
    edits: list[dict[str, Any]],
    *,
    mode: str = "apply",
    validate: str | bool | None = None,
    autofix: bool = False,
    atomic: bool = True,
    show_diff: bool = False,
    default_path: str | None = None,
    replace_all: bool = False,
) -> dict[str, Any]:
    """Run a batch of literal edits with all-or-nothing atomic preflight by default.

    When atomic=True (default), all edits and syntax checks are validated in
    memory before writing any file, collecting every error in one pass. Pass
    atomic=False for per-file commits.
    """
    if mode not in ("check", "apply") or not isinstance(edits, list):
        raise FastEditError(
            "text_replace: invalid batch mode or edits list. edits is a list of {path, old, new}"
        )

    order: list[Path] = []
    by_file: dict[Path, list[tuple[int, str, bytes, bytes, str, str | bool | None, bool]]] = {}
    for idx, edit in enumerate(edits, start=1):
        raw_path, old, new, label, edit_val, edit_all = _load_edit_bytes(
            edit, default_path, replace_all
        )
        resolved = Path(raw_path).resolve()
        if resolved not in by_file:
            order.append(resolved)
            by_file[resolved] = []
        by_file[resolved].append((idx, raw_path, old, new, label, edit_val, edit_all))

    changed_edits = 0
    records = TaskRecords(check=(mode == "check"))
    applied: dict[Path, AppliedEdits] = {}
    committed_files: list[str] = []
    diffs: list[str] = []
    staged: list[tuple[Path, str, bytes, bytes, str | bool | None, int]] = []
    all_errors: list[str] = []

    for path in order:
        file_edits = by_file[path]
        raw_name = file_edits[0][1]
        original = path.read_bytes()
        applied[path] = AppliedEdits(records.file(path, original))
        buf = original
        file_val: str | bool | None = validate
        file_errors: list[str] = []
        located: list[Located] = []
        done_new: list[bytes] = []
        for idx, rpath, old, new, label, edit_val, edit_all in file_edits:
            if edit_val is not None:
                file_val = edit_val
            key = edit_key(old, new, "all" if edit_all else "one")
            if applied[path].is_done(key) or key in {e.key for e in located}:
                records.mark_done(path, key)
                continue
            try:
                places = _locate(
                    rpath,
                    original,
                    old,
                    new,
                    label,
                    recorded=applied[path].has(key),
                    same_run=applied[path].record.same_run,
                    replace_all=edit_all,
                )
            except _NotFoundError as exc:
                writer = next((e[0] for e in file_edits if e[0] != idx and old in e[3]), None)
                msg = str(exc) if writer is None else (
                    f"{rpath}: edit #{writer} writes {label}, but an edit sees the file before "
                    "this task. Join them, or move this edit to a later task"
                )
                file_errors.append(f"edit #{idx}: {msg}")
                continue
            except FastEditError as exc:
                file_errors.append(f"edit #{idx}: {exc}")
                continue
            if places:
                located.append(Located(idx, rpath, label, edit_all, places, key))
            else:
                records.mark_done(path, key)
                done_new.append(new)
        for edit in [e for e in located if applied[path].has(e.key)]:
            # A move that is done: the old text is there, because the other edit wrote it.
            edit.places = _outside(original, edit.places, done_new)
            if not edit.places:
                located.remove(edit)
                records.mark_done(path, edit.key)
        for edit in located:
            applied[path].add(edit.key)
        file_changed = len(located)
        file_errors += _choose_places(original, located)
        if not file_errors:
            _replace_in_new_text(original, located)
            try:
                buf = _apply_places(original, located)
            except FastEditError as exc:
                file_errors.append(str(exc))
        if file_errors and atomic:
            all_errors.extend(file_errors)
            continue
        if file_errors:
            done_list = ", ".join(committed_files)
            raise FastEditError(
                "\n\n".join(file_errors)
                + (f"\n(already committed: {done_list}; retry only the failed edit)" if done_list else "")
            )

        # Edits that cancel out (a move that is already done) change nothing.
        if file_changed == 0 or buf == original:
            continue
        if atomic:
            staged.append((path, raw_name, original, buf, file_val, file_changed))
            continue
        final_buf = validate_and_write(
            path,
            buf,
            validate=file_val,
            autofix=autofix,
            raw_path=raw_name,
            apply=False,
        )
        if final_buf == original:
            continue
        changed_edits += file_changed
        if mode == "apply":
            keys = sorted(applied[path].new_keys)
            records.commit([FileWrite(path, original, final_buf, keys)])
            committed_files.append(raw_name)
        if show_diff:
            d = format_diff(raw_name, original, final_buf)
            if d:
                diffs.append(d)

    if atomic:
        validated: list[tuple[Path, str, bytes, bytes]] = []
        for path, raw_name, original, buf, file_val, file_changed in staged:
            try:
                final_buf = validate_and_write(
                    path,
                    buf,
                    validate=file_val,
                    autofix=autofix,
                    raw_path=raw_name,
                    apply=False,
                )
            except FastEditError as exc:
                all_errors.append(str(exc))
                continue
            if final_buf == original:
                continue
            changed_edits += file_changed
            validated.append((path, raw_name, original, final_buf))
        if all_errors:
            raise FastEditError(
                "\n\n".join(all_errors)
                + "\n(atomic: 0 files written; fix the failed edits and re-run, "
                "or patch the saved batch and run 'aaah --retry --from-failed')"
            )
        records.commit(
            [
                FileWrite(path, original, final_buf, sorted(applied[path].new_keys))
                for path, _, original, final_buf in validated
            ]
        )
        for _, raw_name, original, final_buf in validated:
            if mode == "apply":
                committed_files.append(raw_name)
            if show_diff:
                d = format_diff(raw_name, original, final_buf)
                if d:
                    diffs.append(d)

    records.save_done()
    return {
        "changed": changed_edits,
        "files": committed_files,
        "diffs": diffs,
    }


def run_aider_edit_batch(blocks: str, **options: Any) -> dict[str, Any]:
    """Apply Aider SEARCH/REPLACE blocks (see aaah.aider)."""
    from aaah.aider import run_aider_edit_batch as run

    return run(blocks, **options)


_ROLE_MODS: dict[str, Any] = {}



def run_role_helper(
    rel_script: str,
    req: dict[str, Any],
    *,
    show_diff: bool = False,
) -> dict[str, Any]:
    """Load and run an aaah role helper script once in-process."""
    import importlib.util

    mod = _ROLE_MODS.get(rel_script)
    if mod is None:
        script_path = Path(__file__).resolve().parent / "roles" / rel_script
        spec = importlib.util.spec_from_file_location(
            f"aaah_role_{script_path.stem}", script_path
        )
        if spec is None or spec.loader is None:
            return {"failed": True, "msg": f"cannot load {script_path}"}
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _ROLE_MODS[rel_script] = mod
    records = TaskRecords(check=bool(req.get("check")))
    before = records.snapshot(req)
    try:
        res = mod.run(req)
    except Exception as exc:  # noqa: BLE001
        if records.changed_later(req):
            return {"changed": False}
        return {"failed": True, "msg": str(exc)}
    finally:
        records.save_changes(req, before)
    records.save_request(req)
    out: dict[str, Any] = {"changed": bool(res.get("changed", False))}
    if show_diff and res.get("diff"):
        out["diff_text"] = str(res["diff"])
    return out


__all__ = [
    "FastEditError",
    "apply_undo",
    "ensure_go_binary",
    "find_js_format_cmd",
    "format_diff",
    "list_undo",
    "run_aider_edit_batch",
    "run_go_binary",
    "run_role_helper",
    "run_text_replace_batch",
    "state_dir",
    "validate_and_write",
]
