# `aaah`: act with Ansible tasks (Python)

**Make all file creates, edits, Python refactors, and deletes through
`aaah`.** Install with `pip3 install aaah` (Python roles are included by
default). Run `aaah --roles` to list all available roles.

## Fast single-file commands (~25 ms)

For single-file work, use the compact CLI (zero YAML indentation tax,
auto-validated, undo-recorded):

```bash
# Edit one file with delimited blocks (+ optional --fix-imports, --diff, --check)
aaah edit pkg/cli.py --fix-imports <<'PATCH'
<<<OLD
return err
===
return f"build: {err}"
>>>
PATCH

# Atomic write (auto-validates .py/.json/.yml/.go; --no-validate to opt out)
aaah write pkg/notes.py <<'EOF'
PORT = 8080
EOF

# Safe delete inside cwd, and undo ring (.aaah/undo/)
aaah rm tmp/old.txt
aaah undo --list
aaah undo
```

## Multi-file batches, validation, and `--verify`

- **Fast path vs full Ansible:** `aaah <<'YML'` runs pure `text_replace`,
  literal `copy`, and `file` (`absent`/`directory`) batches in pure Python
  (~25 ms). Any batch with `include_role`, `lineinfile`, `blockinfile`,
  `replace`, `when`, `register`, or `--verify` runs through `ansible-core`
  automatically.
- **Auto-validation:** `.py` (in-process `compile`), `.json`, `.yml`, and
  `.go` (`gofmt -e`) validate automatically before atomic write. Pass
  `validate: false` to opt out, or `validate: '<cmd> %s'` for custom checks.
- **Per-file atomic commits:** `text_replace` commits each file atomically as
  its edits pass so a 1-edit miss in file 3 does not discard files 1–2, and
  prints a closest-window unified diff on 0-match failures. Pass
  `atomic: true` for all-or-nothing cross-file batches.
- **Auto-unsafe:** `old_text` and `new_text` inside `text_replace` are
  treated as literal strings automatically—no `!unsafe` needed even for
  `{{ ... }}`.
- **In-flight import cleanup:** pass `autofix: true` (or `--fix-imports` on
  `aaah edit`/`write`) to run `ruff check --select F401,I --fix` on `.py`
  files before atomic swap.
- **Diffs:** pass `--diff` or set `AAAH_DIFF=1` for capped unified diffs.
- **`--verify`:** use `aaah --verify <<'YML'` for `lineinfile`, `blockinfile`,
  `replace`, or AST refactors (`--verify` reruns `--check` and fails if
  anything still changes).

## Bundled roles

- `text_replace`: Replace literal text byte for byte (inline or from files);
  fails on 0 or 2+ matches. Vars: `edits`, `validate`?, `autofix`?, `atomic`?.
- `py_refactor`: Refactor Python code across the project with `rope`.
  Vars: `docs`?, `lines`?, `op`, `params`?, `path`, `root`?, `symbol`?, `to`?.
- `py_restructure`: Rewrite Python code patterns across the project with
  `rope`. Vars: `args`?, `goal`, `imports`?, `paths`?, `pattern`, `root`?.

Project-specific roles under `.agents/roles/` are discovered automatically.

## Python refactors (`py_refactor`, `py_restructure`)

Both roles use `rope`, update callers and imports, support `--check`, and
report `Changed 0` on a second run. Pass symbol names: `func`, `Class`,
`Class.method`, `func:var`, or `Class.method:var`.

```bash
aaah --verify <<'YML'
- include_role: {name: py_refactor}
  vars: {op: rename, path: pkg/cli.py, symbol: 'run_build:out', to: out_path, docs: true}
- include_role: {name: py_refactor}
  vars: {op: move, path: pkg/cli.py, symbol: find_jar, to: pkg/jars.py}
- include_role: {name: py_refactor}
  vars:
    op: signature
    path: pkg/cli.py
    symbol: run_build
    params: {add: [{name: verbose, default: 'False'}], remove: [unused]}
- include_role: {name: py_refactor}
  vars: {op: extract, path: pkg/cli.py, lines: '40-55', to: sign_pkg}
- include_role: {name: py_refactor}
  vars: {op: inline, path: pkg/cli.py, symbol: tiny_wrapper}
- include_role: {name: py_refactor}
  vars: {op: imports, path: pkg/cli.py, to: expand_stars}
- include_role: {name: py_restructure}
  vars: {pattern: 'legacy_add(${a}, ${b})', goal: '(${a} + ${b})', paths: [pkg/cli.py]}
YML
```

## Built-in Ansible modules (secondary)

| Module | Use for |
| --- | --- |
| `copy` | New file (`force: false`, `content:`, auto-validated) |
| `lineinfile` | Single key/line (`regexp:` + `line:`, or `search_string:`) |
| `blockinfile` | Managed block (`marker: "{mark}"`, `marker_begin:`, `marker_end:`) |
| `replace` | Regex across all matches (escape literals with `regex_escape`) |
| `file` | `state: directory\|absent\|link\|touch` |
