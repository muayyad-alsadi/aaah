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
    aaah --jsonl <<'JSONL'                      # newline-delimited JSON tasks (auto-detected)
    aaah --no-verify <<'YML'                    # skip automatic idempotency --check pass
    aaah --retry [--from N | --from-failed]     # retry last failed stdin batch
    aaah --init [python|golang]                 # wire AGENTS.md & docs/agents/ansible.md
    aaah --roles                                # list bundled and project roles
    aaah undo [--list]                          # revert the last batch
    aaah --check --diff <<'YML'                 # ansible-playbook flags pass through
    aaah site.yml                               # full Ansible playbook file

Flags handled by aaah:
    --jsonl          Force JSONL task list parsing on stdin (auto-detected on leading '{').
    --no-verify      Skip the automatic --check idempotency pass (or set AAAH_NO_VERIFY=1).
    --verify         Force the --check idempotency pass on (default).
    --retry          Re-run the last failed batch saved in external state storage.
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
import re
import signal
import sys
from pathlib import Path
from typing import Any

from aaah import get_version

HERE = Path(__file__).resolve().parent
LANG_ALIASES = {"py": "python", "python": "python", "go": "golang", "golang": "golang"}


def _templates_dir() -> Path:
    """Return the templates directory (wheel-bundled or repo docs/templates)."""
    for candidate in (HERE / "templates", HERE.parent / "docs" / "templates"):
        if candidate.is_dir():
            return candidate
    sys.exit("aaah: templates directory not found")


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
    if "ansible.constants" in sys.modules:
        import ansible.constants as ac

        vars(ac)["DEFAULT_ROLES_PATH"] = [
            p for p in os.environ["ANSIBLE_ROLES_PATH"].split(os.pathsep) if p
        ]


def bootstrap() -> None:
    """Set the config and ensure Ansible can be imported."""
    import shlex
    import shutil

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


def _parse_role_spec_fast(text: str) -> tuple[str, list[tuple[str, bool]]] | None:
    """Parse standard meta/argument_specs.yml without importing PyYAML."""
    short_desc = ""
    opts: list[tuple[str, bool]] = []
    in_main = False
    in_opts = False
    opt_indent: int | None = None
    cur_opt: str | None = None
    cur_req = False
    for raw in text.splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if "&" in raw or "*" in raw:
            return None
        indent = len(raw) - len(raw.lstrip(" "))
        if stripped == "main:":
            in_main = True
            continue
        if not in_main:
            continue
        if indent <= 2 and stripped != "main:":
            break
        if stripped.startswith("short_description:"):
            val = stripped.split(":", 1)[1].strip()
            if not val or val[0] in ("|", ">"):
                return None
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
                val = val[1:-1]
            short_desc = val
            in_opts = False
        elif stripped == "options:" and indent == 4:
            in_opts = True
            opt_indent = None
        elif in_opts:
            if indent <= 4:
                in_opts = False
                continue
            if opt_indent is None:
                opt_indent = indent
            if indent == opt_indent and ":" in stripped:
                if cur_opt is not None:
                    opts.append((cur_opt, cur_req))
                key, rest = stripped.split(":", 1)
                cur_opt = key.strip()
                cur_req = rest.strip().startswith("{") and "required: true" in rest
            elif indent == opt_indent + 2 and cur_opt is not None and stripped.startswith("required:"):
                cur_req = stripped.split(":", 1)[1].strip().lower() == "true"
    if cur_opt is not None:
        opts.append((cur_opt, cur_req))
    if not short_desc:
        return None
    return short_desc, opts


