"""In-process Ansible normal action plugin for fast local file/edit modules."""

from __future__ import annotations

import contextlib
import importlib
import io
import json
from typing import Any

import ansible.module_utils.basic as amb
from ansible.module_utils.common import json as _ansible_json

from aaah.action_plugins._builtin import LOCAL_CONNECTIONS, load_builtin_action

BuiltinNormalAction = load_builtin_action("normal").ActionModule
# ansible-core 2.18 and older print the result instead.
_RECORDS = hasattr(amb.AnsibleModule, "_record_module_result")

_INPROC_MODULES = frozenset(
    {"file", "lineinfile", "blockinfile", "replace", "stat", "slurp", "tempfile"}
)
_MOD_CACHE: dict[str, Any] = {}


def _get_module(name: str) -> Any:
    mod = _MOD_CACHE.get(name)
    if mod is None:
        mod = importlib.import_module(f"ansible.modules.{name}")
        _MOD_CACHE[name] = mod
    return mod


def _run_module(mod: Any, raw: bytes) -> dict[str, Any] | None:
    """Run mod in this process. Return its result, or None if it gave none."""
    results: list[Any] = []

    def record(self: Any, payload: dict[str, Any]) -> None:  # noqa: ARG001
        encoder = _ansible_json.get_module_encoder(
            "legacy", _ansible_json.Direction.MODULE_TO_CONTROLLER
        )
        results.append(json.loads(json.dumps(payload, cls=encoder)))

    new: list[tuple[Any, str, Any]] = [(amb, "_ANSIBLE_ARGS", raw)]
    if _RECORDS:
        new += [
            (amb, "_ANSIBLE_PROFILE", "legacy"),
            (amb.AnsibleModule, "_record_module_result", record),
        ]
    old = [(owner, name, getattr(owner, name)) for owner, name, _ in new]
    printed = io.StringIO()
    try:
        for target in new:
            setattr(*target)
        with contextlib.suppress(SystemExit, Exception), contextlib.redirect_stdout(printed):
            mod.main()
    finally:
        for target in old:
            setattr(*target)
    if not _RECORDS:
        with contextlib.suppress(ValueError):
            results.append(json.loads(printed.getvalue()))
    return results[-1] if results and isinstance(results[-1], dict) else None


class ActionModule(BuiltinNormalAction):
    TRANSFERS_FILES = False

    def run(self, tmp: Any = None, task_vars: Any = None) -> dict[str, Any]:
        short_action = (self._task.action or "").rsplit(".", 1)[-1]
        if (
            self._play_context.connection not in LOCAL_CONNECTIONS
            or self._task.async_val
            or short_action not in _INPROC_MODULES
        ):
            return super().run(tmp, task_vars)

        try:
            mod = _get_module(short_action)
            params = dict(self._task.args or {})
            params["_ansible_check_mode"] = bool(self._play_context.check_mode)
            params["_ansible_diff"] = bool(self._play_context.diff)
            params["_ansible_no_log"] = False
            params["_ansible_debug"] = False
            params["_ansible_verbosity"] = 0
            params["_ansible_tmpdir"] = None
            params["_ansible_keep_remote_files"] = False
            params["_ansible_module_name"] = short_action
            raw = json.dumps({"ANSIBLE_MODULE_ARGS": params}).encode("utf-8")
        except Exception:
            return super().run(tmp, task_vars)

        result = _run_module(mod, raw)
        return super().run(tmp, task_vars) if result is None else result
