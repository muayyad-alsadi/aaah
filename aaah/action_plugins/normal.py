"""In-process Ansible normal action plugin for fast local file/edit modules."""

from __future__ import annotations

import contextlib
import importlib
import io
import json
from typing import Any

import ansible.module_utils.basic as amb
from ansible.module_utils.common import json as _ansible_json

from aaah.action_plugins._builtin import load_builtin_action

BuiltinNormalAction = load_builtin_action("normal").ActionModule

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


class ActionModule(BuiltinNormalAction):
    TRANSFERS_FILES = False

    def run(self, tmp: Any = None, task_vars: Any = None) -> dict[str, Any]:
        short_action = (self._task.action or "").rsplit(".", 1)[-1]
        if (
            self._play_context.connection != "local"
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

        captured: list[dict[str, Any]] = []
        orig_args = amb._ANSIBLE_ARGS
        orig_profile = getattr(amb, "_ANSIBLE_PROFILE", None)
        has_profile = hasattr(amb, "_ANSIBLE_PROFILE")
        orig_record = amb.AnsibleModule._record_module_result

        def _capture(self: Any, payload: dict[str, Any]) -> None:  # noqa: ARG001
            if has_profile:
                encoder = _ansible_json.get_module_encoder(
                    "legacy", _ansible_json.Direction.MODULE_TO_CONTROLLER
                )
                encoded = json.dumps(payload, cls=encoder)
            else:
                encoded = json.dumps(payload, default=str)
            decoded = json.loads(encoded)
            if isinstance(decoded, dict):
                captured.append(decoded)

        amb._ANSIBLE_ARGS = raw
        if has_profile:
            amb._ANSIBLE_PROFILE = "legacy"
        amb.AnsibleModule._record_module_result = _capture
        try:
            with (
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.suppress(SystemExit),
            ):
                mod.main()
        except Exception:
            if not captured:
                return super().run(tmp, task_vars)
        finally:
            amb._ANSIBLE_ARGS = orig_args
            if has_profile:
                amb._ANSIBLE_PROFILE = orig_profile
            amb.AnsibleModule._record_module_result = orig_record

        if not captured:
            return super().run(tmp, task_vars)
        return captured[-1]
