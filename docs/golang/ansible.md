# `aaah` Reference (Go)

`aaah` runs idempotent Ansible task lists for authoring code edits, creates,
refactors, and deletes (`pip3 install 'aaah[golang]'`; requires `go` and
`gofmt` on `PATH`). Run `aaah --roles` to list all bundled and project-local
roles (`.agents/roles/`).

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
- **Auto-validation:** `copy` and `text_replace` validate `.go` (`gofmt -e`),
  `.py`, `.json`, and `.yml` before atomic write. Pass `validate: false` to
  opt out, or `validate: '<cmd> %s'` for a custom check.
- **Failure recovery:** failed stdin batches save to `.aaah/last.yml`. Fix
  the failed edit and run `aaah --retry` (or `aaah --retry --from-failed` /
  `--from N`). `text_replace` commits per file by default (`atomic: true` for
  all-or-nothing) and prints indent-shift or closest-window diffs.
- **Undo & imports:** `autofix: true` on `text_replace` runs `goimports -w`
  (or `gofmt -w`) before atomic swap. `aaah undo [--list]` reverts the last
  `text_replace` batch from `.aaah/undo/`.
- **Flags:** `--no-verify`, `--retry`, `--from-failed`, `--from N`,
  `--check`, `--diff`, `-e k=v`, `--cleanup "$d"`, `--roles`, `aaah undo`.

## Bundled Roles

- `text_replace`: literal byte-for-byte edits; fails on 0 or 2+ matches.
  Vars: `edits`, `validate`?, `autofix`?, `atomic`?.
- `go_move`: move one Go function or method to another file.
  Vars: `go_src`, `go_dest`, `go_func`.
- `go_refactor`: module-wide Go AST refactor with `gopls` and `go fix`.
  Vars: `op`, `path`, `symbol`?, `to`?, `lines`?, `expr`?, `root`?.
- `go_restructure`: rewrite Go code patterns with `gofmt -r` or `rsc.io/rf`.
  Vars: `pattern`?, `goal`?, `paths`?, `script`?, `root`?.

## Recipes

### 1. Literal Go edits (`text_replace`)

`old_text` and `new_text` are auto-unsafe (literal without `!unsafe`).
`new_text: ""` deletes. For deeply indented blocks, pass `old`/`new` files
with `--cleanup "$d"`.

```bash
aaah <<'YML'
- text_replace:
    autofix: true
    edits:
      - path: cmd/app/main.go
        old_text: "\treturn err\n"
        new_text: "\treturn fmt.Errorf(\"open: %w\", err)\n"
      - path: cmd/app/main.go
        old_text: "\t// old note\n"
        new_text: ""
YML
```

### 2. Go AST refactors (`go_move`, `go_refactor`, `go_restructure`)

Symbols accept `Func`, `Type`, `Type.Method`, `Type.Field`, `Func:var`, or
`Type.Method:var`.

```bash
aaah <<'YML'
- include_role: {name: go_move}
  vars: {go_src: internal/local/file.go, go_dest: internal/local/file_linux.go, go_func: copyLoop}
- include_role: {name: go_refactor}
  vars: {op: rename, path: internal/local/file.go, symbol: 'Tree.WriteAt', to: writeAt}
- include_role: {name: go_refactor}
  vars: {op: extract, path: internal/local/file.go, lines: '40-55', to: openNoFollow}
- include_role: {name: go_refactor}
  vars: {op: imports, path: internal/local/file.go}
- include_role: {name: go_refactor}
  vars: {op: modernize, path: './internal/local'}
- include_role: {name: go_restructure}
  vars: {pattern: !unsafe 'interface{}', goal: any, paths: [internal/local]}
YML
```

### 3. YAML indentation, Go braces & Jinja2 escaping

- `|2` strips 2 spaces past its key (`key_col + 2 + code_indent`).
- Go `{ }` (`struct{}{}`, `interface{}`) is safe inside `!unsafe`.
- Pure literal `{{ .Host }}` in `copy`/`lineinfile`/`blockinfile`: wrap with
  `!unsafe`. Mixing Ansible vars with `{{ .Host }}`: use `{% raw %}...{% endraw %}`.
- Literal `replace`: `{{ old | regex_escape }}` and doubled backslashes.

```bash
aaah -e "port=8080" <<'YML'
- lineinfile:
    path: config.tmpl
    search_string: !unsafe 'host={{ .Host }}'
    line: "host={% raw %}{{ .Host }}{% endraw %}:{{ port }}"
- replace:
    path: cmd/app/main.go
    regexp: '{{ old | regex_escape }}'
    replace: '{{ new.replace("\\", "\\\\") }}'
  vars:
    old: !unsafe 'fmt.Printf("host={{ .Host }}\n")'
    new: !unsafe 'fmt.Printf("addr={{ .Host }}\n")'
YML
```
