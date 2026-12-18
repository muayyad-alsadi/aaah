"""In-process text_replace engine: auto-validation, autofix, closest-window diff, and undo ring."""

from __future__ import annotations

import base64
import configparser
import contextlib
import difflib
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import yaml

MAX_UNDO_OPS = 20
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


def ensure_go_binary(src_go: Path, name: str) -> Path:
    """Compile and cache a bundled Go helper binary under XDG_CACHE_HOME."""
    try:
        src_bytes = src_go.read_bytes()
    except OSError as exc:
        raise FastEditError(f"cannot read {src_go}: {exc}") from exc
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
            raise FastEditError(f"failed to build {name}: {detail}")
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
        raise FastEditError(f"{raw_path}: validate command must include %s")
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


def _atomic_replace(target: Path, data: bytes) -> None:
    fd, tmp_name = tempfile.mkstemp(dir=target.parent, suffix=target.suffix)
    tmp_path = Path(tmp_name)
    replaced = False
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        if target.exists():
            shutil.copymode(target, tmp_path)
        tmp_path.replace(target)
        replaced = True
    finally:
        if not replaced and tmp_path.exists():
            tmp_path.unlink()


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
            _atomic_replace(target, data)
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
    add: str | None = None
    drop: str | None = None
    for old_line, actual in zip(old_lines, actual_lines, strict=False):
        if not old_line.strip():
            continue
        old_indent = old_line[: len(old_line) - len(old_line.lstrip(" \t"))]
        new_indent = actual[: len(actual) - len(actual.lstrip(" \t"))]
        if new_indent.startswith(old_indent):
            line_add, line_drop = new_indent[len(old_indent) :], ""
        elif old_indent.startswith(new_indent):
            line_add, line_drop = "", old_indent[len(new_indent) :]
        else:
            return None
        if add is None:
            add, drop = line_add, line_drop
        elif (add, drop) != (line_add, line_drop):
            return None
    if not add and not drop:
        return None
    old_base = min(
        old_line[: len(old_line) - len(old_line.lstrip(" \t"))]
        for old_line in old_lines
        if old_line.strip()
    )
    if drop:
        shifted_lines: list[str] = []
        for line in new_str.splitlines(keepends=True):
            if not line.strip():
                shifted_lines.append(line)
            elif line.startswith(old_base) and line.startswith(drop):
                shifted_lines.append(line[len(drop) :])
            else:
                return None
        shifted = "".join(shifted_lines)
    else:
        prefix = add or ""
        shifted = "".join(
            line if not line.strip() else prefix + line
            for line in new_str.splitlines(keepends=True)
        )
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
    for idx in range(limit):
        chunk = file_lines[idx : idx + win]
        ratio = difflib.SequenceMatcher(None, old_str, "".join(chunk)).ratio()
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
    return f"\nclosest match near line {best_idx + 1} ({best_ratio:.0%}):\n{snippet}"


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


def _undo_dir(cwd: Path | None = None) -> Path:
    return state_dir(cwd) / "undo"


def record_undo(
    snapshots: list[tuple[Path, bytes | None]],
    *,
    cwd: Path | None = None,
    edits: dict[Path, AppliedEdits] | None = None,
) -> None:
    """Save pre-edit snapshots to external undo storage (bounded to MAX_UNDO_OPS)."""
    if not snapshots or os.environ.get("AAAH_NO_UNDO") == "1":
        return
    udir = _undo_dir(cwd)
    udir.mkdir(parents=True, exist_ok=True)
    entries = []
    for path, old_bytes in snapshots:
        entries.append(
            {
                "path": str(path.resolve()),
                "existed": old_bytes is not None,
                "data": base64.b64encode(old_bytes).decode("ascii") if old_bytes is not None else "",
                "edits": sorted(edits[path].new_keys) if edits and path in edits else [],
            }
        )
    stamp = f"{int(time.time() * 1_000_000):016d}-{os.getpid()}.json"
    (udir / stamp).write_text(json.dumps({"files": entries}), encoding="utf-8")
    existing = sorted(udir.glob("*.json"))
    for stale in existing[:-MAX_UNDO_OPS]:
        stale.unlink(missing_ok=True)


