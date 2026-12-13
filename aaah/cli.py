#!/usr/bin/env python3
"""aaah: Ansible as a Harness — idempotent Ansible task runner for AI coding agents.

Usage:

    aaah <<'YML'                                # bare task list on stdin
    - text_replace:
        edits:
          - path: app.py
            old_text: 'return err'
            new_text: 'return f"fail: {err}"'
    YML
    aaah --no-verify <<'YML'                    # skip automatic idempotency --check pass
    aaah --retry [--from N | --from-failed]     # retry last failed stdin batch (.aaah/last.yml)
    aaah --init [python|golang]                 # wire AGENTS.md & docs/agents/ansible.md
    aaah --roles                                # list bundled and project roles
    aaah undo [--list]                          # revert the last text_replace batch
    aaah --check --diff <<'YML'                 # ansible-playbook flags pass through
    aaah site.yml                               # full Ansible playbook file

Flags handled by aaah:
    --no-verify      Skip the automatic --check idempotency pass (or set AAAH_NO_VERIFY=1).
    --verify         Force the --check idempotency pass on (default).
    --retry          Re-run the last failed batch saved in .aaah/last.yml.
    --from N         With --retry, start at 1-based task N (slices bare task list).
    --from-failed    With --retry, start at the task that failed in the last run.
    --init [LANG]    Wire AGENTS.md and docs/agents/ansible.md using aaah itself.
    --cleanup DIR    Remove DIR in a finally block after the run.
    --roles          List available roles with their descriptions and vars.
    --version        Print aaah version and exit.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import types
from pathlib import Path
from typing import Any

from aaah import __version__
from aaah.fast import FastEditError, apply_undo, list_undo

HERE = Path(__file__).resolve().parent
TEMPLATES = HERE / "templates"
LANG_ALIASES = {"py": "python", "python": "python", "go": "golang", "golang": "golang"}
STATE_DIR_NAME = ".aaah"


def _configure_env() -> None:
    """Point Ansible at the packaged config, plugins, and roles."""
    os.environ["ANSIBLE_CONFIG"] = str(HERE / "ansible.cfg")
    if not os.environ.get("ANSIBLE_ROLES_PATH"):
        paths = [
            str(HERE / "roles"),
            str(Path.cwd() / ".agents" / "roles"),
            str(Path.home() / ".ansible" / "roles"),
        ]
        os.environ["ANSIBLE_ROLES_PATH"] = os.pathsep.join(paths)


def bootstrap() -> None:
    """Set the config and ensure Ansible can be imported."""
    _configure_env()
    try:
        import ansible  # noqa: F401
    except ImportError:
        pass
    else:
        return
    exe = shutil.which("ansible-playbook")
    if not exe or os.environ.get("AAAH_REEXEC"):
        sys.exit("aaah: cannot import ansible; install ansible-core")
    with Path(exe).open("rb") as handle:
        first = handle.readline().decode(errors="replace")
    if not first.startswith("#!"):
        sys.exit(f"aaah: cannot find the Python of {exe}")
    cmd = shlex.split(first[2:].strip())
    os.environ["AAAH_REEXEC"] = "1"
    os.execvp(cmd[0], [*cmd, "-m", "aaah.cli", *sys.argv[1:]])  # noqa: S606


def _list_roles() -> int:
    """Print bundled and project roles with their argument specs."""
    _configure_env()
    role_dirs: list[Path] = []
    for base in (HERE / "roles", Path.cwd() / ".agents" / "roles"):
        if base.is_dir():
            role_dirs.extend(sorted(p for p in base.iterdir() if p.is_dir()))
    seen: set[str] = set()
    for role_dir in role_dirs:
        name = role_dir.name
        if name in seen:
            continue
        seen.add(name)
        proc = subprocess.run(
            ["ansible-doc", "-t", "role", "-r", str(role_dir.parent), "--json", name],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            print(f"- `{name}`")
            continue
        data = json.loads(proc.stdout)
        for rname, doc in data.items():
            main_ep = doc["entry_points"]["main"]
            opts = ", ".join(
                f"`{k}`{'' if v.get('required') else '?'}"
                for k, v in main_ep.get("options", {}).items()
            )
            print(f"- `{rname}`: {main_ep['short_description']} Vars: {opts}.")
    return 0


def _run_undo_cmd(argv: list[str]) -> int:
    """Restore or list recent undo snapshots: aaah undo [--list]."""
    if argv == ["--list"]:
        items = list_undo()
        if not items:
            print("undo: empty")
            return 0
        for line in items:
            print(line)
        return 0
    if argv:
        sys.exit("aaah undo: usage: aaah undo [--list]")
    try:
        restored = apply_undo()
    except FastEditError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(f"undo: restored {', '.join(restored)}")
    return 0


def _detect_lang(explicit: str | None) -> str:
    """Resolve explicit language name or auto-detect from cwd."""
    if explicit is not None:
        key = explicit.strip().lower()
        if key not in LANG_ALIASES:
            valid = ", ".join(sorted(set(LANG_ALIASES.values())))
            sys.exit(f"aaah: unknown --init language {explicit!r}; choose one of: {valid}")
        return LANG_ALIASES[key]
    if (Path.cwd() / "go.mod").is_file():
        return "golang"
    return "python"


def _build_init_tasks(lang: str) -> str:
    """Build an Ansible playbook that wires AGENTS.md and docs/agents/ansible.md."""
    tpl_dir = TEMPLATES / lang
    ansible_doc = tpl_dir / "ansible.md"
    agents_sec = tpl_dir / "agents-section.md"
    if not ansible_doc.is_file() or not agents_sec.is_file():
        sys.exit(f"aaah: missing templates for {lang} under {tpl_dir}")
    cwd = Path.cwd()
    agents_dir = cwd / "docs" / "agents"
    dest_ansible = agents_dir / "ansible.md"
    dest_agents = cwd / "AGENTS.md"
    section_lines = agents_sec.read_text(encoding="utf-8").rstrip("\n").splitlines()
    indented = "\n".join(f"          {line}" if line else "" for line in section_lines)
    return (
        "- hosts: localhost\n"
        "  gather_facts: false\n"
        "  tasks:\n"
        "    - file:\n"
        f"        path: {json.dumps(str(agents_dir))}\n"
        "        state: directory\n"
        "    - copy:\n"
        f"        src: {json.dumps(str(ansible_doc))}\n"
        f"        dest: {json.dumps(str(dest_ansible))}\n"
        "    - copy:\n"
        f"        dest: {json.dumps(str(dest_agents))}\n"
        "        force: false\n"
        '        content: "# AGENTS.md\\n"\n'
        "    - blockinfile:\n"
        f"        path: {json.dumps(str(dest_agents))}\n"
        '        marker: "{mark}"\n'
        '        marker_begin: "## Agent Tooling (aaah)"\n'
        '        marker_end: "<!-- /aaah -->"\n'
        "        insertafter: EOF\n"
        "        block: !unsafe |2\n"
        f"\n{indented}\n"
    )


STDIN = "/dev/stdin"
VIRTUAL = str(Path.cwd() / "<stdin>")
PLAY_KEYS = {"hosts", "import_playbook", "ansible.builtin.import_playbook"}
_STATE = {"source": ""}

_VERIFY_SKIP_ASSERT = frozenset({"assert", "ansible.builtin.assert"})
_VERIFY_SKIP_CMD = frozenset(
    {"command", "ansible.builtin.command", "shell", "ansible.builtin.shell"}
)
_COPY_KEYS = ("copy", "ansible.builtin.copy")


def _guard_task_for_verify(task: dict[object, object]) -> None:
    """Disable assert and read-only command/shell tasks during --verify pass 2."""
    for key in ("block", "rescue", "always"):
        nested = task.get(key)
        if isinstance(nested, list):
            _guard_task_list_for_verify(nested)
    is_assert = any(key in task for key in _VERIFY_SKIP_ASSERT)
    is_readonly_cmd = (
        any(key in task for key in _VERIFY_SKIP_CMD)
        and task.get("changed_when") is False
        and not task.get("register")
    )
    if is_assert or is_readonly_cmd:
        task["when"] = False


def _guard_task_list_for_verify(tasks: list[object]) -> None:
    for item in tasks:
        if isinstance(item, dict):
            _guard_task_for_verify(item)


def _skip_verify_tasks(ds: object) -> object:
    """In the --verify second pass, skip assert and read-only command/shell tasks."""
    if not isinstance(ds, list):
        return ds
    for item in ds:
        if not isinstance(item, dict):
            continue
        for key in ("tasks", "pre_tasks", "post_tasks", "handlers"):
            nested = item.get(key)
            if isinstance(nested, list):
                _guard_task_list_for_verify(nested)
        _guard_task_for_verify(item)
    return ds


def _auto_copy_validator(dest: str) -> str | None:
    """Return a default validate command for copy tasks by destination suffix."""
    if "{{" in dest or "{%" in dest:
        return None
    suffix = Path(dest).suffix.lower()
    if suffix == ".py":
        return "python3 -m py_compile %s"
    if suffix == ".go" and shutil.which("gofmt"):
        return "gofmt -e %s"
    if suffix == ".json":
        return "python3 -m json.tool %s"
    return None


def _prepare_tasks(ds: object, *, start_from: int = 0) -> object:
    """Apply auto-unsafe on text_replace, auto-validate on copy, and optional --from slicing."""
    try:
        from ansible.utils.unsafe_proxy import wrap_var  # type: ignore[import-untyped]
    except ImportError:
        wrap_var = None

    def walk(node: object) -> None:
        if isinstance(node, list):
            for item in node:
                walk(item)
            return
        if not isinstance(node, dict):
            return
        tr = node.get("text_replace")
        if wrap_var is not None and isinstance(tr, dict) and isinstance(tr.get("edits"), list):
            for edit in tr["edits"]:
                if isinstance(edit, dict):
                    for field in ("old_text", "new_text"):
                        if isinstance(edit.get(field), str):
                            edit[field] = wrap_var(edit[field])
        for ckey in _COPY_KEYS:
            cp = node.get(ckey)
            if isinstance(cp, dict) and "dest" in cp and "content" in cp:
                val = cp.get("validate")
                if val is False or (isinstance(val, str) and val.lower() in ("false", "none")):
                    cp.pop("validate", None)
                elif val is None and isinstance(cp.get("dest"), str):
                    auto = _auto_copy_validator(cp["dest"])
                    if auto:
                        cp["validate"] = auto
        for key in ("tasks", "pre_tasks", "post_tasks", "handlers", "block", "rescue", "always"):
            if key in node:
                walk(node[key])

    if start_from > 1 and isinstance(ds, list) and len(ds) == 1 and isinstance(ds[0], dict):
        tasks = ds[0].get("tasks")
        if isinstance(tasks, list):
            ds[0]["tasks"] = tasks[start_from - 1 :]

    walk(ds)
    return ds


def as_playbook(data: object) -> object:
    """Wrap a bare task list in a localhost play; keep a playbook as is."""
    if (
        isinstance(data, list)
        and data
        and not any(isinstance(x, dict) and PLAY_KEYS & x.keys() for x in data)
    ):
        return [{"hosts": "localhost", "gather_facts": False, "tasks": data}]
    return data


class _Path(pathlib.Path):
    """Error messages read source lines from the file; serve stdin text."""

    def open(self, *args: Any, **kwargs: Any) -> Any:
        if str(self) == VIRTUAL:
            return io.StringIO(_STATE["source"])
        return super().open(*args, **kwargs)


def _split_aaah_flags(
    argv: list[str],
) -> tuple[dict[str, Any], list[str]]:
    """Extract aaah-only flags from argv and return (opts, ansible_args)."""
    opts: dict[str, Any] = {
        "init_mode": False,
        "init_lang": None,
        "verify": os.environ.get("AAAH_NO_VERIFY") != "1",
        "retry": False,
        "from_task": 0,
        "from_failed": False,
        "cleanups": [],
    }
    rest: list[str] = []
    idx = 0
    while idx < len(argv):
        arg = argv[idx]
        if arg == "--init":
            opts["init_mode"] = True
            if idx + 1 < len(argv) and not argv[idx + 1].startswith("-"):
                opts["init_lang"] = argv[idx + 1]
                idx += 2
            else:
                idx += 1
        elif arg.startswith("--init="):
            opts["init_mode"] = True
            opts["init_lang"] = arg.split("=", 1)[1]
            idx += 1
        elif arg == "--verify":
            opts["verify"] = True
            idx += 1
        elif arg == "--no-verify":
            opts["verify"] = False
            idx += 1
        elif arg == "--retry":
            opts["retry"] = True
            idx += 1
        elif arg == "--from-failed":
            opts["from_failed"] = True
            idx += 1
        elif arg == "--from" and idx + 1 < len(argv):
            opts["from_task"] = _parse_positive_int(argv[idx + 1], "--from")
            idx += 2
        elif arg.startswith("--from="):
            opts["from_task"] = _parse_positive_int(arg.split("=", 1)[1], "--from")
            idx += 1
        elif arg == "--cleanup" and idx + 1 < len(argv):
            opts["cleanups"].append(argv[idx + 1])
            idx += 2
        elif arg.startswith("--cleanup="):
            opts["cleanups"].append(arg.split("=", 1)[1])
            idx += 1
        else:
            rest.append(arg)
            idx += 1
    return opts, rest


def _parse_positive_int(raw: str, flag: str) -> int:
    try:
        val = int(raw)
    except ValueError:
        sys.exit(f"aaah: {flag} requires a positive integer, got {raw!r}")
    if val < 1:
        sys.exit(f"aaah: {flag} must be >= 1, got {val}")
    return val


def _state_paths() -> tuple[Path, Path]:
    base = Path.cwd() / STATE_DIR_NAME
    return base / "last.yml", base / "last.meta.json"


def _save_failed_run(source: str, meta_tmp: Path, *, verify: bool, extra_args: list[str]) -> None:
    last_yml, last_meta = _state_paths()
    last_yml.parent.mkdir(parents=True, exist_ok=True)
    last_yml.write_text(source, encoding="utf-8")
    meta: dict[str, Any] = {"verify": verify, "args": extra_args}
    if meta_tmp.is_file():
        with contextlib.suppress(json.JSONDecodeError):
            meta.update(json.loads(meta_tmp.read_text(encoding="utf-8")))
    last_meta.write_text(json.dumps(meta), encoding="utf-8")
    ft = int(meta.get("failed_task") or 0)
    if ft > 0:
        print(
            f"> saved .aaah/last.yml (failed at t{ft}); fix it and run "
            f"'aaah --retry' (or 'aaah --retry --from-failed')",
            file=sys.stderr,
        )
    else:
        print(
            "> saved .aaah/last.yml; fix it and run 'aaah --retry'",
            file=sys.stderr,
        )


def _clear_failed_run() -> None:
    last_yml, last_meta = _state_paths()
    last_yml.unlink(missing_ok=True)
    last_meta.unlink(missing_ok=True)


def _dispatch_early(argv: list[str]) -> int | None:
    """Handle flags that do not need Ansible PlaybookCLI."""
    if not argv:
        return None
    if argv == ["--version"]:
        print(f"aaah {__version__}")
        return 0
    if argv == ["--roles"]:
        return _list_roles()
    if argv[0] == "undo":
        return _run_undo_cmd(argv[1:])
    return None


def main(argv: list[str]) -> None:
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    early_rc = _dispatch_early(argv)
    if early_rc is not None:
        if early_rc != 0:
            raise SystemExit(early_rc)
        return

    bootstrap()
    from aaah.ap_hack import (
        DataLoader,
        Playbook,
        PlaybookCLI,
        _error_utils,
    )

    def patch(source: str, *, trigger: str = STDIN, start_from: int = 0) -> None:
        _STATE["source"] = source
        data = source.encode()
        orig_load: Any = Playbook.load

        def load(file_name: str, variable_manager: Any = None, loader: Any = None) -> Any:
            if file_name == trigger or (
                trigger != STDIN and str(Path(file_name).resolve()) == trigger
            ):
                file_name = VIRTUAL
            return orig_load(file_name, variable_manager, loader)

        orig_get: Any = DataLoader._get_file_contents

        def get(self: Any, file_name: str) -> tuple[bytes, bool]:
            if file_name == VIRTUAL:
                return data, True
            return orig_get(self, file_name)

        orig_from_file: Any = DataLoader.load_from_file

        def from_file(self: Any, file_name: str, *args: Any, **kwargs: Any) -> Any:
            ds = orig_from_file(self, file_name, *args, **kwargs)
            if self.path_dwim(file_name) == VIRTUAL:
                ds = as_playbook(ds)
                ds = _prepare_tasks(ds, start_from=start_from)
            else:
                ds = _prepare_tasks(ds)
            if os.environ.get("AP_FAIL_ON_CHANGE") == "1":
                ds = _skip_verify_tasks(ds)
            return ds

        pb_cls: Any = Playbook
        dl_cls: Any = DataLoader
        err_mod: Any = _error_utils
        pb_cls.load = staticmethod(load)
        dl_cls._get_file_contents = get
        dl_cls.load_from_file = from_file
        err_mod.pathlib = types.SimpleNamespace(Path=_Path)

    def _patch_file_loader(*, start_from: int = 0) -> None:
        orig_from_file: Any = DataLoader.load_from_file

        def from_file(self: Any, file_name: str, *args: Any, **kwargs: Any) -> Any:
            ds = orig_from_file(self, file_name, *args, **kwargs)
            ds = _prepare_tasks(ds, start_from=start_from)
            if os.environ.get("AP_FAIL_ON_CHANGE") == "1":
                ds = _skip_verify_tasks(ds)
            return ds

        dl_cls: Any = DataLoader
        dl_cls.load_from_file = from_file

    def _run_cli(args: list[str], *, fork: bool = False) -> int:
        if fork:
            sys.stdout.flush()
            sys.stderr.flush()
            pid = os.fork()
            if pid == 0:
                rc = _run_cli(args, fork=False)
                sys.stdout.flush()
                sys.stderr.flush()
                os._exit(rc)
            _, status = os.waitpid(pid, 0)
            return os.waitstatus_to_exitcode(status)
        try:
            PlaybookCLI.cli_executor(["aaah", "-i", "localhost,", "-c", "local", *args])
        except SystemExit as exc:
            return exc.code if isinstance(exc.code, int) else 1
        return 0

    def _has_playbook_arg(args: list[str]) -> bool:
        cli = PlaybookCLI(["aaah", *args])
        cli.init_parser()
        for action in cli.parser._actions:
            if action.dest == "args":
                action.nargs = "*"
        try:
            opts, _ = cli.parser.parse_known_args(args)
        except SystemExit:
            return False
        return bool(getattr(opts, "args", None))

    opts, args = _split_aaah_flags(list(argv))
    init_tmp: Path | None = None
    meta_tmp: Path | None = None
    stdin_source: str | None = None
    orig_args = list(args)
    try:
        if any(a in ("-h", "--help") for a in args):
            rc = _run_cli(args, fork=False)
            if rc != 0:
                raise SystemExit(rc)
            return

        start_from = int(opts["from_task"])
        verify = bool(opts["verify"])
        use_stdin = False

        if opts["retry"]:
            last_yml, last_meta = _state_paths()
            if not last_yml.is_file():
                sys.exit("aaah --retry: no saved failed batch (.aaah/last.yml)")
            saved_meta: dict[str, Any] = {}
            if last_meta.is_file():
                saved_meta = json.loads(last_meta.read_text(encoding="utf-8"))
            if opts["from_failed"] and start_from == 0:
                start_from = int(saved_meta.get("failed_task") or 0)
            if not args and isinstance(saved_meta.get("args"), list):
                args = [str(a) for a in saved_meta["args"]]
            if "--verify" not in argv and "--no-verify" not in argv:
                verify = bool(saved_meta.get("verify", verify))
            stdin_source = last_yml.read_text(encoding="utf-8")
            trigger = str(last_yml.resolve())
            patch(stdin_source, trigger=trigger, start_from=start_from)
            args.append(trigger)
            use_stdin = True
        elif opts["init_mode"]:
            lang = _detect_lang(opts["init_lang"])
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", suffix=".yml", delete=False
            ) as tmp_f:
                tmp_f.write(_build_init_tasks(lang))
                init_tmp = Path(tmp_f.name)
            _patch_file_loader()
            args.append(str(init_tmp))
        elif not _has_playbook_arg(args):
            use_stdin = True
            if sys.stdin.isatty():
                sys.exit("aaah: give tasks on stdin, or a playbook file")
            stdin_source = sys.stdin.read()
            if not stdin_source.strip():
                sys.exit("aaah: no tasks on stdin")
            patch(stdin_source, start_from=start_from)
            args.append(STDIN)
        else:
            _patch_file_loader(start_from=start_from)

        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as mf:
            meta_tmp = Path(mf.name)
        meta_tmp.unlink(missing_ok=True)
        os.environ["AAAH_META_FILE"] = str(meta_tmp)

        do_verify = verify and "--check" not in args and "-C" not in args
        rc = _run_cli(args, fork=do_verify)
        if rc != 0:
            if use_stdin and stdin_source is not None:
                _save_failed_run(stdin_source, meta_tmp, verify=verify, extra_args=orig_args)
            raise SystemExit(rc)
        if do_verify:
            os.environ["AP_FAIL_ON_CHANGE"] = "1"
            try:
                rc2 = _run_cli(["--check", *args], fork=True)
            finally:
                os.environ.pop("AP_FAIL_ON_CHANGE", None)
            if rc2 != 0:
                if use_stdin and stdin_source is not None:
                    _save_failed_run(stdin_source, meta_tmp, verify=verify, extra_args=orig_args)
                raise SystemExit(rc2)
        if opts["retry"]:
            _clear_failed_run()
    finally:
        os.environ.pop("AAAH_META_FILE", None)
        if meta_tmp is not None:
            meta_tmp.unlink(missing_ok=True)
        if init_tmp is not None:
            init_tmp.unlink(missing_ok=True)
        for path in opts["cleanups"]:
            shutil.rmtree(path, ignore_errors=True)


def entry() -> None:
    """Console script entry point with fast_exit when Ansible is loaded."""
    argv = sys.argv[1:]
    early_rc = _dispatch_early(argv)
    if early_rc is not None:
        if early_rc != 0:
            raise SystemExit(early_rc)
        return
    bootstrap()
    from aaah.ap_hack import fast_exit

    fast_exit(main, argv)


if __name__ == "__main__":
    entry()
