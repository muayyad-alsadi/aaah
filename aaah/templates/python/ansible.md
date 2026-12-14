# `aaah` Reference (Python)

`aaah` runs idempotent Ansible task lists for authoring code edits, creates,
refactors, and deletes (`pip3 install aaah`). Run `aaah --roles` to list all
bundled and project-local roles (`.agents/roles/`).

## `aaah`-Specific Behavior

- **Bare YAML or JSONL on stdin:** pipe `- ...` YAML tasks (`aaah <<'YML'`) or
  one JSON object per line (`aaah <<'JSONL'` / `--jsonl`). Full playbooks also work.
- **Direct fast actions:** use `text_replace`, `copy`, `file`, `py_refactor`,
  and `py_restructure` directly (`include_role` also works). Prefer
  `text_replace` over `blockinfile` unless comment markers are wanted.
- **Automatic idempotency check:** every run applies, then reruns `--check`
  and exits 2 if any task still changes (`--no-verify` or `AAAH_NO_VERIFY=1` to opt out).
- **Token-minimal output:** clean runs print one line (`changed N, ok N, skipped 0, failed 0`).
- **Auto-validation & auto-mkdir:** `copy` creates missing parent directories and
  keeps literal `{{ }}` / `${{ }}` untouched unless Ansible vars are in scope.
  Both `copy` and `text_replace` validate `.py`, `.go`, `.json`, `.yml`,
  `.xml`, `.svg`, and `.ini` before atomic write (`validate: false` to opt out).
- **External state & recovery:** failed stdin batches and `text_replace`/`copy`
  undo snapshots stay outside the repo (`aaah --retry [--from-failed]`, `aaah undo [--list]`).

## Bundled Roles

- `text_replace`: literal byte-for-byte edits; fails on 0 or 2+ matches.
  Vars: `edits`, `validate`?, `autofix`?, `atomic`?.
- `py_refactor`: project-wide Python AST refactor with `rope` (`op: move`
  auto-creates missing target files/folders).
  Vars: `op`, `path`, `symbol`?, `to`?, `lines`?, `params`?, `docs`?, `root`?.
- `py_restructure`: project-wide Python pattern rewrite with `rope`.
  Vars: `pattern`, `goal`, `paths`?, `args`?, `imports`?, `root`?.

## Recipes

### 1. Literal edits & file creation (`text_replace`, `copy`, `file`)

```bash
aaah <<'YML'
- copy:
    dest: docs/page.html
    content: "<title>{{ title }}</title>\n"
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
- file:
    path: old/notes.txt
    state: absent
YML
```

### 2. Python AST refactors (`py_refactor`, `py_restructure`)

Symbols accept `func`, `Class`, `Class.method`, `func:var`, or
`Class.method:var`.

```bash
aaah <<'YML'
- py_refactor: {op: rename, path: pkg/cli.py, symbol: 'run_build:out', to: out_path, docs: true}
- py_refactor: {op: move, path: pkg/cli.py, symbol: find_jar, to: pkg/jars.py}
- py_refactor: {op: signature, path: pkg/cli.py, symbol: run_build, params: {add: [{name: verbose, default: 'False'}], remove: [unused]}}
- py_refactor: {op: extract, path: pkg/cli.py, lines: '40-55', to: sign_pkg}
- py_refactor: {op: inline, path: pkg/cli.py, symbol: tiny_wrapper}
- py_refactor: {op: imports, path: pkg/cli.py, to: expand_stars}
- py_restructure: {pattern: 'legacy_add(${a}, ${b})', goal: '(${a} + ${b})', paths: [pkg/cli.py]}
YML
```

### 3. Mixing Ansible variables with literal braces

When using `-e` or task `vars`, wrap literal `{{ }}` in `!unsafe` or
`{% raw %}...{% endraw %}`. Literal `replace` needs `{{ old | regex_escape }}`
and doubled backslashes.
