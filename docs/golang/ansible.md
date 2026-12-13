# `aaah`: act with Ansible tasks (Go)

**Make all file creates, edits, Go refactors, and deletes through `aaah`.**
Install with `pip3 install 'aaah[golang]'` (requires `go` and `gofmt` on
`PATH`; `gopls` and `rf` run via pinned `go run` when not installed). Run
`aaah --roles` to list all available roles.

## Fast single-file commands (~25 ms)

For single-file work, use the compact CLI (zero YAML indentation tax,
auto-validated with `gofmt -e`, undo-recorded):

```bash
# Edit one Go file with delimited blocks (+ optional --fix-imports, --diff, --check)
aaah edit cmd/app/main.go --fix-imports <<'PATCH'
<<<OLD
	return err
===
	return fmt.Errorf("open: %w", err)
>>>
PATCH

# Atomic write (auto-validates .go/.py/.json/.yml; --no-validate to opt out)
aaah write internal/local/notes.go <<'EOF'
package local

const defaultPort = 8080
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
- **Auto-validation:** `.go` (`gofmt -e`), `.py`, `.json`, and `.yml` validate
  automatically before atomic write. Pass `validate: false` to opt out, or
  `validate: '<cmd> %s'` for custom checks.
- **Per-file atomic commits:** `text_replace` commits each file atomically as
  its edits pass so a 1-edit miss in file 3 does not discard files 1–2, and
  prints a closest-window unified diff on 0-match failures. Pass
  `atomic: true` for all-or-nothing cross-file batches.
- **Auto-unsafe:** `old_text` and `new_text` inside `text_replace` are
  treated as literal strings automatically—no `!unsafe` needed even for Go
  template `{{ .Host }}`.
- **In-flight import cleanup:** pass `autofix: true` (or `--fix-imports` on
  `aaah edit`/`write`) to run `goimports -w` (or `gofmt -w`) on `.go` files
  before atomic swap.
- **Diffs:** pass `--diff` or set `AAAH_DIFF=1` for capped unified diffs.
- **`--verify`:** use `aaah --verify <<'YML'` for `lineinfile`, `blockinfile`,
  `replace`, or AST refactors (`--verify` reruns `--check` and fails if
  anything still changes).

## Bundled roles

- `text_replace`: Replace literal text byte for byte (inline or from files);
  fails on 0 or 2+ matches. Vars: `edits`, `validate`?, `autofix`?, `atomic`?.
- `go_move`: Move one Go function or method to another Go file. Vars:
  `go_dest`, `go_func`, `go_src`.
- `go_refactor`: Refactor Go code across the module with `gopls` and `go fix`.
  Vars: `expr`?, `lines`?, `op`, `path`, `root`?, `symbol`?, `to`?.
- `go_restructure`: Rewrite Go code patterns with `gofmt -r` or `rsc.io/rf`.
  Vars: `goal`?, `paths`?, `pattern`?, `root`?, `script`?.

Project-specific roles under `.agents/roles/` are discovered automatically.

## Go refactors (`go_move`, `go_refactor`, `go_restructure`)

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

## Built-in Ansible modules (secondary)

| Module | Use for |
| --- | --- |
| `copy` | New file (`force: false`, `content:`, auto-validated) |
| `lineinfile` | Single key/line (`regexp:` + `line:`, or `search_string:`) |
| `blockinfile` | Managed block (`marker: "{mark}"`, `marker_begin:`, `marker_end:`) |
| `replace` | Regex across all matches (escape literals with `regex_escape`) |
| `file` | `state: directory\|absent\|link\|touch` |
