#!/usr/bin/env python3
"""aaah: AAAH as a Harness — idempotent Ansible task runner for AI coding agents.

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
    aaah --init [LANGS][,no-ast]                # wire AGENTS.md & docs/agents/ansible.md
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
    --init [LANGS]   Wire AGENTS.md and docs/agents/ansible.md (auto or comma-separated).
                     Add no-ast to leave out the AST tasks.
    --cleanup DIR    Remove DIR in a finally block after the run.
    --roles          List available roles with their descriptions and vars.
    --version        Print aaah version and exit.
"""

from __future__ import annotations

import contextlib
import importlib
import io
import json
import os
import pathlib
import re
import signal
import sys
import warnings
from pathlib import Path
from typing import Any, NoReturn

from aaah import get_version

HERE = Path(__file__).resolve().parent
LANG_ALIASES = {
    "py": "python",
    "python": "python",
    "go": "golang",
    "golang": "golang",
    "ts": "typescript",
    "js": "typescript",
    "node": "typescript",
    "typescript": "typescript",
    "javascript": "typescript",
}
_LANG_TITLES = {"python": "Python", "golang": "Go", "typescript": "JS/TS"}
_SKIP_WALK_DIRS = frozenset(
    {
        ".git",
        "node_modules",
        ".venv",
        "venv",
        "vendor",
        "dist",
        "build",
        "__pycache__",
        ".tox",
        ".mypy_cache",
        ".ruff_cache",
    }
)
_EXT_TO_LANG = {
    ".py": "python",
    ".go": "golang",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".js": "typescript",
    ".jsx": "typescript",
    ".mjs": "typescript",
    ".cjs": "typescript",
}


def _templates_dir() -> Path:
    """Return the templates directory (wheel-bundled or repo docs/templates)."""
    for candidate in (HERE / "templates", HERE.parent / "docs" / "templates"):
        if candidate.is_dir():
            return candidate
    sys.exit("aaah: templates directory not found. Reinstall aaah")


def _silence_dep_warnings() -> None:
    """Silence third-party deprecation/startup warning noise inside aaah only."""
    warnings.filterwarnings("ignore", category=DeprecationWarning)
    warnings.filterwarnings("ignore", category=PendingDeprecationWarning)
    warnings.filterwarnings("ignore", category=FutureWarning)
    warnings.filterwarnings(
        "ignore",
        category=UserWarning,
        module=r"^(ansible|cryptography|rope|pkg_resources|urllib3|paramiko)\b",
    )


def _configure_env() -> None:
    """Point Ansible at the packaged config, plugins, and roles."""
    _silence_dep_warnings()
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
        sys.exit(
            f"aaah: cannot find the Python of {exe}. "
            "Reinstall ansible-core, or run 'python3 -m aaah.cli'"
        )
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


