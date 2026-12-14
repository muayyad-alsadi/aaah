"""In-process Ansible action plugin for go_move via cached go-decl AST binary."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ansible.plugins.action import ActionBase

from aaah.fast import run_go_binary

_GO_DECL = Path(__file__).resolve().parents[1] / "roles" / "go_move" / "files" / "go-decl.go"


class ActionModule(ActionBase):
    TRANSFERS_FILES = False

    def run(self, tmp: Any = None, task_vars: Any = None) -> dict[str, Any]:
        super().run(tmp, task_vars)
        args = self._task.args or {}
        go_src = args.get("go_src")
        go_dest = args.get("go_dest")
        go_func = args.get("go_func")
        if not go_src or not go_dest or not go_func:
            return {"failed": True, "msg": "go_move requires go_src, go_dest, and go_func"}

        mode = "--check" if self._play_context.check_mode else "--apply"
        try:
            proc = run_go_binary(
                _GO_DECL,
                "go-decl",
                ["--move", mode, str(go_func), str(go_src), str(go_dest)],
            )
        except Exception as exc:
            return {"failed": True, "msg": str(exc)}
        if proc.returncode != 0:
            msg = (proc.stderr or proc.stdout).strip() or "go_move failed"
            return {"failed": True, "msg": msg}
        return {
            "changed": proc.stdout.strip() == "changed",
            "go_src": str(go_src),
            "go_dest": str(go_dest),
        }
