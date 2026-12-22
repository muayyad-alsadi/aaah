"""Fast in-process Ansible action plugin for local copy tasks."""

from __future__ import annotations

import json
import os
import re
import stat
from pathlib import Path
from typing import Any

from ansible.module_utils.parsing.convert_bool import boolean

from aaah.action_plugins._builtin import LOCAL_CONNECTIONS, load_builtin_action
from aaah.fast import FastEditError, format_diff, validate_and_write
from aaah.records import FileWrite, TaskRecords

BuiltinCopyAction = load_builtin_action("copy").ActionModule

_FAST_KEYS = frozenset({"dest", "content", "src", "force", "mode", "validate"})
_MODE_RE = re.compile(r"^0?[0-7]{3,4}$")


def _parse_mode(raw: Any) -> tuple[bool, int | None]:
    if raw is None:
        return True, None
    if isinstance(raw, bool):
        return False, None
    if isinstance(raw, int):
        return (0 <= raw <= 0o7777), raw
    if isinstance(raw, str):
        text = raw.strip()
        if _MODE_RE.fullmatch(text):
            return True, int(text, 8)
    return False, None


class ActionModule(BuiltinCopyAction):
    TRANSFERS_FILES = False

    def _read_payload(self, args: dict[str, Any]) -> tuple[bytes | None, dict[str, Any] | None]:
        src = args.get("src")
        content = args.get("content")
        if src is not None:
            try:
                found = self._find_needle("files", str(src))
            except Exception:
                return None, None
            src_path = Path(found)
            if src_path.is_dir() or not src_path.is_file():
                return None, None
            return src_path.read_bytes(), None
        if isinstance(content, dict | list):
            return json.dumps(content).encode("utf-8"), None
        return str(content).encode("utf-8"), None

    def run(self, tmp: Any = None, task_vars: Any = None) -> dict[str, Any]:
        if task_vars is None:
            task_vars = {}
        args = self._task.args or {}
        if (
            self._play_context.connection not in LOCAL_CONNECTIONS
            or self._task.async_val
            or "dest" not in args
            or not set(args).issubset(_FAST_KEYS)
            or (args.get("src") is None) == (args.get("content") is None)
        ):
            return super().run(tmp, task_vars)

        mode_ok, mode_int = _parse_mode(args.get("mode"))
        dest = args.get("dest")
        if not mode_ok or not isinstance(dest, str) or not dest:
            return super().run(tmp, task_vars)
        if args.get("content") is not None and dest.endswith("/"):
            return {
                "failed": True,
                "msg": "cannot use content with a dir as dest. Pass a file path in 'dest'",
            }

        dest_path = Path(dest)
        if dest_path.is_symlink() or dest_path.is_dir():
            return super().run(tmp, task_vars)

        data, _ = self._read_payload(args)
        if data is None:
            return super().run(tmp, task_vars)

        force = boolean(args.get("force", True), strict=False)
        existed = dest_path.exists()
        if not force and existed:
            if mode_int is not None:
                return super().run(tmp, task_vars)
            return {"changed": False, "dest": str(dest_path)}

        old_bytes = dest_path.read_bytes() if existed else None
        content_changed = old_bytes != data
        mode_changed = mode_int is not None and (
            not existed or stat.S_IMODE(dest_path.stat().st_mode) != mode_int
        )
        if not content_changed and not mode_changed:
            return {"changed": False, "dest": str(dest_path)}

        check_mode = bool(self._play_context.check_mode)
        show_diff = bool(self._play_context.diff) or os.environ.get("AAAH_DIFF") == "1"
        final_data = data
        if content_changed:
            try:
                final_data = validate_and_write(
                    dest_path,
                    data,
                    validate=args.get("validate"),
                    raw_path=dest,
                    apply=False,
                )
            except FastEditError as exc:
                return {"failed": True, "msg": str(exc)}

        if not check_mode:
            if content_changed:
                write = FileWrite(dest_path.resolve(), old_bytes, final_data)
                TaskRecords(check=False).commit([write])
            if mode_changed and mode_int is not None:
                dest_path.chmod(mode_int)

        out: dict[str, Any] = {"changed": True, "dest": str(dest_path)}
        if show_diff and content_changed:
            diff_text = format_diff(dest, old_bytes or b"", final_data)
            if diff_text:
                out["diff_text"] = diff_text
        return out