def _check_golang_tools(ast: bool = True) -> None:
    """Check Go tooling after --init golang; prompt on TTY or print Markdown.

    Without the AST tasks, only goimports (autofix) is of use.
    """
    import shutil
    import subprocess

    missing_base = [name for name in ("go", "gofmt") if not shutil.which(name)]
    missing_tools = [
        (name, pkg)
        for name, pkg in _GO_INSTALL_TOOLS
        if (ast or name == "goimports") and not shutil.which(name)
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
                print(
                    f"aaah: failed to install {name} (exit {proc.returncode}). "
                    f"Install it by hand: go install {pkg}",
                    file=sys.stderr,
                )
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


def _has_typescript_pkg(root: Path, has_node: bool) -> bool:
    """Return True if the typescript npm package is resolvable locally or globally."""
    import shutil
    import subprocess

    for base in (root, *root.parents):
        if (base / "node_modules" / "typescript").is_dir():
            return True
    if not has_node:
        return False
    proc = subprocess.run(
        ["node", "-e", "require.resolve('typescript')"],
        cwd=str(root),
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode == 0:
        return True
    if shutil.which("npm"):
        gproc = subprocess.run(
            ["npm", "root", "-g"],
            capture_output=True,
            text=True,
            check=False,
        )
        if gproc.returncode == 0:
            groot = gproc.stdout.strip()
            if groot and (Path(groot) / "typescript").is_dir():
                return True
    return False


def _check_typescript_tools(cwd: Path | None = None, ast: bool = True) -> None:
    """Check Node, TypeScript, and JS/TS formatter config after --init typescript."""
    import shutil

    from aaah.fast import find_js_format_cmd

    root = cwd or Path.cwd()
    has_node = bool(shutil.which("node"))
    has_ts = _has_typescript_pkg(root, has_node)
    fmt_cmd = find_js_format_cmd(root)

    notes: list[str] = []
    if not has_node:
        notes.append(
            "- Missing `node` on `PATH`. Install Node.js to enable JS/TS validation and `ast_refactor`."
        )
    if not has_ts:
        notes.append(
            "- `typescript` package not found. Install it (`npm install -D typescript` or "
            "`npm install -g typescript`) to enable TS/JSX validation and `ast_refactor`."
        )
    if fmt_cmd is None:
        notes.append(
            "- No `format` script found in `package.json` or `justfile`. Add one that accepts "
            'file paths (for example, `"format": "prettier --write"` or '
            '`"format": "biome check --write"`) so `aaah` can format edited JS/TS files automatically.'
        )
    if notes:
        text = "\n".join(["", "## JS/TS tools", "", *notes])
        print(text if ast else text.replace(" and `ast_refactor`", ""))


def _maybe_check_init_tools(argv: list[str]) -> None:
    """Run post-init tool checks in the client process (so TTY detection works)."""
    opts, _ = _split_aaah_flags(list(argv))
    if not opts["init_mode"]:
        return
    langs, ast = _init_choice(opts["init_lang"])
    if "golang" in langs:
        _check_golang_tools(ast)
    if "typescript" in langs:
        _check_typescript_tools(ast=ast)


def _init_choice(explicit: str | None) -> tuple[list[str], bool]:
    """Return the languages of --init, and False if `no-ast` is in the list."""
    parts = explicit.split(",") if explicit is not None else []
    langs = [part for part in parts if part.strip().lower() != "no-ast"]
    ast = len(langs) == len(parts)
    return _detect_langs(",".join(langs) if langs else None), ast


def _detect_langs(explicit: str | None, cwd: Path | None = None) -> list[str]:
    """Resolve explicit comma-separated languages or auto-detect from cwd by file count."""
    if explicit is not None:
        langs: list[str] = []
        valid = ", ".join(sorted(set(LANG_ALIASES.values())))
        for raw in explicit.split(","):
            key = raw.strip().lower()
            if not key or key not in LANG_ALIASES:
                bad = raw.strip() or explicit
                sys.exit(f"aaah: unknown --init language {bad!r}; choose from: {valid}, no-ast")
            canonical = LANG_ALIASES[key]
            if canonical not in langs:
                langs.append(canonical)
        return langs

    root = cwd or Path.cwd()
    counts: dict[str, int] = {}
    for _, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in _SKIP_WALK_DIRS]
        for fname in files:
            lang = _EXT_TO_LANG.get(Path(fname).suffix.lower())
            if lang is not None:
                counts[lang] = counts.get(lang, 0) + 1
    if counts:
        return [lang for lang, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]
    if (root / "go.mod").is_file():
        return ["golang"]
    if any((root / name).is_file() for name in ("tsconfig.json", "jsconfig.json", "package.json")):
        return ["typescript"]
    return ["python"]


def _keep_parts(text: str, ast: bool) -> str:
    """Keep the `{{#AST}}` parts of a template with AST tasks, the `{{^AST}}` parts without."""
    drop, keep = ("^", "#") if ast else ("#", "^")
    text = re.sub(rf"^\{{\{{\{drop}AST\}}\}}\n.*?^\{{\{{/AST\}}\}}\n", "", text, flags=re.M | re.S)
    return text.replace(f"{{{{{keep}AST}}}}\n", "").replace("{{/AST}}\n", "")


def _render_init_docs(langs: list[str], ast: bool = True) -> tuple[str, str]:
    """Compose (agents_section, ansible_doc) from docs/templates/ for ordered langs."""
    tpl_root = _templates_dir()
    core_dir = tpl_root / "core"
    core_agents = core_dir / "agents-section.md"
    core_ansible = core_dir / "ansible.md"
    if not core_agents.is_file() or not core_ansible.is_file():
        sys.exit(f"aaah: missing core templates under {core_dir}. Reinstall aaah")

    has_restructure = ast and any(lang in ("python", "golang") for lang in langs)
    if has_restructure:
        direct_tasks = "`aider_edit`, `text_replace`, `copy`, `file`, `ast_refactor`, and `ast_restructure`"
    elif ast:
        direct_tasks = "`aider_edit`, `text_replace`, `copy`, `file`, and `ast_refactor`"
    else:
        direct_tasks = "`aider_edit`, `text_replace`, `copy`, and `file`"
    restructure_role = (
        "- `ast_restructure`: project-wide AST pattern rewrite (Python `rope`, Go `gofmt -r` / `rf`).\n"
        "  Vars: `pattern`?, `goal`?, `paths`?, `args`?, `imports`?, `script`?, `root`?.\n"
        if has_restructure
        else ""
    )

    ast_tasks_parts: list[str] = []
    ast_example_parts: list[str] = []
    ast_guide_parts: list[str] = []
    aider_example = ""
    for idx, lang in enumerate(langs):
        ldir = tpl_root / lang
        tasks_f = ldir / "ast-tasks.md"
        ex_f = ldir / "ast-example.md"
        guide_f = ldir / "ansible-guide.md"
        aider_f = ldir / "aider-example.md"
        for req in (tasks_f, ex_f, guide_f, aider_f):
            if not req.is_file():
                sys.exit(f"aaah: missing template {req}. Reinstall aaah")
        ast_tasks_parts.append(tasks_f.read_text(encoding="utf-8").rstrip("\n"))
        ast_example_parts.append(ex_f.read_text(encoding="utf-8").rstrip("\n"))
        ast_guide_parts.append(guide_f.read_text(encoding="utf-8").rstrip("\n"))
        if idx == 0:
            aider_example = aider_f.read_text(encoding="utf-8").rstrip("\n")

    lang_title = ", ".join(_LANG_TITLES.get(lang, lang) for lang in langs)

    agents_text = _keep_parts(core_agents.read_text(encoding="utf-8"), ast)
    agents_text = agents_text.replace("{{AST_TASKS}}", "\n".join(ast_tasks_parts))
    agents_text = agents_text.replace("{{AIDER_EXAMPLE}}", aider_example)
    agents_text = agents_text.replace("{{AST_EXAMPLES}}", "\n".join(ast_example_parts))

    ansible_text = _keep_parts(core_ansible.read_text(encoding="utf-8"), ast)
    ansible_text = ansible_text.replace("{{LANG_TITLE}}", lang_title)
    ansible_text = ansible_text.replace("{{DIRECT_TASKS}}", direct_tasks)
    ansible_text = ansible_text.replace("{{RESTRUCTURE_ROLE}}\n", restructure_role)
    ansible_text = ansible_text.replace("{{RESTRUCTURE_ROLE}}", restructure_role.rstrip("\n"))
    ansible_text = ansible_text.replace("{{AST_GUIDE}}", "\n\n".join(ast_guide_parts))
    return agents_text, ansible_text


def _yaml_indented(text: str, spaces: int = 10) -> str:
    pad = " " * spaces
    return "\n".join(f"{pad}{line}" if line else "" for line in text.rstrip("\n").splitlines())


_SECTION = "## Agent Tooling (aaah)"
_RFC = "MUST, MUST NOT, SHOULD, SHOULD NOT: RFC 2119. "


def _head(paths: tuple[Path, ...]) -> str:
    """Return the text of the first file in paths, before the aaah section."""
    for path in paths:
        if path.is_file():
            return path.read_text(encoding="utf-8", errors="replace").partition(_SECTION)[0]
    return ""


def _link_task(dest: Path, src: str) -> str:
    return f"    - file:\n        src: {src}\n        dest: {json.dumps(str(dest))}\n        state: link\n"


def _build_init_tasks(langs: list[str], ast: bool) -> str:
    """Build an Ansible playbook that wires AGENTS.md, CLAUDE.md and docs/agents/ansible.md."""
    agents_text, ansible_text = _render_init_docs(langs, ast)
    cwd = Path.cwd()
    agents_dir = cwd / "docs" / "agents"
    dest_ansible = agents_dir / "ansible.md"
    dest_agents = cwd / "AGENTS.md"
    dest_claude = cwd / "CLAUDE.md"
    if "RFC 2119" in _head((dest_agents, dest_claude)):
        agents_text = agents_text.replace(_RFC, "", 1)
    has_agents, has_claude = os.path.lexists(dest_agents), os.path.lexists(dest_claude)
    link_agents = _link_task(dest_agents, "CLAUDE.md") if has_claude and not has_agents else ""
    link_claude = "" if has_claude else _link_task(dest_claude, "AGENTS.md")
    indented_ansible = _yaml_indented(ansible_text, 10)
    indented_agents = _yaml_indented(agents_text, 10)
    return (
        "- hosts: localhost\n"
        "  gather_facts: false\n"
        "  tasks:\n"
        "    - file:\n"
        f"        path: {json.dumps(str(agents_dir))}\n"
        "        state: directory\n"
        "    - copy:\n"
        f"        dest: {json.dumps(str(dest_ansible))}\n"
        "        content: !unsafe |2\n"
        f"{indented_ansible}\n"
        f"{link_agents}"
        "    - copy:\n"
        f"        dest: {json.dumps(str(dest_agents))}\n"
        "        force: false\n"
        '        content: "# AGENTS.md\\n"\n'
        f"{link_claude}"
        "    - blockinfile:\n"
        f"        path: {json.dumps(str(dest_agents))}\n"
        '        marker: "{mark}"\n'
        f'        marker_begin: "{_SECTION}"\n'
        '        marker_end: "<!-- /aaah -->"\n'
        "        insertafter: EOF\n"
        "        block: !unsafe |2\n"
        f"\n{indented_agents}\n"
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


def _guard_task_for_verify(task: dict[object, object], batch: str) -> None:
    """Disable assert and read-only command/shell tasks during --verify pass 2.

    A read-only command runs again if a template in batch uses its result.
    """
    for key in ("block", "rescue", "always"):
        nested = task.get(key)
        if isinstance(nested, list):
            _guard_task_list_for_verify(nested, batch)
    is_assert = any(key in task for key in _VERIFY_SKIP_ASSERT)
    is_readonly_cmd = (
        any(key in task for key in _VERIFY_SKIP_CMD) and task.get("changed_when") is False
    )
    name = task.get("register")
    if is_assert or (is_readonly_cmd and not name):
        task["when"] = False
    elif is_readonly_cmd and re.search(rf"\{{[{{%][^}}]*\b{re.escape(str(name))}\b", batch):
        task.setdefault("check_mode", False)


def _guard_task_list_for_verify(tasks: list[object], batch: str) -> None:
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
        _guard_task_for_verify(item, batch)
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
    batch = str(ds)
    if any(isinstance(item, dict) and "hosts" in item for item in ds):
        for item in ds:
            if not isinstance(item, dict):
                continue
            for key in ("tasks", "pre_tasks", "post_tasks", "handlers"):
                nested = item.get(key)
                if isinstance(nested, list):
                    _guard_task_list_for_verify(nested, batch)
            _guard_task_for_verify(item, batch)
        return ds
    _guard_task_list_for_verify(ds, batch)
    return ds


def _auto_copy_validator(dest: str) -> str | None:
    """Return a default validate command for copy tasks by destination suffix."""
    if "{{" in dest or "{%" in dest:
        return None
    suffix = Path(dest).suffix.lower()
    if suffix == ".py":
        return "python3 -m py_compile %s"
    if suffix == ".json":
        return "python3 -m json.tool %s"
    from aaah.fast import _default_validator

    return _default_validator(suffix)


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
            # The role file has only '{{ blocks }}' here. Do not freeze that.
            and "<<<<<<<" in ae["blocks"]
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
            gr = node.get("ast_restructure")
            if isinstance(gr, dict):
                for field in ("pattern", "goal"):
                    val = gr.get(field)
                    if isinstance(val, str) and _needs_literal_pattern(val, task_has_vars):
                        gr[field] = wrap_var(val)
            inc = node.get("include_role") or node.get("ansible.builtin.include_role")
            tvars = node.get("vars")
            if (
                isinstance(inc, dict)
                and inc.get("name") == "ast_restructure"
                and isinstance(tvars, dict)
            ):
                for field in ("pattern", "goal"):
                    val = tvars.get(field)
                    if isinstance(val, str) and _needs_literal_pattern(val, task_has_vars):
                        tvars[field] = wrap_var(val)
            if (
                isinstance(inc, dict)
                and inc.get("name") == "aider_edit"
                and isinstance(tvars, dict)
                and isinstance(tvars.get("blocks"), str)
            ):
                # The vars of the role itself are not a reason to read {{ }} in the code.
                own = {"blocks", "validate", "autofix", "atomic"}
                if _needs_literal_copy(tvars["blocks"], scope_has_vars or bool(set(tvars) - own)):
                    tvars["blocks"] = wrap_var(tvars["blocks"])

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
        "retry_file": None,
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
            if (
                idx + 1 < len(argv)
                and not argv[idx + 1].startswith("-")
                and argv[idx + 1].endswith((".jsonl", ".yml", ".yaml"))
            ):
                opts["retry_file"] = argv[idx + 1]
                idx += 2
            else:
                idx += 1
        elif arg.startswith("--retry="):
            opts["retry"] = True
            opts["retry_file"] = arg.split("=", 1)[1]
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
_JSONL_FIX = "One JSON object per line; long text in <<< @name"
_OBJECT_FIX = 'Write {"module": {...}}'


def _no_block(ref: object, blocks: dict[str, str]) -> str:
    """Say which names exist, and what to do next."""
    if not blocks:
        return f"aaah: no block @{ref}. Add <<< @{ref}"
    names = ", ".join(f"@{name}" for name in blocks)
    return f"aaah: no block @{ref}. Blocks: {names}. Correct the name, or add <<< @{ref}"


_VALUE_AT_KEYS = frozenset({"blocks", "content", "old_text", "new_text", "pattern", "goal", "script"})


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
                sys.exit(f"aaah: cannot set both {target} and {key}. Remove one of them")
            raw_ref = node.pop(key)
            if not isinstance(raw_ref, str):
                sys.exit(_no_block(raw_ref, blocks))
            ref = raw_ref[1:] if raw_ref.startswith("@") else raw_ref
            if ref not in blocks:
                sys.exit(_no_block(ref, blocks))
            node[target] = _Raw(blocks[ref])
        elif (
            key in _VALUE_AT_KEYS
            and isinstance(node[key], str)
            and node[key].startswith("@")
            and node[key][1:] in blocks
        ):
            node[key] = _Raw(blocks[node[key][1:]])
        else:
            _resolve_at_keys(node[key], blocks)


def _jsonl_parse_error(lineno: int, stripped: str, exc: json.JSONDecodeError) -> NoReturn:
    lo = max(0, exc.pos - 40)
    hi = min(len(stripped), exc.pos + 40)
    prefix = "..." if lo > 0 else ""
    suffix = "..." if hi < len(stripped) else ""
    sys.exit(
        f"aaah: invalid JSONL on line {lineno}: {exc}. {_JSONL_FIX}\n"
        f"  near: {prefix}{stripped[lo:hi]}{suffix}"
    )


_PRETTY_JSON_MAX_LINES = 200
_PRETTY_JSON_MAX_CHARS = 256 * 1024


def _parse_jsonl_multiline(
    lines: list[str],
    index: int,
    first_raw: str,
    start_line: int,
    first_exc: json.JSONDecodeError,
) -> tuple[dict[str, Any], int]:
    buf = [first_raw]
    total = len(first_raw)
    while index < len(lines):
        raw = lines[index]
        stripped = raw.strip()
        if stripped.startswith("<<< @"):
            sys.exit(
                f"aaah: invalid JSONL on line {start_line}: unterminated multi-line JSON object before raw block on line {index + 1}. Close it, or write it on one line\n"
                f"  near: {first_raw.strip()[:80]}"
            )
        index += 1
        buf.append(raw)
        total += len(raw)
        if len(buf) > _PRETTY_JSON_MAX_LINES or total > _PRETTY_JSON_MAX_CHARS:
            sys.exit(
                f"aaah: invalid JSONL on line {start_line}: multi-line JSON object exceeds {_PRETTY_JSON_MAX_LINES} lines or {_PRETTY_JSON_MAX_CHARS} bytes. Move long text to <<< @name\n"
                f"  near: {first_raw.strip()[:80]}"
            )
        text = "".join(buf)
        try:
            obj = json.loads(text)
        except json.JSONDecodeError as exc:
            if exc.msg == "Extra data":
                sys.exit(
                    f"aaah: invalid JSONL on line {start_line}: {exc}. {_JSONL_FIX}\n"
                    f"  near: {text.strip()[:120]}"
                )
            continue
        if not isinstance(obj, dict):
            sys.exit(f"aaah: invalid JSONL on line {start_line}: expected JSON object. {_OBJECT_FIX}")
        return obj, index
    sys.exit(
        f"aaah: invalid JSONL on line {start_line}: unterminated multi-line JSON object ({first_exc.msg}). Close it, or write it on one line\n"
        f"  near: {first_raw.strip()[:80]}"
    )


_TASK_LISTS = ("block", "rescue", "always", "tasks", "pre_tasks", "post_tasks", "handlers")
_CONDITIONS = ("when", "changed_when", "failed_when", "until")
_CONDITION_ARGS = {"assert": "that", "debug": "var"}
_CODE_ARGS = ("old_text", "new_text", "blocks", "pattern", "goal")


class _Raw(str):
    """The text of a raw block. It is never a template."""


def _names_read(text: str) -> set[str]:
    """Return the names that the `{{ }}` and `{% %}` parts of text read from outside."""
    import jinja2
    from jinja2 import nodes

    try:
        names = list(jinja2.Environment(autoescape=True).parse(text).find_all(nodes.Name))
    except jinja2.TemplateSyntaxError:
        return set()
    return {n.name for n in names if n.ctx == "load"} - {n.name for n in names if n.ctx != "load"}


def _own_names(task: dict[str, Any]) -> set[str]:
    """Return the variables that only this task, or the tasks in this block, can read."""
    names = set(task["vars"]) if isinstance(task.get("vars"), dict) else set()
    if any(key == "loop" or key.startswith("with_") for key in task):
        control = task.get("loop_control")
        control = control if isinstance(control, dict) else {}
        names |= {str(control.get("loop_var", "item")), "ansible_loop"}
        names |= {str(control[key]) for key in ("index_var",) if key in control}
    return names


def _new_names(task: dict[str, Any]) -> set[str]:
    """Return the variables that the next tasks can read."""
    names = {task["register"]} if isinstance(task.get("register"), str) else set()
    facts = task.get("set_fact") or task.get("ansible.builtin.set_fact")
    return names | (set(facts) if isinstance(facts, dict) else set())


class _JsonlStrings:
    """Say which strings of JSONL tasks Ansible evaluates. The others stay literal.

    It evaluates the conditions, and `{{ name }}` if name is a variable of the batch:
    code that only looks like a template is not changed. Ansible 2.19 and later
    evaluate only trusted strings. Older versions evaluate each string that is not
    marked as unsafe.
    """

    def __init__(self) -> None:
        from ansible.utils.unsafe_proxy import wrap_var  # type: ignore[import-untyped]

        self.trust: Any = str
        self.literal: Any = wrap_var
        # ansible-core 2.19+ only: read it at run time, so the type check passes on each version.
        trust = vars(importlib.import_module("ansible.template")).get("trust_as_template")
        if trust is not None:
            self.trust, self.literal = trust, str

    def tasks(self, tasks: Any, names: set[str]) -> set[str]:
        """Mark the strings of tasks. Return the variables that the tasks add."""
        added: set[str] = set()
        for task in tasks if isinstance(tasks, list) else ():
            if not isinstance(task, dict):
                continue
            new = _new_names(task)
            for key, value in task.items():
                scope = names | added | _own_names(task)
                if key in _TASK_LISTS:
                    added |= self.tasks(value, scope)
                elif key in _CONDITIONS:
                    task[key] = self.condition(value)
                else:
                    task[key] = self.action(key, value, scope)
            added |= new
        return added

    def condition(self, value: Any) -> Any:
        if isinstance(value, list):
            return [self.condition(item) for item in value]
        return self.trust(value) if isinstance(value, str) else value

    def action(self, key: str, value: Any, names: set[str]) -> Any:
        if not isinstance(value, dict) or key == "vars":
            return self.value(value, names)
        arg = _CONDITION_ARGS.get(key.removeprefix("ansible.builtin."))
        return {
            k: self.condition(v) if k == arg else self.value(v, set() if k in _CODE_ARGS else names)
            for k, v in value.items()
        }

    def value(self, value: Any, names: set[str]) -> Any:
        if isinstance(value, dict):
            return {key: self.value(item, names) for key, item in value.items()}
        if isinstance(value, list):
            return [self.value(item, names) for item in value]
        if not isinstance(value, str):
            return value
        if (
            names
            and ("{{" in value or "{%" in value)
            and not isinstance(value, _Raw)
            and not _needs_literal_copy(value, True)
            and _names_read(value) & names
        ):
            return self.trust(value)
        return self.literal(str(value))


def _parse_jsonl(source: str) -> list[dict[str, Any]]:
    """Parse newline-delimited JSON objects and optional <<< @name raw blocks."""
    items: list[dict[str, Any]] = []
    blocks: dict[str, str] = {}
    block_name: str | None = None
    block_start = 0
    block_buf: list[str] = []
    lines = source.splitlines(keepends=True)
    index = 0
    while index < len(lines):
        lineno = index + 1
        raw = lines[index]
        index += 1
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
                sys.exit(
                    f"aaah: invalid block name on line {lineno}: {stripped!r}. "
                    "Use letters, digits, _, . and -"
                )
            if name in blocks:
                sys.exit(f"aaah: duplicate block @{name} on line {lineno}. Use another name")
            block_name = name
            block_start = lineno
            block_buf = []
            continue
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError as exc:
            if stripped.startswith("{") and exc.msg != "Extra data":
                obj, index = _parse_jsonl_multiline(lines, index, raw, lineno, exc)
            else:
                _jsonl_parse_error(lineno, stripped, exc)
        if not isinstance(obj, dict):
            sys.exit(f"aaah: invalid JSONL on line {lineno}: expected JSON object. {_OBJECT_FIX}")
        items.append(obj)
    if block_name is not None:
        sys.exit(
            f"aaah: unclosed block @{block_name} (started on line {block_start}). "
            f"End it with >>> @{block_name}"
        )
    _resolve_at_keys(items, blocks)
    return items


def _jsonl_tasks(source: str, loader: Any, has_cli_vars: bool) -> list[dict[str, Any]]:
    """Parse JSONL for Ansible. Its tasks can also read the `-e` variables."""
    tasks = _parse_jsonl(source)
    names: set[str] = set()
    if has_cli_vars:
        from ansible.utils.vars import load_extra_vars  # type: ignore[import-untyped]

        names = set(load_extra_vars(loader))
    _JsonlStrings().tasks(tasks, names)
    return tasks


def _state_paths() -> tuple[Path, Path]:
    from aaah.fast import state_dir

    base = state_dir()
    return base / "last.jsonl", base / "last.meta.json"


_LARGE_RETRY_BYTES = 4000
_MAX_FAILED_SAVES = 20


def _prune_failed_saves(base: Path) -> None:
    saved = sorted(base.glob("failed-*.jsonl"))
    for old in saved[:-_MAX_FAILED_SAVES]:
        old.unlink(missing_ok=True)
        old.with_suffix(".meta.json").unlink(missing_ok=True)


def _save_failed_run(
    source: str,
    meta_tmp: Path,
    *,
    verify: bool,
    extra_args: list[str],
    run_id: str = "",
) -> None:
    last_file, last_meta = _state_paths()
    last_file.parent.mkdir(parents=True, exist_ok=True)
    last_file.write_text(source, encoding="utf-8")
    meta: dict[str, Any] = {"verify": verify, "args": extra_args}
    if meta_tmp.is_file():
        with contextlib.suppress(json.JSONDecodeError):
            meta.update(json.loads(meta_tmp.read_text(encoding="utf-8")))
    meta_json = json.dumps(meta)
    last_meta.write_text(meta_json, encoding="utf-8")
    saved_file = last_file
    if run_id:
        saved_file = last_file.parent / f"failed-{run_id}.jsonl"
        saved_file.write_text(source, encoding="utf-8")
        saved_file.with_suffix(".meta.json").write_text(meta_json, encoding="utf-8")
        _prune_failed_saves(last_file.parent)
    ft = int(meta.get("failed_task") or 0)
    if meta.get("failed_action") == "aider_edit":
        total = _count_jsonl_tasks(source)
        if total > ft:
            rest = f"t{ft + 1}" if total == ft + 1 else f"t{ft + 1} to t{total}"
            print(
                f"> {rest} did not run; saved {saved_file} (failed at t{ft}); "
                f"fix {saved_file} with text_replace and run "
                f"'aaah --retry --from-failed {saved_file}' (or send them again)",
                file=sys.stderr,
            )
        elif len(source.encode("utf-8", "surrogateescape")) >= _LARGE_RETRY_BYTES:
            kb = max(1, len(source.encode("utf-8", "surrogateescape")) // 1024)
            print(
                f"> saved {saved_file} ({kb} KB); fix {saved_file} with text_replace "
                f"and run 'aaah --retry {saved_file}'",
                file=sys.stderr,
            )
        return
    if ft > 0:
        print(
            f"> saved {saved_file} (failed at t{ft}); fix {saved_file} with aaah and run "
            f"'aaah --retry --from-failed {saved_file}' (or 'aaah --retry {saved_file}')",
            file=sys.stderr,
        )
    else:
        print(
            f"> saved {saved_file}; fix {saved_file} with aaah and run 'aaah --retry {saved_file}'",
            file=sys.stderr,
        )


def _count_jsonl_tasks(source: str) -> int:
    lead = source.lstrip()
    if not lead.startswith(("{", "<<< @")):
        return 0
    with contextlib.suppress(SystemExit, ValueError):
        return len(_parse_jsonl(source))
    return 0


def _clear_failed_run() -> None:
    last_file, last_meta = _state_paths()
    last_file.unlink(missing_ok=True)
    last_file.with_suffix(".yml").unlink(missing_ok=True)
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

    from aaah.records import RUN_ID_ENV, end_run, new_run_id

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
                ds: Any = as_playbook(_jsonl_tasks(source, self, has_cli_vars))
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
        parser = cli.parser
        if parser is None:
            return False
        for action in parser._actions:
            if action.dest == "args":
                action.nargs = "*"
        try:
            opts, _ = parser.parse_known_args(args)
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

        retry_target: Path | None = None
        if opts["retry"]:
            last_file, last_meta = _state_paths()
            raw_retry = opts["retry_file"]
            if raw_retry is None:
                for pos, cand in enumerate(args):
                    if not cand.startswith("-") and cand.endswith((".jsonl", ".yml", ".yaml")) and Path(cand).is_file():
                        raw_retry = args.pop(pos)
                        break
            if raw_retry is not None:
                last_file = Path(raw_retry)
                cand_meta = last_file.with_suffix(".meta.json")
                last_meta = cand_meta if cand_meta.is_file() else last_meta
                retry_target = last_file
            elif not last_file.is_file() and last_file.with_suffix(".yml").is_file():
                last_file = last_file.with_suffix(".yml")
            if not last_file.is_file():
                sys.exit(f"aaah --retry: no saved failed batch ({last_file}). Send the tasks again")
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
            stdin_source = last_file.read_text(encoding="utf-8")
            trigger = str(last_file.resolve())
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
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", suffix=".yml", delete=False
            ) as tmp_f:
                tmp_f.write(_build_init_tasks(*_init_choice(opts["init_lang"])))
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
                sys.exit("aaah: no tasks on stdin. Send JSONL tasks on stdin")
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
        # The check pass is a new process: it finds the records of this run by its ID.
        cur_run_id = new_run_id()
        os.environ[RUN_ID_ENV] = cur_run_id

        do_verify = verify and "--check" not in args and "-C" not in args
        rc = _run_cli(args, fork=do_verify)
        if rc != 0:
            if use_stdin and stdin_source is not None:
                _save_failed_run(
                    stdin_source, meta_tmp, verify=verify, extra_args=orig_args, run_id=cur_run_id
                )
            raise SystemExit(rc)
        if do_verify:
            os.environ["AP_FAIL_ON_CHANGE"] = "1"
            try:
                rc2 = _run_cli(["--check", *args], fork=True)
            finally:
                os.environ.pop("AP_FAIL_ON_CHANGE", None)
            if rc2 != 0:
                if use_stdin and stdin_source is not None:
                    _save_failed_run(
                        stdin_source,
                        meta_tmp,
                        verify=verify,
                        extra_args=orig_args,
                        run_id=cur_run_id,
                    )
                raise SystemExit(rc2)
        last_file, _ = _state_paths()
        state_root = str(last_file.parent)
        state_root_res = str(last_file.parent.resolve())
        edited_saved = (
            not opts["retry"]
            and stdin_source is not None
            and (state_root in stdin_source or state_root_res in stdin_source)
        )
        if retry_target is not None and retry_target.name.startswith("failed-"):
            retry_target.unlink(missing_ok=True)
            retry_target.with_suffix(".meta.json").unlink(missing_ok=True)
        if use_stdin and not edited_saved:
            _clear_failed_run()
    finally:
        os.environ.pop("AAAH_META_FILE", None)
        if run_id := os.environ.pop(RUN_ID_ENV, None):
            end_run(run_id)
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