def list_undo(*, cwd: Path | None = None) -> list[str]:
    """Return summary lines for saved undo snapshots (newest last)."""
    udir = _undo_dir(cwd)
    if not udir.is_dir():
        return []
    out: list[str] = []
    for snap in sorted(udir.glob("*.json")):
        payload = json.loads(snap.read_text(encoding="utf-8"))
        paths = [item["path"] for item in payload.get("files", [])]
        out.append(f"{snap.stem}: {', '.join(paths)}")
    return out


def apply_undo(*, cwd: Path | None = None) -> list[str]:
    """Restore the most recent undo snapshot and remove it from the ring."""
    udir = _undo_dir(cwd)
    snaps = sorted(udir.glob("*.json")) if udir.is_dir() else []
    if not snaps:
        raise FastEditError("aaah undo: nothing to undo")
    latest = snaps[-1]
    payload = json.loads(latest.read_text(encoding="utf-8"))
    restored: list[str] = []
    for item in payload.get("files", []):
        target = Path(item["path"])
        if item.get("existed"):
            target.parent.mkdir(parents=True, exist_ok=True)
            _atomic_replace(target, base64.b64decode(item["data"]))
        elif target.exists():
            target.unlink()
        restored.append(str(target))
    latest.unlink(missing_ok=True)
    return restored


class AppliedEdits:
    """Records of the exact edits made on one file, kept with its undo entries.

    A record separates an edit that is already done from an edit with a typo
    or stale text. In the check pass, every edit counts as recorded, because
    the apply pass has proved it.
    """

    def __init__(self, path: Path, *, check: bool) -> None:
        self.path = path
        self.check = check
        self.new_keys: set[str] = set()
        self._saved: set[str] | None = None

    @staticmethod
    def _key(old: bytes, new: bytes) -> str:
        pair = [part.replace(b"\r\n", b"\n") for part in (old, new)]
        return hashlib.sha256(b"%d:%b%b" % (len(pair[0]), *pair)).hexdigest()

    def add(self, old: bytes, new: bytes) -> None:
        self.new_keys.add(self._key(old, new))

    def has(self, old: bytes, new: bytes) -> bool:
        if self.check:
            return True
        key = self._key(old, new)
        if self._saved is None:
            self._saved = self._load()
        return key in self.new_keys or key in self._saved

    def _load(self) -> set[str]:
        keys: set[str] = set()
        udir = _undo_dir()
        for snap in udir.glob("*.json") if udir.is_dir() else []:
            try:
                files = json.loads(snap.read_text(encoding="utf-8")).get("files", [])
            except (OSError, json.JSONDecodeError):
                continue
            for item in files:
                if item.get("path") == str(self.path):
                    keys.update(item.get("edits", []))
        return keys


def _edit_is_done(text: bytes, old: bytes, new: bytes, *, recorded: bool) -> bool:
    """Return True when text already has the result of the edit old -> new.

    When new contains old, the text itself is the proof: each old is inside a
    new. Otherwise a missing old can be a typo, so the edit must be recorded.
    """
    if old in new:
        return new in text and old not in text.replace(new, b"\0")
    return old not in text and new in text and recorded


def _indent_shifted_edit_is_done(
    text_str: str, old_str: str, new_str: str, *, recorded: bool
) -> bool:
    """Do the _edit_is_done check with indentation stripped, like the repair."""
    new_lines = new_str.splitlines(keepends=True)
    if _stripped_hit(text_str, new_lines) is None:
        return recorded and not new_lines
    old_core = "".join(ln.lstrip(" \t") for ln in old_str.splitlines(keepends=True))
    return recorded or old_core in "".join(ln.lstrip(" \t") for ln in new_lines)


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
        raise FastEditError(f"{raw_path}: the old text ({label}) is empty")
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


