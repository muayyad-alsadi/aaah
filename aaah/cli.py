#!/usr/bin/env python3
"""aaah: Ansible as a Harness — atomic edits, validation, and AST refactoring.

Usage:

    aaah edit app.py <<'PATCH'                  # fast (~25 ms), zero YAML indent tax
    <<<OLD
    return err
    ===
    return f"fail: {err}"
    >>>
    PATCH
    aaah write notes.py <<'EOF'                 # atomic write + auto-validation
    PORT = 8080
    EOF
    aaah rm tmp/old.txt                         # safe delete inside cwd (+ undo)
    aaah undo [--list]                          # revert the last edit/write/rm
    aaah --init [python|golang]                 # wire AGENTS.md & docs/agents/ansible.md
    aaah --roles                                # list bundled and project roles
    aaah <<'YML'                                # bare task list (fast path or Ansible)
    aaah --verify <<'YML'                       # apply + idempotency --check pass
    aaah site.yml                               # full Ansible playbook file
"""

from __future__ import annotations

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
from aaah.fast import (
    FastEditError,
    apply_undo,
    can_run_fast_yaml,
    format_diff,
    list_undo,
    load_yaml_literal,
    parse_delimited_edits,
    record_undo,
    run_fast_yaml,
    run_text_replace_batch,
    safe_remove,
    validate_and_write,
)

HERE = Path(__file__).resolve().parent
TEMPLATES = HERE / "templates"
LANG_ALIASES = {"py": "python", "python": "python", "go": "golang", "golang": "golang"}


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


def _run_edit_cmd(argv: list[str]) -> int:
    """Fast single-file edit subcommand: aaah edit <path> [flags] <<'PATCH'."""
    path: str | None = None
    autofix = False
    validate: str | bool | None = None
    show_diff = os.environ.get("AAAH_DIFF") == "1"
    check = False
    idx = 0
    while idx < len(argv):
        arg = argv[idx]
        if arg in ("--fix-imports", "--autofix"):
            autofix = True
        elif arg == "--no-validate":
            validate = False
        elif arg == "--validate" and idx + 1 < len(argv):
            validate = argv[idx + 1]
            idx += 1
        elif arg.startswith("--validate="):
            validate = arg.split("=", 1)[1]
        elif arg in ("--diff", "-D"):
            show_diff = True
        elif arg in ("--check", "-C"):
            check = True
        elif not arg.startswith("-") and path is None:
            path = arg
        else:
            sys.exit(f"aaah edit: unexpected argument {arg!r}")
        idx += 1
    if not path:
        sys.exit("aaah edit: usage: aaah edit <path> [--fix-imports] [--diff] <<'PATCH'")
    if sys.stdin.isatty():
        sys.exit("aaah edit: provide <<<OLD / === / >>> blocks on stdin")
    try:
        edits = parse_delimited_edits(path, sys.stdin.read())
        res = run_text_replace_batch(
            edits,
            mode="check" if check else "apply",
            validate=validate,
            autofix=autofix,
            show_diff=show_diff,
        )
    except FastEditError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    changed = 1 if res["changed"] > 0 else 0
    print(f"edit [{path}]: {'changed 1' if changed else 'ok'}")
    for diff in res["diffs"]:
        print(diff)
    return 0


def _run_write_cmd(argv: list[str]) -> int:
    """Fast atomic write subcommand: aaah write <path> [flags] <<'EOF'."""
    path: str | None = None
    autofix = False
    validate: str | bool | None = None
    show_diff = os.environ.get("AAAH_DIFF") == "1"
    check = False
    idx = 0
    while idx < len(argv):
        arg = argv[idx]
        if arg in ("--fix-imports", "--autofix"):
            autofix = True
        elif arg == "--no-validate":
            validate = False
        elif arg == "--validate" and idx + 1 < len(argv):
            validate = argv[idx + 1]
            idx += 1
        elif arg.startswith("--validate="):
            validate = arg.split("=", 1)[1]
        elif arg in ("--diff", "-D"):
            show_diff = True
        elif arg in ("--check", "-C"):
            check = True
        elif not arg.startswith("-") and path is None:
            path = arg
        else:
            sys.exit(f"aaah write: unexpected argument {arg!r}")
        idx += 1
    if not path:
        sys.exit("aaah write: usage: aaah write <path> [--no-validate] [--diff] <<'EOF'")
    if sys.stdin.isatty():
        sys.exit("aaah write: provide file content on stdin")
    data = sys.stdin.buffer.read()
    target = Path(path)
    old_bytes = target.read_bytes() if target.exists() else None
    if old_bytes == data and not autofix:
        print(f"write [{path}]: ok")
        return 0
    try:
        final = validate_and_write(
            target,
            data,
            validate=validate,
            autofix=autofix,
            raw_path=path,
            apply=not check,
        )
    except FastEditError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if not check:
        record_undo([(target, old_bytes)])
    print(f"write [{path}]: changed 1")
    if show_diff:
        d = format_diff(path, old_bytes or b"", final)
        if d:
            print(d)
    return 0