def _list_roles() -> int:
    """Print bundled and project roles with their argument specs."""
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
        spec_file = role_dir / "meta" / "argument_specs.yml"
        try:
            raw_text = spec_file.read_text(encoding="utf-8")
        except OSError:
            print(f"- `{name}`")
            continue
        parsed = _parse_role_spec_fast(raw_text)
        if parsed is not None:
            short_desc, raw_list = parsed
            opts = ", ".join(
                f"`{k}`{'' if req else '?'}" for k, req in sorted(raw_list)
            )
            print(f"- `{name}`: {short_desc} Vars: {opts}.")
            continue
        import yaml

        try:
            spec = yaml.safe_load(raw_text)
            main_ep = spec["argument_specs"]["main"]
            short_desc = main_ep["short_description"]
            raw_opts = main_ep.get("options") or {}
            opts = ", ".join(
                f"`{k}`{'' if v.get('required') else '?'}"
                for k, v in sorted(raw_opts.items())
            )
            print(f"- `{name}`: {short_desc} Vars: {opts}.")
        except (KeyError, TypeError, yaml.YAMLError):
            print(f"- `{name}`")
    return 0


def _run_undo_cmd(argv: list[str]) -> int:
    """Restore or list recent undo snapshots: aaah undo [--list]."""
    from aaah.fast import FastEditError, apply_undo, list_undo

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


_GO_INSTALL_TOOLS: tuple[tuple[str, str], ...] = (
    ("gopls", "golang.org/x/tools/gopls@latest"),
    ("goimports", "golang.org/x/tools/cmd/goimports@latest"),
    ("rf", "rsc.io/rf@latest"),
)


