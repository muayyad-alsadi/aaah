# `aaah`: act with Ansible tasks (Python)

**Make all file creates, edits, Python refactors, and deletes through
`aaah <<'YML'`.** Install with `pip3 install aaah` (Python roles are included
by default). Plan related edits, creates, deletes, refactors, and asserts
into one idempotent Ansible task list instead of a chain of single-file
round trips. Run `aaah --roles` to list all available roles.

## Run, validate, and verify

- **Fast path vs full Ansible:** `aaah <<'YML'` accepts a bare YAML task list
  on stdin. Pure `text_replace`, literal `copy`, and `file`
  (`absent`/`directory`) batches run in pure Python (~25 ms) with no new
  syntax. Any batch with `include_role`, `lineinfile`, `blockinfile`,
  `replace`, `when`, `register`, or `--verify` runs through `ansible-core`
  automatically.
- **Plain run vs `--verify`:** use `aaah <<'YML'` for pure `copy`,
  `text_replace`, and `file` batches. Use `aaah --verify <<'YML'` when a
  batch includes `lineinfile`, `blockinfile`, `replace`, or AST refactors
  (`--verify` reruns `--check` in the same process, auto-skipping `assert`
  and unregistered read-only `changed_when: false` `command`/`shell` tasks,
  and fails with exit 2 if anything still changes).
- **Auto-validation:** `.py` (in-process `compile`), `.json`, `.yml`, and
  `.go` (`gofmt -e`) validate automatically before atomic write. Pass
  `validate: false` to opt out, or `validate: '<cmd> %s'` for custom checks.
- **Per-file atomic commits & retry safety:** `text_replace` commits each
  file atomically as its edits pass so a 1-edit miss in file 3 does not
  discard files 1–2; on failure it prints which files committed plus an
  indent-shift or closest-window unified diff so you only retry the failed
  edit. Pass `atomic: true` for all-or-nothing cross-file batches.
- **In-flight import cleanup:** pass `autofix: true` on `text_replace` or
  `copy` to run `ruff check --select F401,I --fix` before atomic swap.
- **Quote the tag:** always use `<<'YML'` so the shell does not expand `$` or
  backticks.
- **Flags:** `--check --diff` (preview), `-e k=v` (vars), `--cleanup "$d"`
  (deletes temp dir `$d` when done), `--roles` (list roles), `aaah undo`
  (reverts last batch from `.aaah/undo/`), or `aaah site.yml`.
- **Safe deletes:** use `file: {path: P, state: absent}`, never `rm -rf`.

## Bundled roles

- `text_replace`: Replace literal text byte for byte (inline or from files);
  fails on 0 or 2+ matches. Vars: `edits`, `validate`?, `autofix`?, `atomic`?.
- `py_refactor`: Refactor Python code across the project with `rope`.
  Vars: `docs`?, `lines`?, `op`, `params`?, `path`, `root`?, `symbol`?, `to`?.
- `py_restructure`: Rewrite Python code patterns across the project with
  `rope`. Vars: `args`?, `goal`, `imports`?, `paths`?, `pattern`, `root`?.

Project-specific roles under `.agents/roles/` are discovered automatically.

## Recipes

### 1. Literal edits (`text_replace`)

Use `- text_replace:` directly (in-process). It treats `old_text` and
`new_text` as literal strings without requiring `!unsafe`, auto-validates
`.py`/`.json`/`.yml`/`.go`, and reports `ok` when the new text is already
present.

- **Counting indentation with `!unsafe |2`:** `|2` strips 2 spaces past the
  parent key (`old_text:`). Add the code's own leading spaces on top of that
  (`key_col + 2 + code_indent`). For large deeply-indented blocks, write
  exact bytes to `$d/1.old` and `$d/1.new`, pass `old`/`new`, and add
  `--cleanup "$d"`.

```bash
aaah <<'YML'
- text_replace:
    autofix: true
    edits:
      - path: pkg/cli.py
        old_text: !unsafe |2
            return err
        new_text: !unsafe |2
            return f"build: {err}"
      - path: README.md
        old_text: !unsafe "## Draft\n"
        new_text: ""
YML
```

### 2. Python refactors (`py_refactor`, `py_restructure`)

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

### 3. Built-in modules and Jinja2 escaping

| Module | Use for |
| --- | --- |
| `copy` | New file (`force: false`, `content: !unsafe \|2`, auto-validated) |
| `lineinfile` | Single key/line (`regexp:` + `line:`, or `search_string:`) |
| `blockinfile` | Managed block (`marker: "{mark}"`, `marker_begin:`, `marker_end:`) |
| `replace` | Regex across all matches (escape literals with `regex_escape`) |
| `file` | `state: directory\|absent\|link\|touch` |

When mixing Ansible vars with literal `{{ }}`, do not use `!unsafe`; wrap the
literal part in `{% raw %}...{% endraw %}`:

```bash
aaah --verify -e "port=8080" <<'YML'
- lineinfile:
    path: config.tmpl
    search_string: !unsafe 'host={{ .Host }}'
    line: "host={% raw %}{{ .Host }}{% endraw %}:{{ port }}"
- replace:
    path: pkg/example.py
    regexp: '{{ old | regex_escape }}'
    replace: '{{ new.replace("\\", "\\\\") }}'
  vars:
    old: !unsafe 'fmt = "a\\nb"'
    new: !unsafe 'fmt = "a\\r\\nb"'
YML
```