def _run_rm_cmd(argv: list[str]) -> int:
    """Fast safe delete subcommand: aaah rm <path>... [--check]."""
    check = False
    paths: list[str] = []
    for arg in argv:
        if arg in ("--check", "-C"):
            check = True
        elif arg.startswith("-"):
            sys.exit(f"aaah rm: unexpected flag {arg!r}")
        else:
            paths.append(arg)
    if not paths:
        sys.exit("aaah rm: usage: aaah rm <path>...")
    try:
        changed = safe_remove(paths, check=check)
    except FastEditError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(f"rm: {'changed ' + str(changed) if changed else 'ok'}")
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


def _mark_text_replace_unsafe(ds: object) -> object:
    """Wrap old_text/new_text inside text_replace as AnsibleUnsafeText automatically."""
    try:
        from ansible.utils.unsafe_proxy import wrap_var  # type: ignore[import-untyped]
    except ImportError:
        return ds

    def walk(node: object) -> None:
        if isinstance(node, list):
            for item in node:
                walk(item)
            return
        if not isinstance(node, dict):
            return
        tr = node.get("text_replace")
        if isinstance(tr, dict) and isinstance(tr.get("edits"), list):
            for edit in tr["edits"]:
                if isinstance(edit, dict):
                    for field in ("old_text", "new_text"):
                        if isinstance(edit.get(field), str):
                            edit[field] = wrap_var(edit[field])
        for key in ("tasks", "pre_tasks", "post_tasks", "handlers", "block", "rescue", "always"):
            if key in node:
                walk(node[key])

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
) -> tuple[bool, bool, str | None, list[str], list[str]]:
    """Extract aaah-only flags (--init [LANG], --verify, --cleanup DIR) from argv."""
    init_mode = False
    init_lang: str | None = None
    verify = False
    cleanups: list[str] = []
    rest: list[str] = []
    idx = 0
    while idx < len(argv):
        arg = argv[idx]
        if arg == "--init":
            init_mode = True
            if idx + 1 < len(argv) and not argv[idx + 1].startswith("-"):
                init_lang = argv[idx + 1]
                idx += 2
            else:
                idx += 1
        elif arg.startswith("--init="):
            init_mode = True
            init_lang = arg.split("=", 1)[1]
            idx += 1
        elif arg == "--verify":
            verify = True
            idx += 1
        elif arg == "--cleanup" and idx + 1 < len(argv):
            cleanups.append(argv[idx + 1])
            idx += 2
        elif arg.startswith("--cleanup="):
            cleanups.append(arg.split("=", 1)[1])
            idx += 1
        else:
            rest.append(arg)
            idx += 1
    return init_mode, verify, init_lang, cleanups, rest


def _try_fast_stdin(argv: list[str]) -> tuple[bool, int, str | None]:
    """Try running a pure literal YAML stdin batch without importing Ansible.

    Returns (handled, exit_code, cached_stdin_source).
    """
    init_mode, verify, _, cleanups, rest = _split_aaah_flags(argv)
    if init_mode or verify:
        return False, 0, None
    allowed_fast_flags = {"--check", "-C", "--diff", "-D"}
    if any(arg not in allowed_fast_flags for arg in rest):
        return False, 0, None
    if sys.stdin.isatty():
        return False, 0, None
    source = sys.stdin.read()
    if not source.strip():
        sys.exit("aaah: no tasks on stdin")
    try:
        parsed = load_yaml_literal(source)
    except Exception:  # noqa: BLE001
        return False, 0, source
    if not can_run_fast_yaml(parsed):
        return False, 0, source
    check = "--check" in rest or "-C" in rest
    show_diff = "--diff" in rest or "-D" in rest or os.environ.get("AAAH_DIFF") == "1"
    try:
        rc = run_fast_yaml(parsed, check=check, show_diff=show_diff)
    except FastEditError as exc:
        print(str(exc), file=sys.stderr)
        rc = 2
    finally:
        for path in cleanups:
            shutil.rmtree(path, ignore_errors=True)
    return True, rc, source


