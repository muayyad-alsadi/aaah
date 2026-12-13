# `aaah`: act with Ansible tasks (Python)

**Make all file creates, edits, Python refactors, and deletes through
`aaah <<'YML'`.** Install with `pip3 install aaah` (Python roles are included
by default). Use `- text_replace:` for literal edits and
`py_refactor` / `py_restructure` for Python refactors.

See `AGENTS.md` for the repo rules and run `aaah --roles` to list all
available roles.

## Run, validate, and verify

- **Plain run vs `--verify`:** use `aaah <<'YML'` for pure `copy`,
  `text_replace`, and `file` batches (atomic `count == 1` + `validate:`
  already guards them). Use `aaah --verify <<'YML'` when a batch includes
  `lineinfile`, `blockinfile`, `replace`, or AST refactors (`--verify` reruns
  `--check` in the same process, automatically skipping `assert` and
  read-only `changed_when: false` `command`/`shell` tasks, and fails with
  exit 2 if anything still changes).
- **Quote the tag:** always use `<<'YML'` so the shell does not expand `$` or
  backticks.
- **Flags:** `--check --diff` (preview), `-e k=v` (vars), `--cleanup "$d"`
  (deletes temp dir `$d` when done), `--roles` (list roles), or
  `aaah site.yml`.
- **Safe deletes:** use `file: {path: P, state: absent}`, never `rm -rf`.
- **Always validate Python files:** pass
  `validate: 'python3 -m py_compile %s'` on `.py` `copy` and `text_replace`
  tasks (and `python3 -m json.tool %s` / `xmllint --noout %s` for JSON/XML).
  Failed validation rolls back before touching the target file.

## Bundled roles

- `text_replace`: Replace literal text byte for byte (inline or from files);
  fails on 0 or 2+ matches. Vars: `edits`, `validate`?.
- `py_refactor`: Refactor Python code across the project with `rope`.
  Vars: `docs`?, `lines`?, `op`, `params`?, `path`, `root`?, `symbol`?, `to`?.
- `py_restructure`: Rewrite Python code patterns across the project with
  `rope`. Vars: `args`?, `goal`, `imports`?, `paths`?, `pattern`, `root`?.

Project-specific roles placed under `.agents/roles/` are also discovered
automatically by `aaah`.

## Recipes

### 1. Literal edits (`text_replace`)

Use the direct `- text_replace:` action (in-process; skips role and
subprocess overhead). It runs edits in one atomic batch, validates modified
files before replacing them when `validate:` is set, and reports `Changed 0`
when the new text is already present (otherwise failing loudly on 0 or 2+
matches).

```bash
aaah <<'YML'
- text_replace:
    validate: 'python3 -m py_compile %s'
    edits:
      - path: pkg/cli.py
        old_text: !unsafe 'return err'
        new_text: !unsafe 'return f"build: {err}"'
      - path: README.md
        old_text: !unsafe "## Draft\n"
        new_text: ""
YML
```

### 2. Python refactors (`py_refactor`, `py_restructure`)

Both roles use `rope`, update all callers and imports, support `--check`, and
report `Changed 0` on a second run. Pass symbol names, not offsets: `func`,
`Class`, `Class.method`, `func:var`, or `Class.method:var`.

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

### 3. Built-in modules and escaping (secondary)

| Module | Use for |
| --- | --- |
| `copy` | New file (`force: false`, `content: !unsafe \|2`, `validate:`) |
| `lineinfile` | Single key/line (`regexp:` + `line:`, or `search_string:` for literal) |
| `blockinfile` | Managed block (`marker: '<!-- {mark} ap: NAME -->'`, `insertafter:`) |
| `replace` | Regex across all matches (needs `regex_escape` for literal text) |
| `file` | `state: directory\|absent\|link\|touch` |

When mixing Ansible vars with literal `{{ }}`, do not use `!unsafe`; use
`{% raw %}...{% endraw %}`:

```bash
aaah --verify -e "port=8080" <<'YML'
- lineinfile:
    path: config.tmpl
    search_string: !unsafe 'host={{ .Host }}'
    line: "host={% raw %}{{ .Host }}{% endraw %}:{{ port }}"
YML
```
