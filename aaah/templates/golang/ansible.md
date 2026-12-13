# `aaah`: act with Ansible tasks (Go)

**Make all file creates, edits, Go refactors, and deletes through
`aaah <<'YML'`.** Install with `pip3 install 'aaah[golang]'` (requires `go`
and `gofmt` on `PATH`; `gopls` and `rf` run via pinned `go run` when not
installed). Use `- text_replace:` for literal edits and
`go_move` / `go_refactor` / `go_restructure` for Go refactors.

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
- **Always validate Go files:** pass `validate: 'gofmt -e %s'` on `.go`
  `copy` and `text_replace` tasks (and `python3 -m json.tool %s` /
  `xmllint --noout %s` for JSON/XML). Failed validation rolls back before
  touching the target file.

## Bundled roles

- `text_replace`: Replace literal text byte for byte (inline or from files);
  fails on 0 or 2+ matches. Vars: `edits`, `validate`?.
- `go_move`: Move one Go function or method to another Go file. Vars:
  `go_dest`, `go_func`, `go_src`.
- `go_refactor`: Refactor Go code across the module with `gopls` and `go fix`.
  Vars: `expr`?, `lines`?, `op`, `path`, `root`?, `symbol`?, `to`?.
- `go_restructure`: Rewrite Go code patterns with `gofmt -r` or `rsc.io/rf`.
  Vars: `goal`?, `paths`?, `pattern`?, `root`?, `script`?.

Project-specific roles placed under `.agents/roles/` are also discovered
automatically by `aaah`.

## Recipes

### 1. Literal Go edits (`text_replace`)

Use the direct `- text_replace:` action (in-process; skips role and
subprocess overhead). It runs edits in one atomic batch, handles Go `{ }`,
tabs, and backticks byte for byte, validates modified files before replacing
them when `validate:` is set, and reports `Changed 0` when the new text is
already present (otherwise failing loudly on 0 or 2+ matches).

```bash
aaah <<'YML'
- text_replace:
    validate: 'gofmt -e %s'
    edits:
      - path: cmd/app/main.go
        old_text: !unsafe "\treturn err\n"
        new_text: !unsafe "\treturn fmt.Errorf(\"open: %w\", err)\n"
      - path: cmd/app/main.go
        old_text: !unsafe "\t// old note\n"
        new_text: ""
YML
```

### 2. Go refactors (`go_move`, `go_refactor`, `go_restructure`)

All three support `--check`, report `Changed 0` on a second run, and auto-run
pinned `gopls`/`rf` via `go run` when not on `PATH`. Pass Go symbol names
(`Func`, `Type`, `Type.Method`, `Type.Field`, `Func:var`, `Type.Method:var`),
line ranges (`40-55`), or `lines` + `expr`.

```bash
aaah --verify <<'YML'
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

### 3. Built-in modules, Go braces, and escaping (secondary)

| Module | Use for |
| --- | --- |
| `copy` | New file (`force: false`, `content: !unsafe \|2`, `validate: 'gofmt -e %s'`) |
| `lineinfile` | Single key/line (`regexp:` + `line:`, or `search_string:` for literal) |
| `blockinfile` | Managed block (`marker: '<!-- {mark} ap: NAME -->'`, `insertafter:`) |
| `replace` | Regex across all matches (needs `regex_escape` for literal text) |
| `file` | `state: directory\|absent\|link\|touch` |

Go single braces (`struct{}{}`, `interface{}`) are safe inside `!unsafe`.
When mixing Ansible vars with Go template `{{ }}`, do not use `!unsafe`; use
`{% raw %}...{% endraw %}`:

```bash
aaah --verify -e "port=8080" <<'YML'
- lineinfile:
    path: config.tmpl
    search_string: !unsafe 'host={{ .Host }}'
    line: "host={% raw %}{{ .Host }}{% endraw %}:{{ port }}"
YML
```
