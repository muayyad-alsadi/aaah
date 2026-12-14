# `aaah` Reference (Go)

`aaah` runs idempotent Ansible task lists for authoring code edits, creates,
refactors, and deletes (`pip3 install 'aaah[golang]'`; requires `go` and `gofmt`
on `PATH`). Run `aaah --roles` to list all bundled and local roles (`.agents/roles/`).

## `aaah`-Specific Behavior

- **Bare YAML or JSONL on stdin:** pipe `- ...` YAML tasks (`aaah <<'YML'`) or
  one JSON object per line (`aaah <<'JSONL'` / `--jsonl`). Full playbooks also work.
- **Direct fast actions:** use `text_replace`, `copy`, `file`, `go_move`,
  `go_refactor`, and `go_restructure` directly (`include_role` also works).
  Prefer `text_replace` over `blockinfile` unless comment markers are wanted.
- **Automatic idempotency check:** every run applies, then reruns `--check`
  and exits 2 if any task still changes (`--no-verify` or `AAAH_NO_VERIFY=1` to opt out).
- **Token-minimal output:** clean runs print one line (`changed N, ok N, skipped 0, failed 0`).
- **Auto-validation & auto-mkdir:** `copy` creates missing parent directories and
  keeps literal `{{ }}` / `${{ }}` untouched unless Ansible vars are in scope.
  Both `copy` and `text_replace` validate `.go` (`gofmt -e`), `.py`, `.json`,
  `.yml`, `.xml`, `.svg`, and `.ini` before atomic write (`validate: false` to opt out).
- **External state & recovery:** failed stdin batches and `text_replace`/`copy`
  undo snapshots stay outside the repo (`aaah --retry [--from-failed]`, `aaah undo [--list]`).

## Bundled Roles

- `text_replace`: literal byte-for-byte edits; fails on 0 or 2+ matches.
  Vars: `edits`, `validate`?, `autofix`?, `atomic`?.
- `go_move`: move one Go function or method across files (auto-creates `go_dest`
  with source package and moves needed imports). Vars: `go_src`, `go_dest`, `go_func`.
- `go_refactor`: module-wide Go AST refactor with `gopls` and `go fix`.
  Vars: `op`, `path`, `symbol`?, `to`?, `lines`?, `expr`?, `root`?.
- `go_restructure`: rewrite Go code patterns with `gofmt -r` or `rsc.io/rf`.
  Vars: `pattern`?, `goal`?, `paths`?, `script`?, `root`?.

## Recipes

### 1. Literal edits & file creation (`text_replace`, `copy`, `file`)

```bash
aaah <<'YML'
- copy:
    dest: docs/status.html
    content: "<title>{{ .Title }}</title>\n"
- text_replace:
    autofix: true
    edits:
      - path: cmd/app/main.go
        old_text: "\treturn err\n"
        new_text: "\treturn fmt.Errorf(\"open: %w\", err)\n"
      - path: README.md
        old_text: "## Draft\n"
        new_text: ""
- file:
    path: old/notes.txt
    state: absent
YML
```

### 2. Go AST refactors (`go_move`, `go_refactor`, `go_restructure`)

Symbols accept `Func`, `Type`, `Type.Method`, `Type.Field`, `Func:var`, or
`Type.Method:var`.

```bash
aaah <<'YML'
- go_move: {go_src: internal/local/file.go, go_dest: internal/local/file_linux.go, go_func: copyLoop}
- go_refactor: {op: rename, path: internal/local/file.go, symbol: 'Tree.WriteAt', to: writeAt}
- go_refactor: {op: extract, path: internal/local/file.go, lines: '40-55', to: openNoFollow}
- go_refactor: {op: imports, path: internal/local/file.go}
- go_refactor: {op: modernize, path: './internal/local'}
- go_restructure: {pattern: 'interface{}', goal: any, paths: [internal/local]}
YML
```

### 3. Mixing Ansible variables with literal braces

When using `-e` or task `vars`, wrap literal `{{ }}` in `!unsafe` or
`{% raw %}...{% endraw %}`. Literal `replace` needs `{{ old | regex_escape }}`
and doubled backslashes.
