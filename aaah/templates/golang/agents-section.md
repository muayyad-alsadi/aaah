<!-- Drop this section into the target Go project's AGENTS.md -->

- Agents MUST make all file creates, edits, refactors, and deletes through
  `aaah` (`pip3 install 'aaah[golang]'`). Do not fall back to native file-edit
  or `rm` tools unless `aaah` itself fails to run; if you depart, quote the
  error in your report. See [docs/agents/ansible.md](docs/agents/ansible.md)
  for details and run `aaah --roles` for available roles.
  - **Single-file fast edits (~25 ms, zero YAML indent tax):** use
    `aaah edit <path> [--fix-imports] [--diff] <<'PATCH'` with
    `<<<OLD` / `===` / `>>>` blocks, `aaah write <path> <<'EOF'`,
    `aaah rm <path>...`, and `aaah undo`.
  - **Auto-validation:** `.go` (`gofmt -e`), `.py`, `.json`, and `.yml` are
    validated automatically before atomic write (opt out with `--no-validate`
    or `validate: false`).
  - **Multi-file batches:** use `aaah <<'YML'` (runs on the pure-Python fast
    path when using `text_replace`/`copy`/`file`, commits per file atomically,
    and treats `old_text`/`new_text` as literal without needing `!unsafe`).
  - **Go refactors:** use `aaah --verify <<'YML'` with `go_move`,
    `go_refactor` (`rename`, `extract`, `extract_method`, `extract_var`,
    `extract_const`, `inline`, `remove_unused_param`, `invert_if`,
    `fill_struct`, `fill_switch`, `imports`, `modernize`, `fix_all`), and
    `go_restructure` (`gofmt -r` or `rsc.io/rf`).

```bash
# Fast literal Go edit + delete (in-process text_replace + per-edit gofmt)
aaah <<'YML'
- text_replace:
    edits:
      - path: cmd/app/main.go
        validate: 'gofmt -e %s'
        old_text: !unsafe "\treturn err\n"
        new_text: !unsafe "\treturn fmt.Errorf(\"open: %w\", err)\n"
      - path: README.md
        old_text: !unsafe "## Draft\n"
        new_text: ""
YML

# Stateful batch (lineinfile, blockinfile, refactors): use --verify
aaah --verify <<'YML'
- copy:
    dest: internal/local/notes.go
    force: false
    validate: 'gofmt -e %s'
    content: !unsafe |2
      package local

      const defaultPort = 8080
  register: created
- include_role: {name: go_move}
  vars: {go_src: internal/local/file.go, go_dest: internal/local/file_linux.go, go_func: copyLoop}
- include_role: {name: go_refactor}
  vars: {op: rename, path: internal/local/file.go, symbol: 'openFile:p', to: path}
- include_role: {name: go_restructure}
  vars: {pattern: !unsafe 'interface{}', goal: any, paths: [internal/local]}
- file: {path: tmp/old.txt, state: absent}
YML
```
