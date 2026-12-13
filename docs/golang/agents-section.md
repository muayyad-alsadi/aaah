<!-- Drop this section into the target Go project's AGENTS.md -->

- Agents MUST make all file creates, edits, refactors, and deletes through
  `aaah <<'YML'` (`pip3 install 'aaah[golang]'`). Do not fall back to native
  file-edit or `rm` tools unless `aaah` itself fails to run; if you depart,
  quote the error in your report. See
  [docs/agents/ansible.md](docs/agents/ansible.md) for details and run
  `aaah --roles` for available roles.
  - **One round trip:** put all related edits, deletes, and validations in
    one batch.
  - **Safe deletes:** MUST use `file: {path: P, state: absent}`, never
    `rm -rf`.
  - **Literal Go edits (fast, in-process):** use the `- text_replace:` action
    directly (`old_text`/`new_text` with `!unsafe` for short, unindented
    edits; `new_text: ""` deletes a block; `old`/`new` files +
    `--cleanup "$d"` for large or indented multi-line blocks). Note that YAML
    `!unsafe |2` strips 2 spaces past the parent key, so add leading code
    spaces on top of that—or use `old`/`new` files instead of counting spaces.
    `text_replace` runs in-process, fails loudly on 0 or 2+ matches (printing
    an indent-shift hint when only spaces differ), and supports
    `validate: 'gofmt -e %s'` before atomic write.
  - **Go refactors:** use `go_move` (move decls between files),
    `go_refactor` (`rename`, `extract`, `extract_method`, `extract_var` /
    `extract_const` via `lines`+`expr`, `inline`, `remove_unused_param`,
    `invert_if`, `fill_struct`, `fill_switch`, `imports`, `modernize`,
    `fix_all`), and `go_restructure` (`gofmt -r` or `rsc.io/rf` `script`).
  - **Validate vs `--verify`:** always pass `validate: 'gofmt -e %s'` on
    `.go` `copy` and `text_replace` tasks (catches syntax errors before
    tests). Pass `--verify` when a batch includes `lineinfile`,
    `blockinfile`, `replace`, or AST refactors (`go_move`, `go_refactor`,
    `go_restructure`); plain `aaah <<'YML'` is enough for pure
    `copy`/`text_replace`/`file` batches. During `--verify` pass 2, `aaah`
    automatically skips `assert` and read-only (`changed_when: false`)
    `command`/`shell` tasks so they run only once.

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