def _dispatch_subcommand(argv: list[str]) -> int | None:
    """Handle pure-Python fast subcommands before importing Ansible."""
    if not argv:
        return None
    cmd = argv[0]
    if cmd == "--version" and len(argv) == 1:
        print(f"aaah {__version__}")
        return 0
    if cmd == "--roles" and len(argv) == 1:
        return _list_roles()
    if cmd == "edit":
        return _run_edit_cmd(argv[1:])
    if cmd == "write":
        return _run_write_cmd(argv[1:])
    if cmd == "rm":
        return _run_rm_cmd(argv[1:])
    if cmd == "undo":
        return _run_undo_cmd(argv[1:])
    return None


def main(argv: list[str], *, pre_read_stdin: str | None = None) -> None:
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    sub_rc = _dispatch_subcommand(argv)
    if sub_rc is not None:
        if sub_rc != 0:
            raise SystemExit(sub_rc)
        return

    bootstrap()
    from aaah.ap_hack import (
        DataLoader,
        Playbook,
        PlaybookCLI,
        _error_utils,
    )

    def patch(source: str) -> None:
        _STATE["source"] = source
        data = source.encode()
        orig_load: Any = Playbook.load

        def load(file_name: str, variable_manager: Any = None, loader: Any = None) -> Any:
            if file_name == STDIN:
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
            ds = _mark_text_replace_unsafe(ds)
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

    def _patch_verify_loader() -> None:
        orig_from_file: Any = DataLoader.load_from_file

        def from_file(self: Any, file_name: str, *args: Any, **kwargs: Any) -> Any:
            ds = orig_from_file(self, file_name, *args, **kwargs)
            ds = _mark_text_replace_unsafe(ds)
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

    init_mode, verify, init_lang, cleanups, args = _split_aaah_flags(list(argv))
    init_tmp: Path | None = None
    try:
        if any(a in ("-h", "--help") for a in args):
            rc = _run_cli(args, fork=False)
            if rc != 0:
                raise SystemExit(rc)
            return
        use_stdin = False
        if init_mode:
            lang = _detect_lang(init_lang)
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", suffix=".yml", delete=False
            ) as tmp_f:
                tmp_f.write(_build_init_tasks(lang))
                init_tmp = Path(tmp_f.name)
            args.append(str(init_tmp))
        elif not _has_playbook_arg(args):
            use_stdin = True
            if pre_read_stdin is not None:
                source = pre_read_stdin
            else:
                if sys.stdin.isatty():
                    sys.exit("aaah: give tasks on stdin, or a playbook file")
                source = sys.stdin.read()
            if not source.strip():
                sys.exit("aaah: no tasks on stdin")
            patch(source)
            args.append(STDIN)
        do_verify = verify and "--check" not in args and "-C" not in args
        rc = _run_cli(args, fork=do_verify)
        if rc != 0:
            raise SystemExit(rc)
        if do_verify:
            if not use_stdin:
                _patch_verify_loader()
            os.environ["AP_FAIL_ON_CHANGE"] = "1"
            try:
                rc2 = _run_cli(["--check", *args], fork=True)
            finally:
                os.environ.pop("AP_FAIL_ON_CHANGE", None)
            if rc2 != 0:
                raise SystemExit(rc2)
    finally:
        if init_tmp is not None:
            init_tmp.unlink(missing_ok=True)
        for path in cleanups:
            shutil.rmtree(path, ignore_errors=True)


def entry() -> None:
    """Console script entry point: pure-Python fast path first, Ansible when needed."""
    argv = sys.argv[1:]
    sub_rc = _dispatch_subcommand(argv)
    if sub_rc is not None:
        if sub_rc != 0:
            raise SystemExit(sub_rc)
        return
    handled, rc, cached = _try_fast_stdin(argv)
    if handled:
        if rc != 0:
            raise SystemExit(rc)
        return
    bootstrap()
    from aaah.ap_hack import fast_exit

    fast_exit(lambda a: main(a, pre_read_stdin=cached), argv)


if __name__ == "__main__":
    entry()