def _check_golang_tools() -> None:
    """Check Go tooling after --init golang; prompt on TTY or print Markdown."""
    import shutil
    import subprocess

    missing_base = [name for name in ("go", "gofmt") if not shutil.which(name)]
    missing_tools = [
        (name, pkg) for name, pkg in _GO_INSTALL_TOOLS if not shutil.which(name)
    ]
    if not missing_base and not missing_tools:
        return
    gobin = os.environ.get("GOBIN") or str(Path.home() / ".local" / "bin")
    cmds = [f'GOBIN="${{GOBIN:-$HOME/.local/bin}}" go install {pkg}' for _, pkg in missing_tools]
    all_missing = [*missing_base, *(name for name, _ in missing_tools)]

    if sys.stdin.isatty() and sys.stdout.isatty():
        print(f"\nMissing Go tools for aaah: {', '.join(all_missing)}")
        if "go" in missing_base:
            print("Install Go first (go + gofmt), then run:")
            for cmd in cmds:
                print(f"  {cmd}")
            return
        for cmd in cmds:
            print(f"  {cmd}")
        try:
            answer = input(f"Install missing Go tools into {gobin} now? [y/N] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if answer not in ("y", "yes"):
            return
        Path(gobin).mkdir(parents=True, exist_ok=True)
        install_env = {**os.environ, "GOBIN": gobin}
        for name, pkg in missing_tools:
            print(f"Installing {name} ({pkg})...")
            proc = subprocess.run(["go", "install", pkg], env=install_env, check=False)
            if proc.returncode != 0:
                print(f"aaah: failed to install {name} (exit {proc.returncode})", file=sys.stderr)
        path_entries = os.environ.get("PATH", "").split(os.pathsep)
        if gobin not in path_entries:
            print(f"Add {gobin} to your PATH so aaah can find the installed tools.")
        return

    lines = [
        "",
        "## Missing Go tools",
        "",
        f"Missing on `PATH`: {', '.join(f'`{name}`' for name in all_missing)}.",
        "",
    ]
    if "go" in missing_base:
        lines.append("Install Go (`go` and `gofmt`) first, then run:")
    else:
        lines.append("Run:")
    if cmds:
        lines.extend(["", "```bash", *cmds, "```"])
    print("\n".join(lines))


def _maybe_check_init_tools(argv: list[str]) -> None:
    """Run post-init tool checks in the client process (so TTY detection works)."""
    opts, _ = _split_aaah_flags(list(argv))
    if opts["init_mode"] and _detect_lang(opts["init_lang"]) == "golang":
        _check_golang_tools()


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
    tpl_dir = _templates_dir() / lang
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
PLAY_KEYS = {"hosts", "import_playbook", "ansible.builtin.import_playbook"}
_STATE = {"source": "", "virtual": str(Path.cwd() / "<stdin>")}
_HINTED = {"done": False}

_YAML_TRAP_HINT = (
    "aaah: hint: the batch failed to parse. If the YAML used indented blocks, "
    "retry as JSONL: one JSON object per line (aaah --jsonl, or a leading '{').\n"
)


def _print_yaml_hint(exc: BaseException, is_stdin: bool) -> None:
    """Print the JSONL hint once when the stdin task list fails to parse."""
    del exc
    if is_stdin and not _HINTED["done"]:
        _HINTED["done"] = True
        sys.stderr.write(_YAML_TRAP_HINT)
        sys.stderr.flush()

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
    deleted: set[str] = set()
    for item in tasks:
        if not isinstance(item, dict):
            continue
        fm = item.get("file") or item.get("ansible.builtin.file")
        if isinstance(fm, dict) and str(fm.get("state", "")).lower() == "absent":
            target = fm.get("path") or fm.get("dest") or fm.get("name")
            if isinstance(target, str):
                deleted.add(str(Path(target).resolve()))
    for item in tasks:
        if not isinstance(item, dict):
            continue
        _guard_task_for_verify(item)
        if not deleted:
            continue
        cp = item.get("copy") or item.get("ansible.builtin.copy")
        if isinstance(cp, dict):
            src = cp.get("src")
            if isinstance(src, str) and str(Path(src).resolve()) in deleted:
                item["when"] = False


def _skip_verify_tasks(ds: object) -> object:
    """In the --verify second pass, skip assert and read-only command/shell tasks."""
    if not isinstance(ds, list):
        return ds
    if any(isinstance(item, dict) and "hosts" in item for item in ds):
        for item in ds:
            if not isinstance(item, dict):
                continue
            for key in ("tasks", "pre_tasks", "post_tasks", "handlers"):
                nested = item.get(key)
                if isinstance(nested, list):
                    _guard_task_list_for_verify(nested)
            _guard_task_for_verify(item)
        return ds
    _guard_task_list_for_verify(ds)
    return ds


def _auto_copy_validator(dest: str) -> str | None:
    """Return a default validate command for copy tasks by destination suffix."""
    if "{{" in dest or "{%" in dest:
        return None
    suffix = Path(dest).suffix.lower()
    if suffix == ".py":
        return "python3 -m py_compile %s"
    if suffix == ".go":
        import shutil

        if shutil.which("gofmt"):
            return "gofmt -e %s"
    if suffix == ".json":
        return "python3 -m json.tool %s"
    return None


def _has_vars_decl(node: dict[object, object]) -> bool:
    if any(node.get(k) for k in ("vars", "vars_files", "vars_prompt", "loop")):
        return True
    return any(isinstance(k, str) and k.startswith("with_") for k in node)


def _adds_vars_after(node: dict[object, object]) -> bool:
    if node.get("register"):
        return True
    return any(
        k in node
        for k in (
            "set_fact",
            "ansible.builtin.set_fact",
            "include_vars",
            "ansible.builtin.include_vars",
        )
    )


def _needs_literal_copy(content: str, task_has_vars: bool) -> bool:
    if not task_has_vars:
        return True
    if "${{" in content or "{{-" in content or "{{ ." in content:
        return True
    if "{{" in content:
        import re

        if re.search(r"\{\{[^\n}]*\s\.[A-Za-z_]", content):
            return True
    if "{{" in content or "{%" in content:
        import jinja2

        try:
            jinja2.Environment(autoescape=True).parse(content)
        except jinja2.TemplateSyntaxError:
            return True
    return False


def _needs_literal_pattern(val: str, task_has_vars: bool) -> bool:
    # Never freeze a Jinja expression: role tasks such as
    # pattern: '{{ pattern | default(omit) }}' must stay templateable.
    if "{{" in val or "{%" in val or "{#" in val:
        return False
    return not task_has_vars or "{}" in val


def _prepare_tasks(
    ds: object, *, start_from: int = 0, has_cli_vars: bool = False
) -> object:
    """Apply auto-unsafe, auto-validate on copy, and optional --from slicing."""
    try:
        from ansible.utils.unsafe_proxy import wrap_var  # type: ignore[import-untyped]
    except ImportError:
        wrap_var = None

    def prepare_task(node: dict[object, object], scope_has_vars: bool) -> bool:
        task_has_vars = scope_has_vars or _has_vars_decl(node)
        tr = node.get("text_replace")
        if wrap_var is not None and isinstance(tr, dict):
            if isinstance(tr.get("edits"), list):
                for edit in tr["edits"]:
                    if isinstance(edit, dict):
                        for field in ("old_text", "new_text"):
                            if isinstance(edit.get(field), str):
                                edit[field] = wrap_var(edit[field])
            else:
                for field in ("old_text", "new_text"):
                    if isinstance(tr.get(field), str):
                        tr[field] = wrap_var(tr[field])
        ae = node.get("aider_edit")
        if (
            wrap_var is not None
            and isinstance(ae, dict)
            and isinstance(ae.get("blocks"), str)
            and _needs_literal_copy(ae["blocks"], task_has_vars)
        ):
            ae["blocks"] = wrap_var(ae["blocks"])

        for ckey in _COPY_KEYS:
            cp = node.get(ckey)
            if isinstance(cp, dict):
                content = cp.get("content")
                if (
                    wrap_var is not None
                    and isinstance(content, str)
                    and _needs_literal_copy(content, task_has_vars)
                ):
                    cp["content"] = wrap_var(content)
                val = cp.get("validate")
                if ckey == "copy":
                    if isinstance(val, str) and val.lower() in ("false", "none"):
                        cp["validate"] = False
                elif "dest" in cp and "content" in cp:
                    if val is False or (
                        isinstance(val, str) and val.lower() in ("false", "none")
                    ):
                        cp.pop("validate", None)
                    elif val is None and isinstance(cp.get("dest"), str):
                        auto = _auto_copy_validator(cp["dest"])
                        if auto:
                            cp["validate"] = auto

        if wrap_var is not None:
            gr = node.get("go_restructure")
            if isinstance(gr, dict):
                for field in ("pattern", "goal"):
                    val = gr.get(field)
                    if isinstance(val, str) and _needs_literal_pattern(val, task_has_vars):
                        gr[field] = wrap_var(val)
            inc = node.get("include_role") or node.get("ansible.builtin.include_role")
            tvars = node.get("vars")
            if (
                isinstance(inc, dict)
                and inc.get("name") == "go_restructure"
                and isinstance(tvars, dict)
            ):
                for field in ("pattern", "goal"):
                    val = tvars.get(field)
                    if isinstance(val, str) and _needs_literal_pattern(val, task_has_vars):
                        tvars[field] = wrap_var(val)

        nested_vars = task_has_vars
        for bkey in ("block", "rescue", "always"):
            nested = node.get(bkey)
            if isinstance(nested, list):
                nested_vars = walk_list(nested, nested_vars)
        return nested_vars or _adds_vars_after(node)

    def walk_list(items: list[object], base_has_vars: bool) -> bool:
        cur = base_has_vars
        for item in items:
            if not isinstance(item, dict):
                continue
            if any(k in item for k in ("hosts", "tasks", "pre_tasks", "post_tasks", "handlers")):
                pvars = cur or _has_vars_decl(item)
                for sec in ("pre_tasks", "tasks", "post_tasks", "handlers"):
                    sub = item.get(sec)
                    if isinstance(sub, list):
                        pvars = walk_list(sub, pvars)
            else:
                cur = prepare_task(item, cur)
        return cur

    if start_from > 1 and isinstance(ds, list) and len(ds) == 1 and isinstance(ds[0], dict):
        tasks = ds[0].get("tasks")
        if isinstance(tasks, list):
            ds[0]["tasks"] = tasks[start_from - 1 :]

    if isinstance(ds, list):
        walk_list(ds, has_cli_vars)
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
        if str(self) == _STATE["virtual"]:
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
        "jsonl": False,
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
        elif arg == "--jsonl":
            opts["jsonl"] = True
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


_BLOCK_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+$")


def _resolve_at_keys(node: Any, blocks: dict[str, str]) -> None:
    if isinstance(node, list):
        for child in node:
            _resolve_at_keys(child, blocks)
        return
    if not isinstance(node, dict):
        return
    for key in list(node):
        if isinstance(key, str) and key.startswith("@") and len(key) > 1:
            target = key[1:]
            if target in node:
                sys.exit(f"aaah: cannot set both {target} and {key}")
            raw_ref = node.pop(key)
            if not isinstance(raw_ref, str):
                sys.exit(f"aaah: unknown block ref @{raw_ref}")
            ref = raw_ref[1:] if raw_ref.startswith("@") else raw_ref
            if ref not in blocks:
                sys.exit(f"aaah: unknown block ref @{ref}")
            node[target] = blocks[ref]
        else:
            _resolve_at_keys(node[key], blocks)


def _parse_jsonl(source: str) -> list[dict[str, Any]]:
    """Parse newline-delimited JSON objects and optional <<< @name raw blocks."""
    items: list[dict[str, Any]] = []
    blocks: dict[str, str] = {}
    block_name: str | None = None
    block_start = 0
    block_buf: list[str] = []
    for lineno, raw in enumerate(source.splitlines(keepends=True), start=1):
        stripped = raw.strip()
        if block_name is not None:
            if stripped == f">>> @{block_name}":
                blocks[block_name] = "".join(block_buf)
                block_name = None
                block_buf = []
            else:
                block_buf.append(raw)
            continue
        if not stripped:
            continue
        if stripped.startswith("<<< @"):
            name = stripped[5:].strip()
            if not _BLOCK_NAME_RE.match(name):
                sys.exit(f"aaah: invalid block name on line {lineno}: {stripped!r}")
            if name in blocks:
                sys.exit(f"aaah: duplicate block @{name} on line {lineno}")
            block_name = name
            block_start = lineno
            block_buf = []
            continue
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError as exc:
            lo = max(0, exc.pos - 40)
            hi = min(len(stripped), exc.pos + 40)
            prefix = "..." if lo > 0 else ""
            suffix = "..." if hi < len(stripped) else ""
            sys.exit(
                f"aaah: invalid JSONL on line {lineno}: {exc}\n"
                f"  near: {prefix}{stripped[lo:hi]}{suffix}"
            )
        if not isinstance(obj, dict):
            sys.exit(f"aaah: invalid JSONL on line {lineno}: expected JSON object")
        items.append(obj)
    if block_name is not None:
        sys.exit(f"aaah: unclosed block @{block_name} (started on line {block_start})")
    _resolve_at_keys(items, blocks)
    return items


def _state_paths() -> tuple[Path, Path]:
    from aaah.fast import state_dir

    base = state_dir()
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
            f"> saved {last_yml} (failed at t{ft}); fix it and run "
            f"'aaah --retry' (or 'aaah --retry --from-failed')",
            file=sys.stderr,
        )
    else:
        print(
            f"> saved {last_yml}; fix it and run 'aaah --retry'",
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
        print(f"aaah {get_version()}")
        return 0
    if argv == ["--roles"]:
        return _list_roles()
    if argv[0] == "undo":
        return _run_undo_cmd(argv[1:])
    return None


def main(argv: list[str], *, stdin_bytes: bytes | None = None) -> None:
    import shutil
    import tempfile
    import types

    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    early_rc = _dispatch_early(argv)
    if early_rc is not None:
        if early_rc != 0:
            raise SystemExit(early_rc)
        return

    bootstrap()
    from aaah.aaah_workarounds import (
        DataLoader,
        Playbook,
        PlaybookCLI,
        _error_utils,
    )

    def patch(
        source: str,
        *,
        trigger: str = STDIN,
        start_from: int = 0,
        jsonl: bool = False,
        has_cli_vars: bool = False,
    ) -> None:
        virtual = str(Path.cwd() / "<stdin>")
        _STATE["source"] = source
        _STATE["virtual"] = virtual
        lead = source.lstrip()
        use_jsonl = jsonl or lead.startswith("{") or lead.startswith("<<< @")
        data = source.encode()
        orig_load: Any = Playbook.load

        def load(file_name: str, variable_manager: Any = None, loader: Any = None) -> Any:
            if file_name == trigger or (
                trigger != STDIN and str(Path(file_name).resolve()) == trigger
            ):
                file_name = virtual
            try:
                return orig_load(file_name, variable_manager, loader)
            except Exception as exc:
                _print_yaml_hint(exc, True)
                raise

        orig_get: Any = DataLoader._get_file_contents

        def get(self: Any, file_name: str) -> tuple[bytes, bool]:
            if file_name == virtual:
                return data, True
            return orig_get(self, file_name)

        orig_from_file: Any = DataLoader.load_from_file

        def from_file(self: Any, file_name: str, *args: Any, **kwargs: Any) -> Any:
            if use_jsonl and self.path_dwim(file_name) == virtual:
                ds: Any = _parse_jsonl(source)
                ds = as_playbook(ds)
                ds = _prepare_tasks(ds, start_from=start_from, has_cli_vars=has_cli_vars)
                if os.environ.get("AP_FAIL_ON_CHANGE") == "1":
                    ds = _skip_verify_tasks(ds)
                return ds
            try:
                ds = orig_from_file(self, file_name, *args, **kwargs)
            except Exception as exc:
                _print_yaml_hint(exc, self.path_dwim(file_name) == virtual)
                raise
            if self.path_dwim(file_name) == virtual:
                ds = as_playbook(ds)
                ds = _prepare_tasks(ds, start_from=start_from, has_cli_vars=has_cli_vars)
            else:
                ds = _prepare_tasks(ds, has_cli_vars=has_cli_vars)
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

    def _patch_file_loader(*, start_from: int = 0, has_cli_vars: bool = False) -> None:
        orig_from_file: Any = DataLoader.load_from_file

        def from_file(self: Any, file_name: str, *args: Any, **kwargs: Any) -> Any:
            try:
                ds = orig_from_file(self, file_name, *args, **kwargs)
            except Exception as exc:
                _print_yaml_hint(exc, False)
                raise
            ds = _prepare_tasks(ds, start_from=start_from, has_cli_vars=has_cli_vars)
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
            if isinstance(exc.code, str) and exc.code:
                print(exc.code, file=sys.stderr)
                sys.stderr.flush()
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
        has_cli_vars = any(
            a in ("-e", "--extra-vars") or a.startswith(("-e", "--extra-vars=")) for a in args
        )
        use_stdin = False

        if opts["retry"]:
            last_yml, last_meta = _state_paths()
            if not last_yml.is_file():
                sys.exit(f"aaah --retry: no saved failed batch ({last_yml})")
            saved_meta: dict[str, Any] = {}
            if last_meta.is_file():
                saved_meta = json.loads(last_meta.read_text(encoding="utf-8"))
            if opts["from_failed"] and start_from == 0:
                start_from = int(saved_meta.get("failed_task") or 0)
            if not args and isinstance(saved_meta.get("args"), list):
                args = [str(a) for a in saved_meta["args"]]
                has_cli_vars = any(
                    a in ("-e", "--extra-vars") or a.startswith(("-e", "--extra-vars="))
                    for a in args
                )
            if "--verify" not in argv and "--no-verify" not in argv:
                verify = bool(saved_meta.get("verify", verify))
            stdin_source = last_yml.read_text(encoding="utf-8")
            trigger = str(last_yml.resolve())
            patch(
                stdin_source,
                trigger=trigger,
                start_from=start_from,
                jsonl=bool(opts["jsonl"]),
                has_cli_vars=has_cli_vars,
            )
            args.append(trigger)
            use_stdin = True
        elif opts["init_mode"]:
            lang = _detect_lang(opts["init_lang"])
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", suffix=".yml", delete=False
            ) as tmp_f:
                tmp_f.write(_build_init_tasks(lang))
                init_tmp = Path(tmp_f.name)
            _patch_file_loader(has_cli_vars=has_cli_vars)
            args.append(str(init_tmp))
        elif not _has_playbook_arg(args):
            use_stdin = True
            if stdin_bytes is not None:
                stdin_source = stdin_bytes.decode("utf-8", errors="replace")
            else:
                if sys.stdin.isatty():
                    sys.exit("aaah: give tasks on stdin, or a playbook file")
                stdin_source = sys.stdin.read()
            if not stdin_source.strip():
                sys.exit("aaah: no tasks on stdin")
            patch(
                stdin_source,
                start_from=start_from,
                jsonl=bool(opts["jsonl"]),
                has_cli_vars=has_cli_vars,
            )
            args.append(STDIN)
        else:
            _patch_file_loader(start_from=start_from, has_cli_vars=has_cli_vars)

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
        if use_stdin:
            _clear_failed_run()
    finally:
        os.environ.pop("AAAH_META_FILE", None)
        if meta_tmp is not None:
            meta_tmp.unlink(missing_ok=True)
        if init_tmp is not None:
            init_tmp.unlink(missing_ok=True)
        for path in opts["cleanups"]:
            shutil.rmtree(path, ignore_errors=True)


