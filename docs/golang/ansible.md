# `aaah`: act with Ansible tasks (Go)

**Make all file creates, edits, Go refactors, and deletes through
`aaah <<'YML'`.** Install with `pip3 install 'aaah[golang]'` (requires `go`
and `gofmt` on `PATH`; `gopls` and `rf` run via pinned `go run` when not
installed). Plan related edits, creates, deletes, refactors, and asserts into
one idempotent Ansible task list instead of a chain of single-file round
trips. Run `aaah --roles` to list all available roles.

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
- **Auto-validation:** `.go` (`gofmt -e`), `.py`, `.json`, and `.yml` validate
  automatically before atomic write. Pass `validate: false` to opt out, or
  `validate: '<cmd> %s'` for custom checks.
- **Per-file atomic commits & retry safety:** `text_replace` commits each
  file atomically as its edits pass so a 1-edit miss in file 3 does not
  discard files 1–2; on failure it prints which files committed plus an
  indent-shift or closest-window unified diff so you only retry the failed
  edit. Pass `atomic: true` for all-or-nothing cross-file batches.
- **In-flight import cleanup:** pass `autofix: true` on `text_replace` or
  `copy` to run `goimports -w` (or `gofmt -w`) before atomic swap.
- **Quote the tag:** always use `<<'YML'` so the shell does not expand `$` or
  backticks.
- **Flags:** `--check --diff` (preview), `-e k=v` (vars), `--cleanup "$d"`
  (deletes temp dir `$d` when done), `--roles` (list roles), `aaah undo`
  (reverts last batch from `.aaah/undo/`), or `aaah site.yml`.
- **Safe deletes:** use `file: {path: P, state: absent}`, never `rm -rf`.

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

## Recipes

### 1. Literal Go edits (`text_replace`)

Use `- text_replace:` directly (in-process). It treats `old_text` and
`new_text` as literal strings without requiring `!unsafe`, handles Go `{ }`,
tabs, and backticks byte for byte, auto-validates `.go` with `gofmt -e`, and
reports `ok` when the new text is already present.

- **Counting indentation with `!unsafe |2`:** `|2` strips 2 spaces past the
  parent key (`old_text:`). Add leading code spaces on top of that
  (`key_col + 2 + code_indent`). For large deeply-indented blocks, write
  exact bytes to `$d/1.old` and `$d/1.new`, pass `old`/`new`, and add
  `--cleanup "$d"`.

```bash
aaah <<'YML'
- text_replace:
    autofix: true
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

### 3. Built-in modules, Go braces, and Jinja2 escaping

| Module | Use for |
| --- | --- |
| `copy` | New file (`force: false`, `content: !unsafe \|2`, auto-validated) |
| `lineinfile` | Single key/line (`regexp:` + `line:`, or `search_string:`) |
| `blockinfile` | Managed block (`marker: "{mark}"`, `marker_begin:`, `marker_end:`) |
| `replace` | Regex across all matches (escape literals with `regex_escape`) |
| `file` | `state: directory\|absent\|link\|touch` |

Go single braces (`struct{}{}`, `interface{}`) are safe inside `!unsafe`.
When mixing Ansible vars with Go template `{{ }}`, do not use `!unsafe`; wrap
the literal part in `{% raw %}...{% endraw %}`:

```bash
aaah --verify -e "port=8080" <<'YML'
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