def _apply_one(
    raw_path: str,
    text: bytes,
    old: bytes,
    new: bytes,
    label: str,
    *,
    applied: AppliedEdits,
    replace_all: bool = False,
) -> tuple[bytes, bool]:
    if old == new:
        return text, False
    # Preserve CRLF files when edits carry LF line endings.
    if b"\r\n" in text and b"\r\n" not in old and b"\r\n" not in new:
        lf_text = text.replace(b"\r\n", b"\n")
        out_lf, changed = _apply_one(
            raw_path,
            lf_text,
            old,
            new,
            label,
            applied=applied,
            replace_all=replace_all,
        )
        if not changed:
            return text, False
        return out_lf.replace(b"\n", b"\r\n"), True
    # Match full-line edits at EOF when the target file omits a trailing newline.
    if old.endswith(b"\n") and old not in text and not text.endswith(b"\n"):
        old_eof = old[:-1]
        new_eof = new[:-1] if new.endswith(b"\n") else new
        if new_eof and text.endswith(new_eof):
            recorded = old_eof not in new_eof and applied.has(old, new)
            if _edit_is_done(text, old_eof, new_eof, recorded=recorded):
                return text, False
        if old_eof and text.endswith(old_eof) and text.count(old_eof) == 1:
            return text[: -len(old_eof)] + new_eof, True
    cand_old, cand_new = old, new
    if old not in text:
        pair = _unescape_pair(old, new)
        if pair is not None and pair[0] in text:
            cand_old, cand_new = pair
    recorded = cand_old not in text and applied.has(old, new)
    done = _edit_is_done(text, cand_old, cand_new, recorded=recorded)
    if not done and old not in text:
        pair = _unescape_pair(old, new)
        if pair is not None:
            done = _edit_is_done(text, *pair, recorded=recorded)
    if not done and cand_old not in text:
        with contextlib.suppress(UnicodeDecodeError):
            done = _indent_shifted_edit_is_done(
                text.decode("utf-8"),
                cand_old.decode("utf-8"),
                cand_new.decode("utf-8"),
                recorded=recorded,
            )
    if done:
        return text, False
    count = text.count(cand_old)
    if count == 0 or (count > 1 and not replace_all):
        hint = ""
        if count == 0:
            try:
                text_str = text.decode("utf-8")
                old_str = cand_old.decode("utf-8")
                new_str = cand_new.decode("utf-8")
            except UnicodeDecodeError:
                pass
            else:
                repair = _repair_indent(text_str, old_str, new_str)
                if repair is not None:
                    actual, shifted = repair
                    return text_str.replace(actual, shifted).encode("utf-8"), True
                hint = _indent_hint(text_str, old_str) or _closest_window_hint(
                    text_str, old_str
                )
                if cand_new and cand_new in text:
                    hint += (
                        "\n(the new text is already in the file; "
                        "if this edit is done, remove it from the batch)"
                    )
        elif count > 1:
            hint = " (or set replace_all: true)"
        raise FastEditError(
            f"{raw_path}: the old text ({label}) is there {count} times; "
            f"it must be there once{hint}"
        )
    if cand_old in cand_new and cand_new in text:
        # Do not expand the places that already have the new text.
        parts = text.split(cand_new)
        return cand_new.join(p.replace(cand_old, cand_new) for p in parts), True
    return text.replace(cand_old, cand_new), True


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
        raise FastEditError("text_replace: invalid batch mode or edits list")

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
    applied: dict[Path, AppliedEdits] = {}
    committed_files: list[str] = []
    diffs: list[str] = []
    snapshots: list[tuple[Path, bytes | None]] = []
    staged: list[tuple[Path, str, bytes, bytes, str | bool | None, int]] = []
    all_errors: list[str] = []

    for path in order:
        file_edits = by_file[path]
        applied[path] = AppliedEdits(path, check=(mode == "check"))
        raw_name = file_edits[0][1]
        original = path.read_bytes()
        buf = original
        file_val: str | bool | None = validate
        file_changed = 0
        file_errors: list[str] = []
        try:
            for idx, rpath, old, new, label, edit_val, edit_all in file_edits:
                if edit_val is not None:
                    file_val = edit_val
                try:
                    buf, did = _apply_one(
                        rpath,
                        buf,
                        old,
                        new,
                        label,
                        applied=applied[path],
                        replace_all=edit_all,
                    )
                except FastEditError as exc:
                    msg = f"edit #{idx}: {exc}"
                    if atomic:
                        file_errors.append(msg)
                        continue
                    raise FastEditError(msg) from exc
                if did:
                    file_changed += 1
                    applied[path].add(old, new)
        except FastEditError as exc:
            if committed_files and not atomic:
                done_list = ", ".join(committed_files)
                raise FastEditError(
                    f"{exc}\n(already committed: {done_list}; retry only the failed edit)"
                ) from exc
            raise
        if file_errors:
            all_errors.extend(file_errors)
            continue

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
            apply=(mode == "apply"),
        )
        if final_buf == original:
            continue
        changed_edits += file_changed
        if mode == "apply":
            snapshots.append((path, original))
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
        for path, raw_name, original, final_buf in validated:
            if mode == "apply":
                _atomic_replace(path, final_buf)
                snapshots.append((path, original))
                committed_files.append(raw_name)
            if show_diff:
                d = format_diff(raw_name, original, final_buf)
                if d:
                    diffs.append(d)

    if mode == "apply" and snapshots:
        record_undo(snapshots, edits=applied)
    return {
        "changed": changed_edits,
        "files": committed_files,
        "diffs": diffs,
    }


