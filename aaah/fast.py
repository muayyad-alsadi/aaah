"""Fast, in-process file editing, validation, autofix, diff, and undo engine for aaah."""

from __future__ import annotations

import base64
import difflib
import json
import os
import shlex
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

import yaml

MAX_UNDO_OPS = 20
MAX_DIFF_LINES = 40
UNDO_DIR_NAME = ".aaah/undo"


class FastEditError(RuntimeError):
    """Raised when an edit cannot be loaded, matched, validated, or applied."""


class _LiteralLoader(yaml.SafeLoader):
    """YAML loader that treats !unsafe as a plain passthrough string."""


def _construct_unsafe(loader: yaml.Loader, node: yaml.Node) -> Any:
    if isinstance(node, yaml.ScalarNode):
        return loader.construct_scalar(node)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node)
    if isinstance(node, yaml.MappingNode):
        return loader.construct_mapping(node)
    return None


_LiteralLoader.add_constructor("!unsafe", _construct_unsafe)


def load_yaml_literal(source: str) -> Any:
    """Parse YAML while accepting Ansible's !unsafe tag as plain data."""
    return yaml.load(source, Loader=_LiteralLoader)  # noqa: S506


def _validate_in_process(data: bytes, raw_path: str, suffix: str) -> bool:
    """Run zero-cost in-process validators for Python, JSON, and YAML.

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
            load_yaml_literal(data.decode("utf-8"))
        except (yaml.YAMLError, UnicodeDecodeError) as exc:
            raise FastEditError(f"{raw_path}: invalid YAML: {exc}") from exc
        return True
    return False


def _default_validator(suffix: str) -> str | None:
    """Return an external validator command for extensions not checked in-process."""
    if suffix == ".go" and shutil.which("gofmt"):
        return "gofmt -e %s"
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
        elif shutil.which("gofmt"):
            cmd = ["gofmt", "-w", str(tmp_path)]
    elif suffix == ".py" and shutil.which("ruff"):
        cmd = ["ruff", "check", "--select", "F401,I", "--fix", "--quiet", str(tmp_path)]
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
    target.parent.mkdir(parents=True, exist_ok=True)
    label = raw_path or str(path)
    suffix = target.suffix.lower()

    if not autofix and validate is None and _validate_in_process(data, label, suffix):
        if apply:
            _atomic_replace(target, data)
        return data

    fd, tmp_name = tempfile.mkstemp(dir=target.parent, suffix=target.suffix)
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
                "check YAML indent or use 'aaah edit')"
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
        ratio = difflib.SequenceMatcher(None, old_lines, chunk).ratio()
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
    return (cwd or Path.cwd()) / UNDO_DIR_NAME


def record_undo(snapshots: list[tuple[Path, bytes | None]], *, cwd: Path | None = None) -> None:
    """Save pre-edit snapshots to .aaah/undo/ (bounded to MAX_UNDO_OPS)."""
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


def _load_edit_bytes(edit: dict[str, Any]) -> tuple[str, bytes, bytes, str, str | bool | None]:
    raw_path = edit.get("path")
    if not isinstance(raw_path, str) or not raw_path:
        raise FastEditError("text_replace: each edit requires a non-empty 'path'")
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
    return raw_path, old, new, label, validate


def _apply_one(raw_path: str, text: bytes, old: bytes, new: bytes, label: str) -> tuple[bytes, bool]:
    done = new in text if new else old not in text
    if done:
        return text, False
    count = text.count(old)
    if count != 1:
        hint = ""
        if count == 0:
            try:
                text_str = text.decode("utf-8")
                old_str = old.decode("utf-8")
            except UnicodeDecodeError:
                pass
            else:
                hint = _indent_hint(text_str, old_str) or _closest_window_hint(text_str, old_str)
        raise FastEditError(
            f"{raw_path}: the old text ({label}) is there {count} times; "
            f"it must be there once{hint}"
        )
    return text.replace(old, new), True


def run_text_replace_batch(
    edits: list[dict[str, Any]],
    *,
    mode: str = "apply",
    validate: str | bool | None = None,
    autofix: bool = False,
    atomic: bool = False,
    show_diff: bool = False,
) -> dict[str, Any]:
    """Run a batch of literal edits with per-file atomic commits by default.

    When atomic=False (default), each file is validated and committed as soon
    as its edits succeed so a failure in a later file does not discard earlier
    committed files. Pass atomic=True for all-or-nothing cross-file commits.
    """
    if mode not in ("check", "apply") or not isinstance(edits, list):
        raise FastEditError("text_replace: invalid batch mode or edits list")

    order: list[Path] = []
    by_file: dict[Path, list[tuple[int, str, bytes, bytes, str, str | bool | None]]] = {}
    for idx, edit in enumerate(edits, start=1):
        raw_path, old, new, label, edit_val = _load_edit_bytes(edit)
        resolved = Path(raw_path).resolve()
        if resolved not in by_file:
            order.append(resolved)
            by_file[resolved] = []
        by_file[resolved].append((idx, raw_path, old, new, label, edit_val))

    changed_edits = 0
    committed_files: list[str] = []
    diffs: list[str] = []
    snapshots: list[tuple[Path, bytes | None]] = []
    staged: list[tuple[Path, str, bytes, bytes, str | bool | None]] = []

    for path in order:
        file_edits = by_file[path]
        raw_name = file_edits[0][1]
        original = path.read_bytes()
        buf = original
        file_val: str | bool | None = validate
        file_changed = 0
        try:
            for idx, rpath, old, new, label, edit_val in file_edits:
                if edit_val is not None:
                    file_val = edit_val
                try:
                    buf, did = _apply_one(rpath, buf, old, new, label)
                except FastEditError as exc:
                    raise FastEditError(f"edit #{idx}: {exc}") from exc
                if did:
                    file_changed += 1
        except FastEditError as exc:
            if committed_files and not atomic:
                done_list = ", ".join(committed_files)
                raise FastEditError(
                    f"{exc}\n(already committed: {done_list}; retry only the failed edit)"
                ) from exc
            raise

        if file_changed == 0:
            continue
        changed_edits += file_changed
        if atomic:
            staged.append((path, raw_name, original, buf, file_val))
            continue
        final_buf = validate_and_write(
            path,
            buf,
            validate=file_val,
            autofix=autofix,
            raw_path=raw_name,
            apply=(mode == "apply"),
        )
        if mode == "apply":
            snapshots.append((path, original))
            committed_files.append(raw_name)
        if show_diff:
            d = format_diff(raw_name, original, final_buf)
            if d:
                diffs.append(d)

    if atomic and staged:
        validated: list[tuple[Path, str, bytes, bytes]] = []
        for path, raw_name, original, buf, file_val in staged:
            final_buf = validate_and_write(
                path,
                buf,
                validate=file_val,
                autofix=autofix,
                raw_path=raw_name,
                apply=False,
            )
            validated.append((path, raw_name, original, final_buf))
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
        record_undo(snapshots)
    return {
        "changed": changed_edits,
        "files": committed_files,
        "diffs": diffs,
    }


def parse_delimited_edits(path: str, text: str) -> list[dict[str, Any]]:
    """Parse one or more <<<OLD / === / >>> blocks into text_replace edit dicts."""
    lines = text.splitlines(keepends=True)
    edits: list[dict[str, Any]] = []
    idx = 0
    while idx < len(lines):
        if not lines[idx].strip():
            idx += 1
            continue
        if lines[idx].strip() != "<<<OLD":
            raise FastEditError(f"aaah edit: expected '<<<OLD' on line {idx + 1}")
        idx += 1
        old_buf: list[str] = []
        while idx < len(lines) and lines[idx].strip() != "===":
            old_buf.append(lines[idx])
            idx += 1
        if idx >= len(lines):
            raise FastEditError("aaah edit: missing '===' separator")
        idx += 1
        new_buf: list[str] = []
        while idx < len(lines) and lines[idx].strip() != ">>>":
            new_buf.append(lines[idx])
            idx += 1
        if idx >= len(lines):
            raise FastEditError("aaah edit: missing '>>>' terminator")
        idx += 1
        edits.append({"path": path, "old_text": "".join(old_buf), "new_text": "".join(new_buf)})
    if not edits:
        raise FastEditError("aaah edit: no <<<OLD / === / >>> blocks on stdin")
    return edits


def safe_remove(paths: list[str], *, check: bool = False) -> int:
    """Safely delete files or directories inside cwd, recording undo snapshots for files."""
    cwd = Path.cwd().resolve()
    snapshots: list[tuple[Path, bytes | None]] = []
    changed = 0
    for raw in paths:
        if raw in ("", ".", "..", "/"):
            raise FastEditError(f"aaah rm: refusing unsafe path {raw!r}")
        target = (cwd / raw).resolve() if not Path(raw).is_absolute() else Path(raw).resolve()
        if target == cwd or cwd not in target.parents:
            raise FastEditError(f"aaah rm: refusing path outside working directory: {raw!r}")
        if not target.exists() and not target.is_symlink():
            continue
        changed += 1
        if check:
            continue
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
        else:
            if target.is_file() and not target.is_symlink():
                snapshots.append((target, target.read_bytes()))
            target.unlink()
    if snapshots:
        record_undo(snapshots)
    return changed


_FAST_TASK_ALLOWED_KEYS = frozenset({"name", "text_replace", "copy", "file"})
_UNSAFE_CONTROL_KEYS = frozenset(
    {"when", "register", "loop", "notify", "become", "vars", "changed_when", "failed_when"}
)


def _has_jinja(val: object) -> bool:
    if isinstance(val, str):
        return "{{" in val or "{%" in val
    if isinstance(val, list):
        return any(_has_jinja(item) for item in val)
    if isinstance(val, dict):
        return any(_has_jinja(k) or _has_jinja(v) for k, v in val.items())
    return False


def can_run_fast_yaml(tasks: object) -> bool:
    """Return True when a bare YAML task list can run purely in-process without Ansible."""
    if not isinstance(tasks, list) or not tasks:
        return False
    for item in tasks:
        if not isinstance(item, dict):
            return False
        keys = set(item.keys())
        if keys & _UNSAFE_CONTROL_KEYS or any(str(k).startswith("with_") for k in keys):
            return False
        if not keys.issubset(_FAST_TASK_ALLOWED_KEYS):
            return False
        actions = keys - {"name"}
        if len(actions) != 1:
            return False
        action = next(iter(actions))
        args = item[action]
        if not isinstance(args, dict):
            return False
        if action == "copy":
            if "content" not in args or "dest" not in args or "src" in args:
                return False
            if _has_jinja(args.get("dest")):
                return False
        elif action == "file":
            if args.get("state") not in ("absent", "directory") or "path" not in args:
                return False
            if _has_jinja(args.get("path")):
                return False
        elif action == "text_replace":
            edits = args.get("edits")
            if not isinstance(edits, list):
                return False
            for edit in edits:
                if not isinstance(edit, dict) or _has_jinja(edit.get("path")):
                    return False
    return True


def run_fast_yaml(
    tasks: list[dict[str, Any]], *, check: bool = False, show_diff: bool = False
) -> int:
    """Execute a pure text_replace/copy/file task list in-process (~25 ms)."""
    mode = "check" if check else "apply"
    total_changed = 0
    total_ok = 0
    for idx, task in enumerate(tasks, start=1):
        label = str(task.get("name") or "")
        if "text_replace" in task:
            args = task["text_replace"]
            res = run_text_replace_batch(
                args["edits"],
                mode=mode,
                validate=args.get("validate"),
                autofix=bool(args.get("autofix", False)),
                atomic=bool(args.get("atomic", False)),
                show_diff=show_diff,
            )
            did = 1 if res["changed"] > 0 else 0
            total_changed += did
            total_ok += 1 - did
            title = f"t{idx} {label or 'text_replace'}"
            print(f"{title}: {'changed 1' if did else 'ok 1'}")
            for diff in res["diffs"]:
                print(diff)
        elif "copy" in task:
            args = task["copy"]
            dest = Path(str(args["dest"]))
            force = args.get("force", True)
            if not force and dest.exists():
                total_ok += 1
                print(f"t{idx} {label or f'copy [{dest}]'}: ok 1")
                continue
            raw_content = str(args["content"]).encode("utf-8")
            old_bytes = dest.read_bytes() if dest.exists() else None
            if old_bytes == raw_content:
                total_ok += 1
                print(f"t{idx} {label or f'copy [{dest}]'}: ok 1")
                continue
            final_bytes = validate_and_write(
                dest,
                raw_content,
                validate=args.get("validate"),
                autofix=bool(args.get("autofix", False)),
                raw_path=str(dest),
                apply=not check,
            )
            if not check:
                record_undo([(dest, old_bytes)])
            total_changed += 1
            print(f"t{idx} {label or f'copy [{dest}]'}: changed 1")
            if show_diff:
                d = format_diff(str(dest), old_bytes or b"", final_bytes)
                if d:
                    print(d)
        elif "file" in task:
            args = task["file"]
            path = Path(str(args["path"]))
            state = args["state"]
            did = 0
            if state == "directory":
                if not path.is_dir():
                    if not check:
                        path.mkdir(parents=True, exist_ok=True)
                    did = 1
            elif state == "absent":
                did = 1 if safe_remove([str(path)], check=check) > 0 else 0
            total_changed += did
            total_ok += 1 - did
            print(f"t{idx} {label or f'file [{path}]'}: {'changed 1' if did else 'ok 1'}")
    print("# summary")
    parts = [f"changed {total_changed}"]
    if total_ok:
        parts.append(f"ok {total_ok}")
    print(", ".join(parts))
    return 0