_VALUE_FLAGS = frozenset(
    {"--init", "--from", "--cleanup", "-e", "--extra-vars", "-i", "-t", "-l", "-M", "--forks"}
)


def _scan_argv_for_daemon(argv: list[str]) -> tuple[bool, bool]:
    """Return (daemon_eligible, needs_stdin) without loading Ansible."""
    opts, rest = _split_aaah_flags(list(argv))
    if opts["init_mode"] or opts["retry"]:
        return True, False
    has_playbook = False
    skip_next = False
    for arg in rest:
        if skip_next:
            skip_next = False
            continue
        if arg in _VALUE_FLAGS:
            skip_next = True
            continue
        if arg.startswith("-"):
            continue
        has_playbook = True
        break
    if has_playbook:
        return True, False
    if sys.stdin.isatty():
        return False, False
    return True, True


def entry() -> None:
    """Console script entry point with fast_exit when Ansible is loaded."""
    argv = sys.argv[1:]
    early_rc = _dispatch_early(argv)
    if early_rc is not None:
        if early_rc != 0:
            raise SystemExit(early_rc)
        return
    stdin_bytes: bytes | None = None
    eligible, needs_stdin = _scan_argv_for_daemon(argv)
    if (
        eligible
        and os.environ.get("AAAH_NO_DAEMON") != "1"
        and "-h" not in argv
        and "--help" not in argv
    ):
        from aaah.daemon import spawn_daemon, stop_stale_daemon, try_run_via_daemon

        if "--init" in argv:
            stop_stale_daemon()
        if needs_stdin:
            stdin_bytes = sys.stdin.buffer.read()
        rc = try_run_via_daemon(argv, stdin_bytes)
        if rc is not None:
            if rc != 0:
                raise SystemExit(rc)
            _maybe_check_init_tools(argv)
            return
        spawn_daemon()
    bootstrap()
    from aaah.aaah_workarounds import fast_exit

    def _run_and_check(args: list[str]) -> None:
        main(args, stdin_bytes=stdin_bytes)
        _maybe_check_init_tools(args)

    fast_exit(_run_and_check, argv)


if __name__ == "__main__":
    entry()