def _clean_aider_path(line: str) -> str:
    s = line.strip()
    if s.startswith("### "):
        s = s[4:].strip()
    if s.lower().startswith("file:"):
        s = s[5:].strip()
    if len(s) >= 4 and s.startswith("**") and s.endswith("**"):
        s = s[2:-2].strip()
    if len(s) >= 2 and s.startswith("`") and s.endswith("`"):
        s = s[1:-1].strip()
    return s


def parse_aider_blocks(blocks: str) -> list[dict[str, str]]:
    """Parse Aider SEARCH/REPLACE blocks with file paths in the body."""
    if not isinstance(blocks, str) or not blocks.strip():
        raise FastEditError("aider_edit: blocks is empty")

    items: list[dict[str, str]] = []
    state = "outside"
    cur_path: str | None = None
    open_line = 0
    search_lines: list[str] = []
    replace_lines: list[str] = []
    open_markers = ("<<<<<<< SEARCH", "<<<<<<<")
    close_markers = (">>>>>>> REPLACE", ">>>>>>>")

    for lineno, raw_line in enumerate(blocks.splitlines(keepends=True), start=1):
        st = raw_line.rstrip("\r\n").strip()
        if state == "outside":
            if not st or st.startswith("```"):
                continue
            if st in open_markers:
                if not cur_path:
                    raise FastEditError(
                        f"aider_edit: line {lineno}: put the file path on the "
                        "line before <<<<<<< SEARCH"
                    )
                state = "search"
                open_line = lineno
                search_lines = []
                replace_lines = []
                continue
            if st == "=======" or st in close_markers:
                raise FastEditError(
                    f"aider_edit: line {lineno}: unexpected {st!r} outside block "
                    "(use text_replace edits for files containing conflict markers)"
                )
            cand = _clean_aider_path(raw_line)
            if not cand:
                raise FastEditError(
                    f"aider_edit: line {lineno}: invalid file path {raw_line!r}"
                )
            cur_path = cand
            continue

        if state == "search":
            if st == "=======":
                state = "replace"
                continue
            if st in open_markers or st in close_markers:
                raise FastEditError(
                    f"aider_edit: line {lineno}: unbalanced {st!r} inside SEARCH "
                    f"opened at line {open_line} (use text_replace edits for files "
                    "containing conflict markers)"
                )
            search_lines.append(raw_line)
            continue

        if st in close_markers:
            if cur_path is None:
                raise FastEditError(
                    f"aider_edit: line {lineno}: missing file path for block"
                )
            items.append(
                {
                    "path": cur_path,
                    "old": "".join(search_lines),
                    "new": "".join(replace_lines),
                }
            )
            state = "outside"
            continue
        if st in open_markers or st == "=======":
            raise FastEditError(
                f"aider_edit: line {lineno}: unbalanced {st!r} inside REPLACE "
                f"opened at line {open_line} (use text_replace edits for files "
                "containing conflict markers)"
            )
        replace_lines.append(raw_line)

    if state != "outside":
        raise FastEditError(
            f"aider_edit: unclosed SEARCH/REPLACE block opened at line {open_line}"
        )
    if not items:
        raise FastEditError("aider_edit: no SEARCH/REPLACE blocks found")
    return items


