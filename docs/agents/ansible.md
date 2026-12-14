# `aaah` Reference (Python)

`aaah` runs idempotent Ansible task lists for authoring code edits, creates,
refactors, and deletes (`pip3 install aaah`). Run `aaah --roles` to list all
bundled and project-local roles (`.agents/roles/`).

## `aaah`-Specific Behavior

- **Bare task list on stdin:** pipe a bare YAML task list (`aaah <<'YML'`;
  quote `YML` so bash does not expand `$` or backticks). Full playbooks
  (`aaah site.yml`) also work.
- **Automatic idempotency check:** every run applies, then reruns `--check`
  in the same warm process and exits 2 if any task still changes. Pass
  `--no-verify` (or `AAAH_NO_VERIFY=1`) to opt out.
- **Token-minimal output:** clean runs emit one explicit line
  (`changed N, ok N, skipped 0, failed 0`). Failures, skips, warnings,
  `debug`, `--check`, `--diff`, or `AAAH_VERBOSE=1` expand the full task log.
- **Auto-validation:** `copy` and `text_replace` validate `.py`, `.go`,
  `.json`, and `.yml` before atomic write. Pass `validate: false` to opt out,
  or `validate: '<cmd> %s'` for a custom check.
- **Failure recovery:** failed stdin batches save outside the repo, under
  `$XDG_STATE_HOME/aaah/<cwd-hash>/`. Fix the failed edit and run
  `aaah --retry` (or `aaah --retry --from-failed` / `--from N`).
  `text_replace` commits per file by default (`atomic: true` for
  all-or-nothing) and prints indent-shift or closest-window diffs.
- **Undo & imports:** `autofix: true` on `text_replace` runs `ruff` import
  cleanup before atomic swap. `aaah undo [--list]` reverts the last
  `text_replace` batch from the same state directory.
- **Flags:** `--no-verify`, `--retry`, `--from-failed`, `--from N`,
  `--check`, `--diff`, `-e k=v`, `--cleanup "$d"`, `--roles`, `aaah undo`.

## Bundled Roles

- `text_replace`: literal byte-for-byte edits; fails on 0 or 2+ matches.
  Vars: `edits`, `validate`?, `autofix`?, `atomic`?.
- `py_refactor`: project-wide Python AST refactor with `rope`.
  Vars: `op`, `path`, `symbol`?, `to`?, `lines`?, `params`?, `docs`?, `root`?.
- `py_restructure`: project-wide Python pattern rewrite with `rope`.
  Vars: `pattern`, `goal`, `paths`?, `args`?, `imports`?, `root`?.

## Recipes

### 1. Literal edits (`text_replace`)

`old_text` and `new_text` are auto-unsafe (literal without `!unsafe`).
`new_text: ""` deletes. For deeply indented blocks, pass `old`/`new` files
with `--cleanup "$d"`.

```bash
aaah <<'YML'
- text_replace:
    autofix: true
    edits:
      - path: pkg/cli.py
        old_text: |2
            return err
        new_text: |2
            return f"build: {err}"
      - path: README.md
        old_text: "## Draft\n"
        new_text: ""
YML
```

### 2. Python AST refactors (`py_refactor`, `py_restructure`)

Symbols accept `func`, `Class`, `Class.method`, `func:var`, or
`Class.method:var`.

```bash
aaah <<'YML'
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

### 3. YAML indentation & Jinja2 escaping

- `|2` strips 2 spaces past its key (`key_col + 2 + code_indent`).
- Pure literal `{{ }}` in `copy`/`lineinfile`/`blockinfile`: wrap with
  `!unsafe`. Mixing Ansible vars with literal `{{ }}`: use `{% raw %}...{% endraw %}`.
- Literal `replace`: `{{ old | regex_escape }}` and doubled backslashes.

```bash
aaah -e "port=8080" <<'YML'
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