def _midline_substring_hint(buf: bytes, old_b: bytes) -> str | None:
    """Return a hint when a 1-line SEARCH only matches mid-line."""
    needle = old_b.rstrip(b"\r\n")
    if not needle or b"\n" in needle:
        return None
    for lineno, line in enumerate(buf.splitlines(), start=1):
        if needle in line and needle != line:
            return (
                f"matched as mid-line substring on L{lineno}; "
                "include the full line or use text_replace"
            )
    return None


def _apply_aider_file_blocks(
    original: bytes | None,
    file_items: list[tuple[int, str, bytes, bytes]],
    *,
    applied: AppliedEdits,
    collect_all: bool = False,
) -> tuple[bytes | None, int, list[str]]:
    buf = original
    file_changed = 0
    errors: list[str] = []
    for idx, rpath, old_b, new_b in file_items:
        if not old_b:
            if buf is not None:
                if buf == new_b:
                    continue
                msg = (
                    f"block #{idx}: {rpath}: file already exists; "
                    "provide SEARCH lines to edit it"
                )
                if collect_all:
                    errors.append(msg)
                    continue
                raise FastEditError(msg)
            buf = new_b
            file_changed += 1
            continue
        if buf is None:
            msg = (
                f"block #{idx}: {rpath}: file does not exist "
                "(use empty SEARCH block or copy to create)"
            )
            if collect_all:
                errors.append(msg)
                continue
            raise FastEditError(msg)
        try:
            buf, did = _apply_one(
                rpath,
                buf,
                old_b,
                new_b,
                f"block #{idx}",
                applied=applied,
            )
        except FastEditError as exc:
            hint = _midline_substring_hint(buf, old_b)
            msg = f"block #{idx}: {rpath}: {hint}\n{exc}" if hint else f"block #{idx}: {exc}"
            if collect_all:
                errors.append(msg)
                continue
            raise FastEditError(msg) from exc
        if did:
            file_changed += 1
            applied.add(old_b, new_b)
    return buf, file_changed, errors


def run_aider_edit_batch(
    blocks: str,
    *,
    mode: str = "apply",
    validate: str | bool | None = None,
    autofix: bool = False,
    atomic: bool = True,
    show_diff: bool = False,
) -> dict[str, Any]:
    """Apply Aider SEARCH/REPLACE blocks with exact matching, validation, and undo."""
    if mode not in ("check", "apply"):
        raise FastEditError("aider_edit: invalid mode")
    items = parse_aider_blocks(blocks)

    order: list[Path] = []
    by_file: dict[Path, list[tuple[int, str, bytes, bytes]]] = {}
    for idx, item in enumerate(items, start=1):
        raw_path = item["path"]
        resolved = Path(raw_path).resolve()
        if resolved not in by_file:
            order.append(resolved)
            by_file[resolved] = []
        by_file[resolved].append(
            (idx, raw_path, item["old"].encode("utf-8"), item["new"].encode("utf-8"))
        )

    changed_blocks = 0
    applied: dict[Path, AppliedEdits] = {}
    committed_files: list[str] = []
    diffs: list[str] = []
    snapshots: list[tuple[Path, bytes | None]] = []
    staged: list[tuple[Path, str, bytes | None, bytes, int]] = []
    all_errors: list[str] = []

    for path in order:
        file_items = by_file[path]
        applied[path] = AppliedEdits(path, check=(mode == "check"))
        raw_name = file_items[0][1]
        existed = path.exists()
        if existed and not path.is_file():
            msg = f"{raw_name}: path is not a regular file"
            if atomic:
                all_errors.append(msg)
                continue
            raise FastEditError(msg)
        original: bytes | None = path.read_bytes() if existed else None
        try:
            buf, file_changed, file_errors = _apply_aider_file_blocks(
                original, file_items, applied=applied[path], collect_all=atomic
            )
        except FastEditError as exc:
            if committed_files and not atomic:
                done_list = ", ".join(committed_files)
                raise FastEditError(
                    f"{exc}\n(already committed: {done_list}; retry only the failed block)"
                ) from exc
            raise
        if file_errors:
            all_errors.extend(file_errors)
            continue

        # Blocks that cancel out (a move that is already done) change nothing.
        if file_changed == 0 or buf is None or buf == original:
            continue
        if atomic:
            staged.append((path, raw_name, original, buf, file_changed))
            continue
        if mode == "apply":
            path.parent.mkdir(parents=True, exist_ok=True)
        final_buf = validate_and_write(
            path,
            buf,
            validate=validate,
            autofix=autofix,
            raw_path=raw_name,
            apply=(mode == "apply"),
        )
        if final_buf == original:
            continue
        changed_blocks += file_changed
        if mode == "apply":
            snapshots.append((path, original))
            committed_files.append(raw_name)
        if show_diff:
            d = format_diff(raw_name, original or b"", final_buf)
            if d:
                diffs.append(d)

    if atomic:
        validated: list[tuple[Path, str, bytes | None, bytes]] = []
        for path, raw_name, original, buf, file_changed in staged:
            try:
                final_buf = validate_and_write(
                    path,
                    buf,
                    validate=validate,
                    autofix=autofix,
                    raw_path=raw_name,
                    apply=False,
                )
            except FastEditError as exc:
                all_errors.append(str(exc))
                continue
            if final_buf == original:
                continue
            changed_blocks += file_changed
            validated.append((path, raw_name, original, final_buf))
        if all_errors:
            raise FastEditError(
                "\n\n".join(all_errors)
                + "\n(atomic: 0 files written; fix the failed blocks and re-run, "
                "or patch the saved batch and run 'aaah --retry --from-failed')"
            )
        for path, raw_name, original, final_buf in validated:
            if mode == "apply":
                path.parent.mkdir(parents=True, exist_ok=True)
                _atomic_replace(path, final_buf)
                snapshots.append((path, original))
                committed_files.append(raw_name)
            if show_diff:
                d = format_diff(raw_name, original or b"", final_buf)
                if d:
                    diffs.append(d)

    if mode == "apply" and snapshots:
        record_undo(snapshots, edits=applied)
    return {
        "changed": changed_blocks,
        "files": committed_files,
        "diffs": diffs,
    }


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
    try:
        res = mod.run(req)
    except Exception as exc:  # noqa: BLE001
        return {"failed": True, "msg": str(exc)}
    out: dict[str, Any] = {"changed": bool(res.get("changed", False))}
    if show_diff and res.get("diff"):
        out["diff_text"] = str(res["diff"])
    return out
